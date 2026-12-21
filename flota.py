"""
Flota — módulo de control de peajes por chofer y carro.

- PWA para el chofer:  /flota/            (botones grandes, funciona sin señal)
- Panel del dueño:     /flota/admin       (choferes, carros, peajes, resumen)
- Reporte compartible: /flota/reporte?... (link firmado para el socio)
- Reporte semanal automático por WhatsApp: domingo 09:00 (hora Ecuador)

Corte semanal: domingo 00:00 → domingo 00:00 (7 días completos).
Los peajes del domingo de 00:00 a 09:00 entran en la semana siguiente.

Variables de entorno:
  FLOTA_ADMIN_KEY   clave del panel de administración (obligatoria para el panel)
  FLOTA_DB          ruta de la base SQLite (default /data/flota.db)
"""

import os, csv, io, hmac, hashlib, sqlite3, logging, uuid
from datetime import datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo
from typing import Optional

from fastapi import APIRouter, Request, HTTPException, Header
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

logger = logging.getLogger(__name__)

TZ_EC = ZoneInfo("America/Guayaquil")
DB_PATH = os.environ.get("FLOTA_DB", "/data/flota.db")
ADMIN_KEY = os.environ.get("FLOTA_ADMIN_KEY", "")
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "flota")

router = APIRouter(prefix="/flota")


# ══════════════════════════════════════════════════════════════════════
# BASE DE DATOS
# ══════════════════════════════════════════════════════════════════════

SCHEMA = """
CREATE TABLE IF NOT EXISTS choferes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    pin TEXT NOT NULL UNIQUE,
    activo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS carros (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    placa TEXT NOT NULL,
    socio TEXT NOT NULL DEFAULT '',
    activo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS peajes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    monto REAL NOT NULL,
    orden INTEGER NOT NULL DEFAULT 0,
    activo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS registros (
    id TEXT PRIMARY KEY,               -- UUID generado en el teléfono (evita duplicados)
    chofer_id INTEGER NOT NULL,
    carro_id INTEGER NOT NULL,
    peaje_id INTEGER,
    peaje_nombre TEXT NOT NULL,
    monto REAL NOT NULL,
    ts TEXT NOT NULL,                  -- hora del toque en el teléfono (ISO, Ecuador)
    ts_servidor TEXT NOT NULL,
    lat REAL, lon REAL,
    anulado INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_registros_ts ON registros(ts);
"""


def db() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.executescript(SCHEMA)
    logger.info(f"Flota DB lista en {DB_PATH}")


def now_ec() -> datetime:
    return datetime.now(TZ_EC)


def rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


# ══════════════════════════════════════════════════════════════════════
# AUTENTICACIÓN
# ══════════════════════════════════════════════════════════════════════

def chofer_por_pin(pin: Optional[str]) -> dict:
    if not pin:
        raise HTTPException(401, "Falta PIN")
    with db() as con:
        r = con.execute("SELECT * FROM choferes WHERE pin=? AND activo=1", (pin,)).fetchone()
    if not r:
        raise HTTPException(401, "PIN incorrecto")
    return dict(r)


def check_admin(key: Optional[str]):
    if not ADMIN_KEY:
        raise HTTPException(503, "Configura FLOTA_ADMIN_KEY en Railway")
    if not key or not hmac.compare_digest(key, ADMIN_KEY):
        raise HTTPException(401, "Clave de admin incorrecta")


def firmar(desde: str, hasta: str, carro: str) -> str:
    msg = f"{desde}|{hasta}|{carro}".encode()
    return hmac.new(ADMIN_KEY.encode(), msg, hashlib.sha256).hexdigest()[:24]


# ══════════════════════════════════════════════════════════════════════
# SEMANAS Y RESUMEN
# ══════════════════════════════════════════════════════════════════════

def semana_cerrada(ref: Optional[datetime] = None) -> tuple[datetime, datetime]:
    """Última semana cerrada: domingo 00:00 → domingo 00:00 (hora Ecuador)."""
    ref = ref or now_ec()
    # weekday(): lunes=0 ... domingo=6
    dias_desde_domingo = (ref.weekday() + 1) % 7
    fin = (ref - timedelta(days=dias_desde_domingo)).replace(hour=0, minute=0, second=0, microsecond=0)
    return fin - timedelta(days=7), fin


def parse_fecha(s: str) -> datetime:
    """Acepta 'YYYY-MM-DD' o ISO completo; devuelve datetime con zona Ecuador."""
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.replace(tzinfo=TZ_EC)


def registros_periodo(desde: datetime, hasta: datetime, carro_id: Optional[int] = None) -> list[dict]:
    q = """
        SELECT r.*, c.nombre AS chofer, k.nombre AS carro, k.placa, k.socio
        FROM registros r
        JOIN choferes c ON c.id = r.chofer_id
        JOIN carros k   ON k.id = r.carro_id
        WHERE r.anulado = 0 AND r.ts >= ? AND r.ts < ?
    """
    args: list = [desde.isoformat(), hasta.isoformat()]
    if carro_id:
        q += " AND r.carro_id = ?"
        args.append(carro_id)
    q += " ORDER BY r.ts"
    with db() as con:
        return rows(con.execute(q, args))


def resumen(regs: list[dict]) -> dict:
    por_carro: dict = {}
    for r in regs:
        k = por_carro.setdefault(r["carro_id"], {
            "id": r["carro_id"], "carro": r["carro"], "placa": r["placa"], "socio": r["socio"],
            "total": 0.0, "pasadas": 0, "choferes": {},
        })
        k["total"] += r["monto"]
        k["pasadas"] += 1
        ch = k["choferes"].setdefault(r["chofer"], {"total": 0.0, "pasadas": 0})
        ch["total"] += r["monto"]
        ch["pasadas"] += 1
    return {
        "total": round(sum(r["monto"] for r in regs), 2),
        "pasadas": len(regs),
        "carros": list(por_carro.values()),
    }


def texto_whatsapp(desde: datetime, hasta: datetime, base_url: str) -> str:
    regs = registros_periodo(desde, hasta)
    res = resumen(regs)
    fin_visible = hasta - timedelta(seconds=1)
    lineas = [
        "*PEAJES — semana cerrada*",
        f"{desde:%d/%m} al {fin_visible:%d/%m/%Y}",
        "",
    ]
    if not regs:
        lineas.append("Sin peajes registrados esta semana.")
    for k in res["carros"]:
        lineas.append(f"🚗 *{k['carro']}* ({k['placa']}) — ${k['total']:.2f} en {k['pasadas']} pasadas")
        for nombre, ch in k["choferes"].items():
            lineas.append(f"   • {nombre}: ${ch['total']:.2f} ({ch['pasadas']})")
        if k["socio"]:
            lineas.append(f"   ➜ A cobrar a {k['socio']}: *${k['total']:.2f}*")
        if ADMIN_KEY:
            d, h, c = desde.isoformat(), hasta.isoformat(), str(k["id"])
            lineas.append(f"   Detalle: {base_url}/flota/reporte?desde={q(d)}&hasta={q(h)}&carro={c}&firma={firmar(d, h, c)}")
        lineas.append("")
    lineas.append(f"*TOTAL: ${res['total']:.2f}* ({res['pasadas']} pasadas)")
    return "\n".join(lineas)


def q(s: str) -> str:
    from urllib.parse import quote
    return quote(s, safe="")


# ══════════════════════════════════════════════════════════════════════
# PÁGINAS (PWA)
# ══════════════════════════════════════════════════════════════════════

@router.get("/")
async def app_chofer():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@router.get("/admin")
async def app_admin():
    return FileResponse(os.path.join(STATIC_DIR, "admin.html"))


@router.get("/manifest.webmanifest")
async def manifest():
    return FileResponse(os.path.join(STATIC_DIR, "manifest.webmanifest"),
                        media_type="application/manifest+json")


@router.get("/sw.js")
async def service_worker():
    return FileResponse(os.path.join(STATIC_DIR, "sw.js"), media_type="application/javascript",
                        headers={"Service-Worker-Allowed": "/flota/", "Cache-Control": "no-cache"})


@router.get("/icon.svg")
async def icon():
    return FileResponse(os.path.join(STATIC_DIR, "icon.svg"), media_type="image/svg+xml")


# ══════════════════════════════════════════════════════════════════════
# API CHOFER
# ══════════════════════════════════════════════════════════════════════

@router.get("/api/config")
async def config_chofer(x_pin: Optional[str] = Header(None)):
    """Datos que el teléfono necesita: quién soy, carros y peajes."""
    ch = chofer_por_pin(x_pin)
    with db() as con:
        carros = rows(con.execute("SELECT id, nombre, placa FROM carros WHERE activo=1 ORDER BY nombre"))
        peajes = rows(con.execute("SELECT id, nombre, monto FROM peajes WHERE activo=1 ORDER BY orden, nombre"))
    return {"chofer": {"id": ch["id"], "nombre": ch["nombre"]}, "carros": carros, "peajes": peajes}


@router.post("/api/registros")
async def subir_registros(request: Request, x_pin: Optional[str] = Header(None)):
    """Recibe uno o varios toques (la cola offline del teléfono). Idempotente por id."""
    ch = chofer_por_pin(x_pin)
    body = await request.json()
    items = body.get("registros", [])
    aceptados = []
    with db() as con:
        for it in items:
            try:
                rid = str(uuid.UUID(str(it["id"])))
                monto = float(it["monto"])
                if not (0 < monto < 1000):
                    continue
                ts = parse_fecha(it["ts"]).astimezone(TZ_EC).isoformat()
                con.execute(
                    """INSERT OR IGNORE INTO registros
                       (id, chofer_id, carro_id, peaje_id, peaje_nombre, monto, ts, ts_servidor, lat, lon)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (rid, ch["id"], int(it["carro_id"]), it.get("peaje_id"),
                     str(it["peaje_nombre"])[:80], monto, ts, now_ec().isoformat(),
                     it.get("lat"), it.get("lon")),
                )
                if it.get("anulado"):
                    con.execute("UPDATE registros SET anulado=1 WHERE id=? AND chofer_id=?", (rid, ch["id"]))
                aceptados.append(rid)
            except (KeyError, ValueError, TypeError) as e:
                logger.warning(f"Registro inválido de {ch['nombre']}: {e}")
    return {"aceptados": aceptados}


@router.get("/api/mis-registros")
async def mis_registros(x_pin: Optional[str] = Header(None)):
    ch = chofer_por_pin(x_pin)
    desde = (now_ec() - timedelta(days=14)).isoformat()
    with db() as con:
        regs = rows(con.execute(
            """SELECT r.id, r.peaje_nombre, r.monto, r.ts, r.anulado, k.nombre AS carro
               FROM registros r JOIN carros k ON k.id=r.carro_id
               WHERE r.chofer_id=? AND r.ts>=? ORDER BY r.ts DESC""", (ch["id"], desde)))
    return {"registros": regs}


# ══════════════════════════════════════════════════════════════════════
# API ADMIN
# ══════════════════════════════════════════════════════════════════════

TABLAS = {
    "choferes": ["nombre", "pin", "activo"],
    "carros":   ["nombre", "placa", "socio", "activo"],
    "peajes":   ["nombre", "monto", "orden", "activo"],
}


@router.get("/api/admin/{tabla}")
async def admin_listar(tabla: str, x_admin: Optional[str] = Header(None)):
    check_admin(x_admin)
    if tabla not in TABLAS:
        raise HTTPException(404)
    with db() as con:
        return rows(con.execute(f"SELECT * FROM {tabla} ORDER BY activo DESC, id"))


@router.post("/api/admin/{tabla}")
async def admin_guardar(tabla: str, request: Request, x_admin: Optional[str] = Header(None)):
    """Crea (sin id) o actualiza (con id) un chofer, carro o peaje."""
    check_admin(x_admin)
    if tabla not in TABLAS:
        raise HTTPException(404)
    data = await request.json()
    cols = [c for c in TABLAS[tabla] if c in data]
    vals = [data[c] for c in cols]
    try:
        with db() as con:
            if data.get("id"):
                sets = ", ".join(f"{c}=?" for c in cols)
                con.execute(f"UPDATE {tabla} SET {sets} WHERE id=?", vals + [int(data["id"])])
            else:
                ph = ", ".join("?" for _ in cols)
                con.execute(f"INSERT INTO {tabla} ({', '.join(cols)}) VALUES ({ph})", vals)
    except sqlite3.IntegrityError:
        raise HTTPException(400, "Dato duplicado (¿PIN repetido?)")
    return {"ok": True}


@router.get("/api/admin-resumen")
async def admin_resumen(desde: Optional[str] = None, hasta: Optional[str] = None,
                        x_admin: Optional[str] = Header(None)):
    check_admin(x_admin)
    if desde and hasta:
        d, h = parse_fecha(desde), parse_fecha(hasta)
    else:
        d, h = semana_cerrada()
    regs = registros_periodo(d, h)
    res = resumen(regs)
    for k in res["carros"]:
        cid = k["id"]
        k["link"] = (f"/flota/reporte?desde={q(d.isoformat())}&hasta={q(h.isoformat())}"
                     f"&carro={cid}&firma={firmar(d.isoformat(), h.isoformat(), str(cid))}")
    return {"desde": d.isoformat(), "hasta": h.isoformat(), **res, "registros": regs}


@router.post("/api/admin-anular/{rid}")
async def admin_anular(rid: str, x_admin: Optional[str] = Header(None)):
    check_admin(x_admin)
    with db() as con:
        con.execute("UPDATE registros SET anulado = 1 - anulado WHERE id=?", (rid,))
    return {"ok": True}


# ══════════════════════════════════════════════════════════════════════
# REPORTE PARA EL SOCIO (link firmado, sin login)
# ══════════════════════════════════════════════════════════════════════

@router.get("/reporte")
async def reporte(desde: str, hasta: str, carro: str, firma: str, formato: str = "html"):
    if not ADMIN_KEY or not hmac.compare_digest(firma, firmar(desde, hasta, carro)):
        raise HTTPException(403, "Link inválido")
    d, h = parse_fecha(desde), parse_fecha(hasta)
    regs = registros_periodo(d, h, int(carro))
    res = resumen(regs)

    if formato == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Fecha", "Hora", "Chofer", "Carro", "Placa", "Peaje", "Monto", "Lat", "Lon"])
        for r in regs:
            t = datetime.fromisoformat(r["ts"])
            w.writerow([f"{t:%d/%m/%Y}", f"{t:%H:%M}", r["chofer"], r["carro"], r["placa"],
                        r["peaje_nombre"], f"{r['monto']:.2f}", r["lat"] or "", r["lon"] or ""])
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="peajes_{d:%Y%m%d}.csv"'})

    k = res["carros"][0] if res["carros"] else None
    fin_visible = h - timedelta(seconds=1)
    def gps(r):
        return f'<a href="https://maps.google.com/?q={r["lat"]},{r["lon"]}">ver</a>' if r["lat"] else ""
    filas = "".join(
        f"<tr><td>{datetime.fromisoformat(r['ts']):%d/%m %H:%M}</td><td>{escape(r['chofer'])}</td>"
        f"<td>{escape(r['peaje_nombre'])}</td><td class=n>${r['monto']:.2f}</td><td>{gps(r)}</td></tr>"
        for r in regs
    )
    por_chofer = "".join(
        f"<tr><td>{escape(n)}</td><td class=n>{c['pasadas']}</td><td class=n>${c['total']:.2f}</td></tr>"
        for n, c in (k["choferes"].items() if k else [])
    )
    titulo = f"{escape(k['carro'])} ({escape(k['placa'])})" if k else "Sin registros"
    quien = f" por {escape(k['socio'])}" if k and k["socio"] else ""
    socio = f"<p class=cobro>Monto a reponer{quien}: <b>${res['total']:.2f}</b></p>"
    csv_link = f"/flota/reporte?desde={q(desde)}&hasta={q(hasta)}&carro={carro}&firma={firma}&formato=csv"
    html = f"""<!DOCTYPE html><html lang=es><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>Peajes {titulo}</title>
<style>
body{{font-family:system-ui,sans-serif;max-width:760px;margin:24px auto;padding:0 16px;color:#1a1a1a}}
h1{{font-size:22px;margin:0}} .sub{{color:#666;margin:4px 0 20px}}
table{{width:100%;border-collapse:collapse;margin:12px 0 24px;font-size:14px}}
th,td{{text-align:left;padding:8px 6px;border-bottom:1px solid #e5e5e5}} th{{background:#f6f6f6}}
.n{{text-align:right;font-variant-numeric:tabular-nums}}
.cobro{{font-size:20px;background:#fff4d6;padding:14px;border-radius:8px}}
a.btn{{display:inline-block;margin-right:8px;padding:8px 14px;border:1px solid #ccc;border-radius:6px;text-decoration:none;color:#1a1a1a}}
@media print{{a.btn{{display:none}}}}
</style></head><body>
<h1>Reporte de peajes — {titulo}</h1>
<p class=sub>Del {d:%d/%m/%Y %H:%M} al {fin_visible:%d/%m/%Y %H:%M} · {res['pasadas']} pasadas</p>
{socio}
<h2>Por chofer</h2>
<table><tr><th>Chofer</th><th class=n>Pasadas</th><th class=n>Total</th></tr>{por_chofer}</table>
<h2>Detalle</h2>
<table><tr><th>Fecha</th><th>Chofer</th><th>Peaje</th><th class=n>Monto</th><th>GPS</th></tr>{filas}</table>
<a class=btn href="{csv_link}">Descargar Excel (CSV)</a><a class=btn href="javascript:print()">Imprimir / PDF</a>
</body></html>"""
    return HTMLResponse(html)


# ══════════════════════════════════════════════════════════════════════
# REPORTE SEMANAL AUTOMÁTICO
# ══════════════════════════════════════════════════════════════════════

def registrar_jobs(scheduler, send_text, destino_jid: str, base_url: str):
    """Agrega al scheduler el envío de cada domingo 09:00 (hora Ecuador)."""
    async def reporte_semanal():
        desde, hasta = semana_cerrada()
        try:
            await send_text(destino_jid, texto_whatsapp(desde, hasta, base_url))
            logger.info(f"Reporte semanal de peajes enviado ({desde:%d/%m}–{hasta:%d/%m})")
        except Exception as e:
            logger.error(f"Error en reporte semanal de peajes: {e}")

    scheduler.add_job(reporte_semanal, "cron", day_of_week="sun", hour=9, minute=0,
                      id="flota_reporte_semanal", misfire_grace_time=6 * 3600)
    return reporte_semanal
