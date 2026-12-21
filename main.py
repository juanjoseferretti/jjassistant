"""
JJ Assistant — Bot personal de WhatsApp para Juan José Ferretti
Número WhatsApp Business: +593968063550 (eSIM)
Railway service: jjassistant
"""

import os, base64, logging, json, asyncio, re
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from typing import Optional

import httpx
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from anthropic import Anthropic

# Google APIs
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request as GoogleRequest
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# ─── Timezone Ecuador ────────────────────────────────────────────────
TZ_EC = ZoneInfo("America/Guayaquil")

def now_ec() -> datetime:
    """Hora actual en Ecuador, independiente del timezone del servidor."""
    return datetime.now(TZ_EC)

# ─── Logging ────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)

# ─── Constantes ──────────────────────────────────────────────────────
EVOLUTION_URL  = os.environ.get("EVOLUTION_URL", "https://evolution-jjassistant.up.railway.app")
EVOLUTION_KEY  = os.environ.get("EVOLUTION_API_KEY", "")
INSTANCE_NAME  = os.environ.get("INSTANCE_NAME", "jjassistant")

JJ_JID = "593994386203@s.whatsapp.net"   # DM de Juan José Ferretti

ANTHROPIC_KEY  = os.environ.get("ANTHROPIC_API_KEY", "")
claude_client  = Anthropic(api_key=ANTHROPIC_KEY)

# Google OAuth2
GMAIL_SCOPES    = ["https://www.googleapis.com/auth/gmail.readonly"]
CALENDAR_SCOPES = ["https://www.googleapis.com/auth/calendar"]
ALL_SCOPES      = GMAIL_SCOPES + CALENDAR_SCOPES

CREDENTIALS_FILE = os.environ.get("GOOGLE_CREDENTIALS_FILE", "/data/google_credentials.json")
TOKEN_FILE       = os.environ.get("GOOGLE_TOKEN_FILE",       "/data/google_token.json")

RAILWAY_PUBLIC_URL = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "jjassistant.up.railway.app")

# ─── Estado en memoria ────────────────────────────────────────────────
estado = {
    "email_ids_vistos":       set(),   # IDs de emails ya procesados
    "recordatorios_enviados": set(),   # "event_id_1h" o "event_id_15m"
    "tareas":                 [],      # lista de strings
}

# ─── Persistencia de tareas en /data ─────────────────────────────────
STATE_FILE = "/data/estado.json"

def save_state():
    """Guarda las tareas en disco (/data/estado.json)."""
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        with open(STATE_FILE, "w") as f:
            json.dump({"tareas": estado["tareas"]}, f, ensure_ascii=False, indent=2)
        logger.info(f"Estado guardado: {len(estado['tareas'])} tarea(s)")
    except Exception as e:
        logger.error(f"Error guardando estado: {e}")

def load_state():
    """Carga las tareas desde disco al iniciar."""
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE) as f:
                data = json.load(f)
            estado["tareas"] = data.get("tareas", [])
            logger.info(f"Estado cargado: {len(estado['tareas'])} tarea(s)")
        except Exception as e:
            logger.error(f"Error cargando estado: {e}")
    else:
        logger.info("Sin estado previo — empezando limpio")

# ─── FastAPI ──────────────────────────────────────────────────────────
app = FastAPI(title="JJ Assistant")

# Módulo Flota (control de peajes por chofer/carro) — ver flota.py
import flota
app.include_router(flota.router)

# ─── APScheduler ─────────────────────────────────────────────────────
scheduler = AsyncIOScheduler(timezone="America/Guayaquil")


# ══════════════════════════════════════════════════════════════════════
# WHATSAPP — helpers de envío
# ══════════════════════════════════════════════════════════════════════

async def send_text(jid: str, text: str):
    """Envía un mensaje de texto por WhatsApp."""
    url = f"{EVOLUTION_URL}/message/sendText/{INSTANCE_NAME}"
    payload = {"number": jid, "text": text}
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(url, json=payload, headers={"apikey": EVOLUTION_KEY})
            r.raise_for_status()
    except Exception as e:
        logger.error(f"Error enviando WhatsApp a {jid}: {e}")


# ══════════════════════════════════════════════════════════════════════
# GOOGLE AUTH
# ══════════════════════════════════════════════════════════════════════

def get_google_creds() -> Optional[Credentials]:
    """Retorna credenciales Google válidas, refrescando si es necesario."""
    creds = None
    if os.path.exists(TOKEN_FILE):
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_FILE, ALL_SCOPES)
        except Exception as e:
            logger.error(f"Error leyendo token Google: {e}")

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(GoogleRequest())
            with open(TOKEN_FILE, "w") as f:
                f.write(creds.to_json())
            logger.info("Token Google refrescado")
            return creds
        except Exception as e:
            logger.error(f"Error refrescando token Google: {e}")

    return None


# ══════════════════════════════════════════════════════════════════════
# GMAIL
# ══════════════════════════════════════════════════════════════════════

async def get_unread_emails(max_results: int = 20) -> list[dict]:
    """Obtiene emails no leídos nuevos (no vistos antes)."""
    creds = get_google_creds()
    if not creds:
        logger.warning("Google no autenticado — saltando Gmail poll")
        return []

    try:
        service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        results = service.users().messages().list(
            userId="me",
            labelIds=["INBOX", "UNREAD"],
            maxResults=max_results
        ).execute()

        messages = results.get("messages", [])
        emails   = []

        for msg in messages:
            msg_id = msg["id"]
            if msg_id in estado["email_ids_vistos"]:
                continue  # ya lo procesamos

            detail = service.users().messages().get(
                userId="me", id=msg_id, format="metadata",
                metadataHeaders=["From", "Subject", "Date"]
            ).execute()

            headers = {
                h["name"]: h["value"]
                for h in detail.get("payload", {}).get("headers", [])
            }
            snippet = detail.get("snippet", "")

            emails.append({
                "id":      msg_id,
                "from":    headers.get("From", ""),
                "subject": headers.get("Subject", ""),
                "date":    headers.get("Date", ""),
                "snippet": snippet,
            })
            estado["email_ids_vistos"].add(msg_id)

        return emails

    except Exception as e:
        logger.error(f"Error en Gmail poll: {e}")
        return []


async def clasificar_email_urgente(email: dict) -> bool:
    """Claude Haiku decide si el email requiere atención hoy."""
    prompt = (
        f"De: {email['from']}\n"
        f"Asunto: {email['subject']}\n"
        f"Preview: {email['snippet'][:300]}\n\n"
        "Es urgente este email (requiere respuesta o accion hoy)? "
        "Responde SOLO 'si' o 'no'."
    )
    try:
        resp = claude_client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=5,
            messages=[{"role": "user", "content": prompt}]
        )
        return "si" in resp.content[0].text.strip().lower()
    except Exception as e:
        logger.error(f"Error clasificando email: {e}")
        return False


async def poll_gmail():
    """Job: cada 20 minutos. Revisa nuevos emails y alerta urgentes."""
    logger.info("Polling Gmail...")
    emails = await get_unread_emails()

    urgentes = []
    for email in emails:
        if await clasificar_email_urgente(email):
            urgentes.append(email)

    if urgentes:
        msg = "Emails urgentes:\n\n"
        for e in urgentes:
            sender  = e["from"].split("<")[0].strip()[:50]
            subject = e["subject"][:70]
            snippet = e["snippet"][:150]
            msg += f"De: {sender}\nAsunto: {subject}\n{snippet}\n\n"
        await send_text(JJ_JID, msg.strip())

    logger.info(f"Gmail poll: {len(emails)} nuevos, {len(urgentes)} urgentes")


# ══════════════════════════════════════════════════════════════════════
# GOOGLE CALENDAR
# ══════════════════════════════════════════════════════════════════════

async def get_events_today() -> list[dict]:
    """Eventos de Google Calendar para hoy (Ecuador time)."""
    creds = get_google_creds()
    if not creds:
        return []

    try:
        service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        hoy    = date.today()
        inicio = datetime(hoy.year, hoy.month, hoy.day, 0,  0,  0,  tzinfo=TZ_EC).isoformat()
        fin    = datetime(hoy.year, hoy.month, hoy.day, 23, 59, 59, tzinfo=TZ_EC).isoformat()

        result = service.events().list(
            calendarId="primary",
            timeMin=inicio, timeMax=fin,
            singleEvents=True, orderBy="startTime"
        ).execute()

        events = []
        for e in result.get("items", []):
            events.append({
                "id":       e["id"],
                "title":    e.get("summary", "(sin titulo)"),
                "start":    e["start"].get("dateTime", e["start"].get("date", "")),
                "end":      e["end"].get("dateTime",   e["end"].get("date",   "")),
                "location": e.get("location", ""),
                "desc":     e.get("description", ""),
            })
        return events

    except Exception as e:
        logger.error(f"Error en Calendar: {e}")
        return []


async def crear_evento(title: str, start_dt: datetime,
                       duration_min: int = 60, desc: str = "") -> Optional[dict]:
    """Crea un evento en Google Calendar."""
    creds = get_google_creds()
    if not creds:
        return None

    try:
        service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        end_dt  = start_dt + timedelta(minutes=duration_min)

        event = {
            "summary":     title,
            "description": desc,
            "start": {"dateTime": start_dt.isoformat(), "timeZone": "America/Guayaquil"},
            "end":   {"dateTime": end_dt.isoformat(),   "timeZone": "America/Guayaquil"},
        }
        return service.events().insert(calendarId="primary", body=event).execute()

    except Exception as e:
        logger.error(f"Error creando evento: {e}")
        return None


# ══════════════════════════════════════════════════════════════════════
# RECORDATORIOS DE EVENTOS
# ══════════════════════════════════════════════════════════════════════

async def check_recordatorios():
    """Job: cada 5 minutos. Envía alertas 1h y 15min antes de eventos."""
    events = await get_events_today()
    ahora  = now_ec()

    for ev in events:
        start_str = ev["start"]
        if "T" not in start_str:
            continue  # evento de todo el dia

        try:
            start_dt = datetime.fromisoformat(start_str)
            if start_dt.tzinfo is None:
                start_dt = start_dt.replace(tzinfo=TZ_EC)
        except Exception:
            continue

        diff_min = (start_dt - ahora).total_seconds() / 60
        ev_id    = ev["id"]

        # 1 hora antes (ventana 55-65 min)
        key_1h = f"{ev_id}_1h"
        if 55 <= diff_min <= 65 and key_1h not in estado["recordatorios_enviados"]:
            msg = (
                f"Recordatorio en 1 hora:\n\n"
                f"{ev['title']}\n"
                f"Hora: {start_dt.strftime('%H:%M')}"
            )
            if ev["location"]:
                msg += f"\nLugar: {ev['location']}"
            await send_text(JJ_JID, msg)
            estado["recordatorios_enviados"].add(key_1h)
            logger.info(f"Recordatorio 1h: {ev['title']}")

        # 15 minutos antes (ventana 12-17 min)
        key_15m = f"{ev_id}_15m"
        if 12 <= diff_min <= 17 and key_15m not in estado["recordatorios_enviados"]:
            msg = (
                f"En 15 minutos:\n\n"
                f"{ev['title']}\n"
                f"Hora: {start_dt.strftime('%H:%M')}"
            )
            if ev["location"]:
                msg += f"\nLugar: {ev['location']}"
            await send_text(JJ_JID, msg)
            estado["recordatorios_enviados"].add(key_15m)
            logger.info(f"Recordatorio 15m: {ev['title']}")


# ══════════════════════════════════════════════════════════════════════
# BRIEFINGS
# ══════════════════════════════════════════════════════════════════════

async def morning_briefing():
    """Job: 7:50 AM Ecuador."""
    ahora = now_ec()
    logger.info("Generando morning briefing...")

    dias = ["Lunes", "Martes", "Miercoles", "Jueves", "Viernes", "Sabado", "Domingo"]
    fecha_str = f"{dias[ahora.weekday()]} {ahora.strftime('%d/%m/%Y')}"

    msg = f"Buenos dias JJ!\n{fecha_str}\n\n"

    events = await get_events_today()
    if events:
        msg += "Agenda de hoy:\n"
        for ev in events:
            if "T" in ev["start"]:
                try:
                    hora = datetime.fromisoformat(ev["start"]).strftime("%H:%M")
                except Exception:
                    hora = "?"
                msg += f"  {hora} - {ev['title']}"
            else:
                msg += f"  Todo el dia - {ev['title']}"
            if ev["location"]:
                msg += f"  ({ev['location']})"
            msg += "\n"
    else:
        msg += "Agenda: Sin eventos hoy\n"

    if estado["tareas"]:
        n = len(estado["tareas"])
        msg += f"\nTareas pendientes ({n}):\n"
        for i, t in enumerate(estado["tareas"][:5], 1):
            msg += f"  {i}. {t}\n"
        if n > 5:
            msg += f"  ...y {n - 5} mas\n"
    else:
        msg += "\nSin tareas pendientes\n"

    emails = await get_unread_emails(max_results=10)
    if emails:
        msg += f"\n{len(emails)} emails sin leer:\n"
        for e in emails[:3]:
            sender  = e["from"].split("<")[0].strip()[:35]
            subject = e["subject"][:55]
            msg += f"  - {sender}: {subject}\n"
        if len(emails) > 3:
            msg += f"  ...y {len(emails) - 3} mas\n"

    msg += "\nManda 'ayuda' para ver comandos"

    await send_text(JJ_JID, msg)
    estado["recordatorios_enviados"].clear()
    logger.info("Morning briefing enviado")


async def evening_summary():
    """Job: 8:30 PM Ecuador."""
    ahora = now_ec()
    logger.info("Generando evening summary...")

    events = await get_events_today()
    msg = f"Resumen del dia - {ahora.strftime('%d/%m/%Y')}\n\n"

    if events:
        msg += "Eventos de hoy:\n"
        for ev in events:
            if "T" in ev["start"]:
                try:
                    hora = datetime.fromisoformat(ev["start"]).strftime("%H:%M")
                except Exception:
                    hora = "?"
                msg += f"  {hora} - {ev['title']}\n"
            else:
                msg += f"  Todo el dia - {ev['title']}\n"
        msg += "\n"

    if estado["tareas"]:
        n = len(estado["tareas"])
        msg += f"Tareas pendientes para manana ({n}):\n"
        for t in estado["tareas"]:
            msg += f"  - {t}\n"
        msg += "\n"
    else:
        msg += "Todas las tareas completadas hoy!\n\n"

    emails_hoy = len(estado["email_ids_vistos"])
    if emails_hoy:
        msg += f"Emails procesados hoy: {emails_hoy}\n\n"

    msg += "Manana te aviso a las 7:50 AM"

    await send_text(JJ_JID, msg)
    logger.info("Evening summary enviado")


# ══════════════════════════════════════════════════════════════════════
# INTERPRETACION DE COMANDOS (lenguaje natural)
# ══════════════════════════════════════════════════════════════════════

async def interpretar_comando(texto: str) -> dict:
    """Claude Haiku interpreta el mensaje y devuelve accion + parametros."""
    hoy = str(date.today())
    prompt = f"""Sos un asistente personal. El usuario mando:
"{texto}"

Fecha de hoy: {hoy}

Interpreta la intencion y responde SOLO en JSON valido:
{{
  "accion": "tarea_agregar|tarea_listar|tarea_completar|evento_crear|evento_listar|email_resumen|briefing|resumen_dia|ayuda|otro",
  "descripcion": "texto de la tarea o nombre del evento",
  "fecha": "YYYY-MM-DD o null",
  "hora": "HH:MM o null",
  "duracion_min": 60,
  "numero": null
}}"""

    try:
        resp = claude_client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=200,
            messages=[{"role": "user", "content": prompt}]
        )
        raw   = resp.content[0].text.strip()
        match = re.search(r'\{.*\}', raw, re.DOTALL)
        if match:
            return json.loads(match.group())
    except Exception as e:
        logger.error(f"Error interpretando comando: {e}")
    return {"accion": "otro"}


# ══════════════════════════════════════════════════════════════════════
# MANEJO DE MENSAJES DE JJ
# ══════════════════════════════════════════════════════════════════════

async def handle_dm(texto: str):
    """Procesa cada mensaje que JJ manda al bot."""
    t = texto.lower().strip()

    if t in ("ayuda", "help", "comandos", "menu"):
        await send_text(JJ_JID, (
            "JJ Assistant - Comandos:\n\n"
            "TAREAS:\n"
            "  'agregar tarea: llamar a Pedro'\n"
            "  'mis tareas' / 'tareas'\n"
            "  'completar tarea 2'\n\n"
            "CALENDARIO:\n"
            "  'agenda de hoy'\n"
            "  'reunion manana 10am con cliente'\n\n"
            "EMAILS:\n"
            "  'emails' / 'correos'\n\n"
            "RESUMENES:\n"
            "  'briefing' - briefing ahora\n"
            "  'resumen' - resumen del dia"
        ))
        return

    if t in ("briefing", "brief", "buenos dias", "buen dia"):
        await morning_briefing()
        return

    if t in ("resumen", "summary", "fin del dia", "buenas noches"):
        await evening_summary()
        return

    if t in ("tareas", "mis tareas", "pendientes", "lista"):
        if estado["tareas"]:
            msg = "Tareas pendientes:\n\n"
            for i, tarea in enumerate(estado["tareas"], 1):
                msg += f"{i}. {tarea}\n"
        else:
            msg = "No tenes tareas pendientes."
        await send_text(JJ_JID, msg)
        return

    if t in ("agenda", "agenda de hoy", "eventos", "calendario", "citas"):
        events = await get_events_today()
        if events:
            msg = f"Agenda - {now_ec().strftime('%d/%m/%Y')}:\n\n"
            for ev in events:
                if "T" in ev["start"]:
                    try:
                        hora = datetime.fromisoformat(ev["start"]).strftime("%H:%M")
                    except Exception:
                        hora = "?"
                    msg += f"{hora} - {ev['title']}\n"
                else:
                    msg += f"Todo el dia - {ev['title']}\n"
                if ev["location"]:
                    msg += f"  Lugar: {ev['location']}\n"
        else:
            msg = "No tenes eventos hoy."
        await send_text(JJ_JID, msg)
        return

    if t in ("emails", "correos", "mail", "mails"):
        emails = await get_unread_emails(max_results=15)
        if emails:
            msg = f"{len(emails)} emails sin leer:\n\n"
            for e in emails[:6]:
                sender = e["from"].split("<")[0].strip()[:40]
                msg += f"- {sender}\n  {e['subject'][:60]}\n\n"
        else:
            msg = "No tenes emails sin leer."
        await send_text(JJ_JID, msg)
        return

    # Agregar tarea directa
    if re.match(r'(agregar|nueva|add|crear)\s+tarea[:\s]', t):
        tarea = re.split(r'tarea[:\s]', texto, 1, re.IGNORECASE)[-1].strip()
        if tarea:
            estado["tareas"].append(tarea)
            save_state()
            await send_text(JJ_JID,
                f"Tarea agregada:\n{tarea}\n\n"
                f"Total: {len(estado['tareas'])} tarea(s)."
            )
            return

    # Completar tarea por numero
    m = re.match(r'(completar|done|listo|termine|hice|eliminar)\s*(tarea\s*)?#?(\d+)', t)
    if m:
        idx = int(m.group(3)) - 1
        if 0 <= idx < len(estado["tareas"]):
            tarea = estado["tareas"].pop(idx)
            save_state()
            await send_text(JJ_JID,
                f"Tarea completada:\n{tarea}\n\n"
                f"Quedan {len(estado['tareas'])} tarea(s)."
            )
        else:
            await send_text(JJ_JID, f"No encontre la tarea #{idx + 1}.")
        return

    # Interpretacion con Claude
    accion = await interpretar_comando(texto)
    a = accion.get("accion", "otro")

    if a == "tarea_agregar" and accion.get("descripcion"):
        desc = accion["descripcion"]
        estado["tareas"].append(desc)
        save_state()
        await send_text(JJ_JID, f"Tarea agregada:\n{desc}")
        return

    if a == "tarea_listar":
        await handle_dm("tareas")
        return

    if a == "tarea_completar" and accion.get("numero"):
        await handle_dm(f"completar tarea {accion['numero']}")
        return

    if a == "evento_listar":
        await handle_dm("agenda")
        return

    if a in ("briefing",):
        await morning_briefing()
        return

    if a == "resumen_dia":
        await evening_summary()
        return

    if a == "evento_crear" and accion.get("descripcion"):
        try:
            fecha_str = accion.get("fecha") or str(date.today())
            hora_str  = accion.get("hora")  or "09:00"
            fecha_dt  = date.fromisoformat(fecha_str)
            h, mn     = map(int, hora_str.split(":"))
            start_dt  = datetime(fecha_dt.year, fecha_dt.month, fecha_dt.day,
                                 h, mn, 0, tzinfo=TZ_EC)
            duracion  = int(accion.get("duracion_min") or 60)
            result    = await crear_evento(accion["descripcion"], start_dt, duracion)
            if result:
                await send_text(JJ_JID,
                    f"Evento creado:\n"
                    f"{accion['descripcion']}\n"
                    f"Hora: {start_dt.strftime('%d/%m/%Y %H:%M')}"
                )
            else:
                await send_text(JJ_JID,
                    "No pude crear el evento. "
                    "Verifica la autenticacion de Google."
                )
        except Exception as e:
            logger.error(f"Error creando evento desde NL: {e}")
            await send_text(JJ_JID,
                "No entendi la fecha/hora. "
                "Intenta con: 'reunion el 5/8 a las 10am con Pedro'"
            )
        return

    if a == "email_resumen":
        await handle_dm("emails")
        return

    # Respuesta conversacional con Claude
    try:
        resp = claude_client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=300,
            system=(
                "Sos JJ Assistant, el asistente personal de Juan Jose Ferretti, "
                "emprendedor ecuatoriano. Responde en espanol, conciso y directo. "
                "Si no podes hacer algo, decilo y menciona que comandos si podes usar."
            ),
            messages=[{"role": "user", "content": texto}]
        )
        await send_text(JJ_JID, resp.content[0].text.strip())
    except Exception as e:
        logger.error(f"Error en respuesta general: {e}")
        await send_text(JJ_JID, "No entendi. Manda 'ayuda' para ver los comandos.")


# ══════════════════════════════════════════════════════════════════════
# WEBHOOK
# ══════════════════════════════════════════════════════════════════════

@app.post("/webhook/jjassistant")
async def webhook(request: Request):
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    event = data.get("event", "")
    if event != "messages.upsert":
        return JSONResponse({"status": "ignored"})

    message_data = data.get("data", {})
    key          = message_data.get("key", {})

    if key.get("fromMe"):
        return JSONResponse({"status": "own_message"})

    remote_jid = key.get("remoteJid", "")
    message    = message_data.get("message", {})

    if remote_jid != JJ_JID:
        return JSONResponse({"status": "ignored"})

    msg_type = list(message.keys())[0] if message else "unknown"

    if msg_type in ("conversation", "extendedTextMessage"):
        text = (
            message.get("conversation", "")
            or message.get("extendedTextMessage", {}).get("text", "")
        ).strip()
        if text:
            asyncio.create_task(handle_dm(text))

    return JSONResponse({"status": "ok"})


# ══════════════════════════════════════════════════════════════════════
# GOOGLE OAUTH2 — endpoints
# ══════════════════════════════════════════════════════════════════════

@app.get("/auth/google")
async def auth_google():
    """Inicia el flujo OAuth2. Abri la URL que devuelve en el navegador."""
    if not os.path.exists(CREDENTIALS_FILE):
        return JSONResponse(
            {"error": f"google_credentials.json no encontrado en {CREDENTIALS_FILE}"},
            status_code=400
        )
    flow = InstalledAppFlow.from_client_secrets_file(
        CREDENTIALS_FILE, ALL_SCOPES,
        redirect_uri=f"https://{RAILWAY_PUBLIC_URL}/auth/google/callback"
    )
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent"
    )
    return JSONResponse({
        "auth_url": auth_url,
        "instruccion": "Abri esta URL en el navegador para autorizar Gmail y Calendar."
    })


@app.get("/auth/google/callback")
async def auth_google_callback(code: str):
    """Recibe el callback de OAuth2 y guarda el token."""
    if not os.path.exists(CREDENTIALS_FILE):
        return JSONResponse({"error": "Credentials file missing"}, status_code=400)

    try:
        flow = InstalledAppFlow.from_client_secrets_file(
            CREDENTIALS_FILE, ALL_SCOPES,
            redirect_uri=f"https://{RAILWAY_PUBLIC_URL}/auth/google/callback"
        )
        flow.fetch_token(code=code)
        creds = flow.credentials

        os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
        with open(TOKEN_FILE, "w") as f:
            f.write(creds.to_json())

        await send_text(JJ_JID,
            "Google conectado exitosamente!\n"
            "Gmail y Google Calendar ya estan activos."
        )
        return JSONResponse({
            "status": "ok",
            "message": "Google auth exitosa. Podes cerrar esta pagina."
        })
    except Exception as e:
        logger.error(f"Error en OAuth callback: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


# ══════════════════════════════════════════════════════════════════════
# HEALTH CHECK
# ══════════════════════════════════════════════════════════════════════

@app.get("/health")
async def health():
    creds = get_google_creds()
    return {
        "status":          "ok",
        "google_auth":     "connected" if creds else "not_configured",
        "tareas":          len(estado["tareas"]),
        "emails_vistos":   len(estado["email_ids_vistos"]),
        "recordatorios":   len(estado["recordatorios_enviados"]),
        "hora_ecuador":    now_ec().strftime("%Y-%m-%d %H:%M:%S"),
    }


# ══════════════════════════════════════════════════════════════════════
# STARTUP / SHUTDOWN
# ══════════════════════════════════════════════════════════════════════

@app.on_event("startup")
async def startup():
    scheduler.add_job(
        morning_briefing, "cron",
        hour=7, minute=50, id="morning_briefing"
    )
    scheduler.add_job(
        evening_summary, "cron",
        hour=20, minute=30, id="evening_summary"
    )
    scheduler.add_job(
        poll_gmail, "interval",
        minutes=20, id="gmail_poll"
    )
    scheduler.add_job(
        check_recordatorios, "interval",
        minutes=5, id="recordatorios"
    )
    scheduler.add_job(
        lambda: estado["email_ids_vistos"].clear(),
        "cron", hour=0, minute=1, id="reset_emails_diario"
    )
    scheduler.add_job(
        save_state, "interval",
        hours=6, id="save_state_periodico"
    )

    # Flota: reporte semanal de peajes, domingos 09:00 (hora Ecuador)
    flota.init_db()
    flota.registrar_jobs(scheduler, send_text, JJ_JID, f"https://{RAILWAY_PUBLIC_URL}")

    scheduler.start()

    # Cargar tareas guardadas en disco
    load_state()

    logger.info("JJ Assistant iniciado!")
    logger.info(f"Hora Ecuador: {now_ec().strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info(f"WhatsApp instance: {INSTANCE_NAME}")
    logger.info(f"Google auth: {'OK' if get_google_creds() else 'pendiente'}")
    logger.info(f"Tareas cargadas: {len(estado['tareas'])}")


@app.on_event("shutdown")
async def shutdown():
    save_state()  # Guardar antes de apagar
    scheduler.shutdown(wait=False)
    logger.info("JJ Assistant detenido.")
