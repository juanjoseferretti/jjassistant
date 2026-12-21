/** @OnlyCurrentDoc */

/**
 * FLOTA — Control de peajes por chofer y carro (versión Google Sheets, costo $0)
 *
 * La hoja de cálculo ES el panel del dueño:
 *   - Pestañas Choferes / Carros / Peajes: se editan a mano.
 *   - Pestaña Registros: cada toque del chofer. Para anular uno, poner SI en "Anulado".
 *   - Pestaña Config: correo(s) que reciben el reporte semanal.
 *
 * Reporte semanal: domingo 09:00 (hora Ecuador) por correo.
 * Corte: domingo 00:00 → domingo 00:00 (7 días completos).
 *
 * Instalación: pegar ESTE archivo completo en Extensiones → Apps Script, ejecutar "instalar",
 * y luego Implementar → Aplicación web. Detalle en apps-script/LEEME.md del repo.
 */

const TZ = 'America/Guayaquil';
const HOJAS = {
  Registros: ['ID', 'Fecha', 'Chofer', 'Carro', 'Placa', 'Peaje', 'Monto', 'Lat', 'Lon', 'Anulado', 'Recibido'],
  Choferes:  ['Nombre', 'PIN', 'Activo'],
  Carros:    ['Nombre', 'Placa', 'Socio que repone', 'Activo'],
  Peajes:    ['Nombre', 'Monto', 'Orden', 'Activo'],
  Config:    ['Clave', 'Valor'],
};

// ══════════════════════════════════════════════════════════════════════
// INSTALACIÓN — ejecutar UNA vez desde el editor (botón ▶ con "instalar")
// ══════════════════════════════════════════════════════════════════════

function instalar() {
  const ss = SpreadsheetApp.getActive();
  ss.setSpreadsheetTimeZone(TZ);
  Object.entries(HOJAS).forEach(([nombre, cols]) => {
    let sh = ss.getSheetByName(nombre);
    if (!sh) sh = ss.insertSheet(nombre);
    if (sh.getLastRow() === 0) {
      sh.appendRow(cols);
      sh.getRange(1, 1, 1, cols.length).setFontWeight('bold').setBackground('#0f172a').setFontColor('#ffffff');
      sh.setFrozenRows(1);
    }
  });
  const cfg = ss.getSheetByName('Config');
  if (cfg.getLastRow() === 1) {
    cfg.appendRow(['email_reporte', Session.getEffectiveUser().getEmail()]);
  }
  const reg = ss.getSheetByName('Registros');
  reg.getRange('B:B').setNumberFormat('dd/MM/yyyy HH:mm');
  reg.getRange('G:G').setNumberFormat('$0.00');
  ss.getSheetByName('Peajes').getRange('B:B').setNumberFormat('$0.00');
  const hoja1 = ss.getSheetByName('Hoja 1') || ss.getSheetByName('Sheet1');
  if (hoja1 && hoja1.getLastRow() === 0 && ss.getSheets().length > 1) ss.deleteSheet(hoja1);

  // Disparador semanal: borra los anteriores y crea uno nuevo (domingo 9:00)
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === 'reporteSemanal')
    .forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('reporteSemanal').timeBased()
    .onWeekDay(ScriptApp.WeekDay.SUNDAY).atHour(9).nearMinute(0).inTimezone(TZ).create();

  Logger.log('Listo. Ahora: Implementar → Nueva implementación → Aplicación web.');
}

// ══════════════════════════════════════════════════════════════════════
// APP WEB DEL CHOFER
// ══════════════════════════════════════════════════════════════════════

function doGet() {
  return HtmlService.createHtmlOutput(HTML_APP)
    .setTitle('Peajes')
    .addMetaTag('viewport', 'width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no')
    .setFaviconUrl('https://fonts.gstatic.com/s/e/notoemoji/latest/1f6e3_fe0f/32.png');
}

function leer_(nombre) {
  const sh = SpreadsheetApp.getActive().getSheetByName(nombre);
  const v = sh.getDataRange().getValues();
  const cab = v.shift();
  return v.map((fila, i) => {
    const o = { _fila: i + 2 };
    cab.forEach((c, j) => o[c] = fila[j]);
    return o;
  });
}

const activo_ = x => !/^(no|0|false)$/i.test(String(x.Activo).trim());

function chofer_(pin) {
  pin = String(pin || '').trim();
  const ch = leer_('Choferes').find(c => String(c.PIN).trim() === pin && pin && activo_(c));
  if (!ch) throw new Error('PIN');
  return ch;
}

/** Datos para el teléfono: quién soy, carros y peajes. */
function getConfig(pin) {
  const ch = chofer_(pin);
  const carros = leer_('Carros').filter(c => c.Nombre && activo_(c))
    .map(c => ({ id: c.Placa || c.Nombre, nombre: String(c.Nombre), placa: String(c.Placa) }));
  const peajes = leer_('Peajes').filter(p => p.Nombre && activo_(p))
    .sort((a, b) => (Number(a.Orden) || 99) - (Number(b.Orden) || 99))
    .map((p, i) => ({ id: i + 1, nombre: String(p.Nombre), monto: Number(p.Monto) }));
  return { chofer: { nombre: String(ch.Nombre) }, carros, peajes };
}

/** Recibe la cola de toques del teléfono. Idempotente por ID (no duplica). */
function subir(pin, registros) {
  const ch = chofer_(pin);
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const sh = SpreadsheetApp.getActive().getSheetByName('Registros');
    const n = sh.getLastRow();
    const ids = n > 1 ? sh.getRange(2, 1, n - 1, 1).getValues().map(r => String(r[0])) : [];
    const pos = new Map(ids.map((id, i) => [id, i + 2]));
    const carros = leer_('Carros');
    const nuevas = [], aceptados = [];
    (registros || []).forEach(r => {
      const id = String(r.id || '');
      const monto = Number(r.monto);
      if (!/^[0-9a-f-]{36}$/i.test(id) || !(monto > 0 && monto < 1000)) return;
      if (pos.has(id)) {
        if (r.anulado) sh.getRange(pos.get(id), 10).setValue('SI');
      } else {
        const carro = carros.find(c => String(c.Placa || c.Nombre) === String(r.carro_id)) || {};
        nuevas.push([id, new Date(r.ts), ch.Nombre, carro.Nombre || r.carro_id, carro.Placa || '',
          String(r.peaje_nombre).slice(0, 80), monto, r.lat || '', r.lon || '',
          r.anulado ? 'SI' : '', new Date()]);
        pos.set(id, -1);
      }
      aceptados.push(id);
    });
    if (nuevas.length) sh.getRange(n + 1, 1, nuevas.length, nuevas[0].length).setValues(nuevas);
    return { aceptados };
  } finally {
    lock.releaseLock();
  }
}

// ══════════════════════════════════════════════════════════════════════
// REPORTE SEMANAL
// ══════════════════════════════════════════════════════════════════════

/** Última semana cerrada: domingo 00:00 → domingo 00:00. */
function semanaCerrada_(ref) {
  ref = ref || new Date();
  const y = Number(Utilities.formatDate(ref, TZ, 'yyyy'));
  const m = Number(Utilities.formatDate(ref, TZ, 'MM')) - 1;
  const d = Number(Utilities.formatDate(ref, TZ, 'dd'));
  const dow = Number(Utilities.formatDate(ref, TZ, 'u')) % 7; // 0 = domingo
  // Ecuador no tiene horario de verano: UTC-5 fijo
  const fin = new Date(Date.UTC(y, m, d - dow, 5, 0, 0));
  const ini = new Date(fin.getTime() - 7 * 864e5);
  return [ini, fin];
}

function resumen_(ini, fin) {
  const regs = leer_('Registros').filter(r =>
    r.Fecha instanceof Date && r.Fecha >= ini && r.Fecha < fin && String(r.Anulado).toUpperCase() !== 'SI');
  const socios = {};
  leer_('Carros').forEach(c => socios[c.Nombre] = c['Socio que repone']);
  const carros = {};
  regs.forEach(r => {
    const k = carros[r.Carro] = carros[r.Carro] ||
      { carro: r.Carro, placa: r.Placa, socio: socios[r.Carro] || '', total: 0, pasadas: 0, choferes: {}, regs: [] };
    k.total += Number(r.Monto); k.pasadas++; k.regs.push(r);
    const c = k.choferes[r.Chofer] = k.choferes[r.Chofer] || { total: 0, pasadas: 0 };
    c.total += Number(r.Monto); c.pasadas++;
  });
  return { regs, carros: Object.values(carros), total: regs.reduce((a, r) => a + Number(r.Monto), 0) };
}

const $ = n => '$' + Number(n).toFixed(2);
const f_ = (d, p) => Utilities.formatDate(d, TZ, p);

function reporteSemanal() {
  const [ini, fin] = semanaCerrada_();
  enviarReporte_(ini, fin);
}

/** Para probar o reenviar a mano: envía el reporte de la última semana cerrada ahora mismo. */
function enviarReporteAhora() { reporteSemanal(); }

function enviarReporte_(ini, fin) {
  const res = resumen_(ini, fin);
  const finVis = new Date(fin.getTime() - 1000);
  const periodo = `${f_(ini, 'dd/MM')} al ${f_(finVis, 'dd/MM/yyyy')}`;
  const td = 'style="padding:6px 8px;border-bottom:1px solid #e5e5e5"';
  const tdn = 'style="padding:6px 8px;border-bottom:1px solid #e5e5e5;text-align:right"';
  let html = `<div style="font-family:Arial,sans-serif;max-width:700px">
    <h2 style="margin:0">Peajes — semana ${periodo}</h2>
    <p style="font-size:18px">Total: <b>${$(res.total)}</b> en ${res.regs.length} pasadas</p>`;
  const adjuntos = [];
  if (!res.carros.length) html += '<p>Sin peajes registrados esta semana.</p>';
  res.carros.forEach(k => {
    html += `<h3 style="margin:24px 0 6px">🚗 ${k.carro} (${k.placa}) — ${$(k.total)}</h3>`;
    if (k.socio) html += `<p style="background:#fff4d6;padding:10px;border-radius:6px;font-size:16px">A cobrar a <b>${k.socio}</b>: <b>${$(k.total)}</b></p>`;
    html += `<table style="border-collapse:collapse;width:100%;font-size:14px"><tr><th align=left>Chofer</th><th align=right>Pasadas</th><th align=right>Total</th></tr>` +
      Object.entries(k.choferes).map(([n, c]) => `<tr><td ${td}>${n}</td><td ${tdn}>${c.pasadas}</td><td ${tdn}>${$(c.total)}</td></tr>`).join('') +
      `</table><p style="font-size:13px;color:#555;margin:10px 0 4px">Detalle:</p>
      <table style="border-collapse:collapse;width:100%;font-size:13px">` +
      k.regs.map(r => `<tr><td ${td}>${f_(r.Fecha, 'EEE dd/MM HH:mm')}</td><td ${td}>${r.Chofer}</td><td ${td}>${r.Peaje}</td><td ${tdn}>${$(r.Monto)}</td>` +
        `<td ${td}>${r.Lat ? `<a href="https://maps.google.com/?q=${r.Lat},${r.Lon}">GPS</a>` : ''}</td></tr>`).join('') + '</table>';
    // CSV por carro, para reenviar al socio como respaldo
    const csv = [['Fecha', 'Hora', 'Chofer', 'Carro', 'Placa', 'Peaje', 'Monto', 'Lat', 'Lon']]
      .concat(k.regs.map(r => [f_(r.Fecha, 'dd/MM/yyyy'), f_(r.Fecha, 'HH:mm'), r.Chofer, r.Carro, r.Placa, r.Peaje,
        Number(r.Monto).toFixed(2), r.Lat, r.Lon]))
      .map(f => f.map(x => `"${String(x).replace(/"/g, '""')}"`).join(',')).join('\n');
    adjuntos.push(Utilities.newBlob('\ufeff' + csv, 'text/csv', `peajes_${String(k.carro).replace(/\W+/g, '_')}_${f_(ini, 'yyyyMMdd')}.csv`));
  });
  html += `<p style="color:#888;font-size:12px;margin-top:24px">Corte: domingo 00:00 a domingo 00:00 (hora Ecuador).
    Para anular un registro, pon SI en la columna "Anulado" de la hoja.</p></div>`;

  const cfg = leer_('Config').find(c => c.Clave === 'email_reporte');
  const para = (cfg && cfg.Valor) || Session.getEffectiveUser().getEmail();
  MailApp.sendEmail({ to: para, subject: `Peajes semana ${periodo} — ${$(res.total)}`, htmlBody: html, attachments: adjuntos });
}


// ══════════════════════════════════════════════════════════════════════
// PANTALLA DEL CHOFER (no hace falta tocar nada de aquí para abajo)
// ══════════════════════════════════════════════════════════════════════

const HTML_APP = `<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="theme-color" content="#0f172a">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<title>Flota</title>
<style>
:root{--bg:#0f172a;--card:#1e293b;--line:#334155;--txt:#f8fafc;--mut:#94a3b8;--ok:#22c55e;--acc:#facc15;--bad:#ef4444}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;height:100%;background:var(--bg);color:var(--txt);font-family:system-ui,-apple-system,Roboto,sans-serif}
body{display:flex;flex-direction:column;user-select:none}
header{padding:14px 16px 10px;display:flex;align-items:center;gap:10px;border-bottom:1px solid var(--line)}
header .who{font-weight:700;font-size:18px;flex:1}
.chip{background:var(--card);border:1px solid var(--line);border-radius:999px;padding:8px 14px;font-size:15px;color:var(--txt)}
.sync{font-size:13px;color:var(--mut);padding:6px 16px}
.sync.pend{color:var(--acc)}
main{flex:1;overflow:auto;padding:12px 12px 100px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.big{min-height:120px;border:0;border-radius:18px;background:var(--card);color:var(--txt);font-size:20px;font-weight:700;
  display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;padding:10px;text-align:center;
  border:2px solid var(--line);transition:transform .08s}
.big:active{transform:scale(.96);background:#334155}
.big .m{font-size:26px;color:var(--acc)}
.big.alt{border-style:dashed;color:var(--mut)}
.big.car{min-height:110px}
.big.car small{color:var(--mut);font-weight:500;font-size:15px}
h2{font-size:16px;color:var(--mut);font-weight:600;margin:6px 4px 12px}
nav{position:fixed;bottom:0;left:0;right:0;display:flex;background:#020617;border-top:1px solid var(--line);padding-bottom:env(safe-area-inset-bottom)}
nav button{flex:1;background:none;border:0;color:var(--mut);padding:12px 0 14px;font-size:13px;display:flex;flex-direction:column;align-items:center;gap:4px}
nav button .i{font-size:24px}
nav button.on{color:var(--acc)}
.toast{position:fixed;left:12px;right:12px;bottom:90px;background:var(--ok);color:#052e16;border-radius:16px;padding:16px 18px;
  font-size:18px;font-weight:700;display:flex;align-items:center;gap:12px;box-shadow:0 10px 30px #0008;transform:translateY(200%);transition:transform .2s}
.toast.show{transform:none}
.toast span{flex:1}
.toast button{background:#052e16;color:#fff;border:0;border-radius:10px;padding:12px 14px;font-size:15px;font-weight:700}
.pin{max-width:340px;margin:30px auto;text-align:center}
.pin .dots{font-size:40px;letter-spacing:14px;height:56px;margin:16px 0}
.pin .keys{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.pin .keys button{height:76px;font-size:30px;border-radius:16px;border:2px solid var(--line);background:var(--card);color:var(--txt)}
.pin .keys button:active{background:#334155}
.err{color:var(--bad);min-height:22px}
.list{background:var(--card);border-radius:14px;overflow:hidden}
.row{display:flex;padding:14px;border-bottom:1px solid var(--line);gap:10px;align-items:center}
.row:last-child{border:0}
.row .t{color:var(--mut);font-size:14px;width:92px}
.row .p{flex:1}
.row .v{font-weight:700}
.row.x{opacity:.4;text-decoration:line-through}
.total{display:flex;justify-content:space-between;font-size:20px;font-weight:700;padding:16px 6px}
.soon{opacity:.55}
dialog{background:var(--card);color:var(--txt);border:1px solid var(--line);border-radius:18px;width:90%;max-width:380px}
dialog input{width:100%;font-size:22px;padding:14px;margin:8px 0 12px;border-radius:12px;border:1px solid var(--line);background:var(--bg);color:var(--txt)}
dialog .acts{display:flex;gap:10px}
dialog .acts button{flex:1;padding:16px;font-size:18px;border-radius:12px;border:0;font-weight:700}
.prim{background:var(--acc);color:#1a1a1a}.sec{background:var(--line);color:var(--txt)}
</style>
</head>
<body>
<div id="app"></div>
<div class="toast" id="toast"><span id="toastTxt"></span><button id="undo">DESHACER</button></div>
<dialog id="otro">
  <form method="dialog">
    <h3 style="margin-top:0">Otro peaje</h3>
    <label>Nombre</label><input id="otroNom" placeholder="Ej: Peaje nuevo">
    <label>Monto $</label><input id="otroMonto" type="number" inputmode="decimal" step="0.01" min="0.01">
    <div class="acts"><button class="sec" value="no">Cancelar</button><button class="prim" value="si">Registrar</button></div>
  </form>
</dialog>
<script>
// ── Estado local (sobrevive sin señal) ───────────────────────────────
const LS = {
  get:(k,d)=>{try{return JSON.parse(localStorage.getItem('flota_'+k))??d}catch{return d}},
  set:(k,v)=>localStorage.setItem('flota_'+k,JSON.stringify(v)),
};
let S = {
  pin: LS.get('pin',null), cfg: LS.get('cfg',null), carro: LS.get('carro',null),
  cola: LS.get('cola',[]), hist: LS.get('hist',[]), tab:'peajes', pinIn:'', err:'',
};
const $ = s=>document.querySelector(s);
const save = ()=>{LS.set('cola',S.cola);LS.set('hist',S.hist);LS.set('carro',S.carro)};
const money = n=>'$'+Number(n).toFixed(2);
const esc = s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const uuid = ()=>crypto.randomUUID?crypto.randomUUID():'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g,c=>{const r=Math.random()*16|0;return(c=='x'?r:(r&3|8)).toString(16)});
function isoLocal(d=new Date()){ // ISO con zona del teléfono
  const off=-d.getTimezoneOffset(),s=off>=0?'+':'-',p=n=>String(Math.floor(Math.abs(n))).padStart(2,'0');
  return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate())+'T'+p(d.getHours())+':'+p(d.getMinutes())+':'+p(d.getSeconds())+s+p(off/60)+':'+p(off%60);
}

// Llamada al servidor de Google (Codigo.gs)
function gs(fn,...args){
  return new Promise((ok,ko)=>google.script.run.withSuccessHandler(ok)
    .withFailureHandler(e=>ko(new Error(String(e&&e.message||e).includes('PIN')?'PIN':'RED')))[fn](...args));
}

// ── Login con PIN ────────────────────────────────────────────────────
async function login(){
  S.pin=S.pinIn;
  try{
    S.cfg=await gs('getConfig',S.pin); LS.set('pin',S.pin); LS.set('cfg',S.cfg); S.err='';
  }catch(e){
    S.err = e.message==='PIN'?'PIN incorrecto':'Sin conexión. Intenta de nuevo.'; S.pin=null;
  }
  S.pinIn=''; render();
}
function logout(){ if(S.cola.length && !confirm('Hay '+S.cola.length+' registros sin subir. ¿Salir igual?'))return;
  localStorage.clear(); location.reload(); }

// ── Registrar un peaje ───────────────────────────────────────────────
let ultimo=null, toastT=null;
function registrar(peaje){
  const reg={id:uuid(),carro_id:S.carro.id,peaje_id:peaje.id??null,peaje_nombre:peaje.nombre,monto:peaje.monto,ts:isoLocal()};
  S.cola.push(reg);
  S.hist.unshift({...reg,carro:S.carro.nombre});
  S.hist=S.hist.slice(0,300);
  save(); ultimo=reg;
  navigator.vibrate&&navigator.vibrate(120);
  toast('✓ '+peaje.nombre+' '+money(peaje.monto));
  // GPS como respaldo (no bloquea)
  navigator.geolocation&&navigator.geolocation.getCurrentPosition(p=>{
    const q=S.cola.find(x=>x.id===reg.id); if(q){q.lat=+p.coords.latitude.toFixed(5);q.lon=+p.coords.longitude.toFixed(5);save()}
  },()=>{},{timeout:8000,maximumAge:60000});
  setTimeout(sync,2500); render();
}
function deshacer(){
  if(!ultimo)return;
  const id=ultimo.id, enCola=S.cola.findIndex(x=>x.id===id);
  if(enCola>=0) S.cola.splice(enCola,1); else S.cola.push({...ultimo,anulado:true});
  S.hist=S.hist.filter(x=>x.id!==id); ultimo=null; save();
  $('#toast').classList.remove('show'); sync(); render();
}
function toast(t){
  $('#toastTxt').textContent=t; $('#toast').classList.add('show');
  clearTimeout(toastT); toastT=setTimeout(()=>{$('#toast').classList.remove('show');ultimo=null},8000);
}
$('#undo').onclick=deshacer;

// ── Sincronización (cola offline) ────────────────────────────────────
let syncing=false;
async function sync(){
  if(syncing||!S.cola.length||!S.pin)return; syncing=true;
  try{
    const lote=S.cola.slice(0,50);
    const r=await gs('subir',S.pin,lote);
    const ok=new Set(r.aceptados); S.cola=S.cola.filter(x=>!ok.has(x.id)); save();
  }catch(e){ if(e.message==='PIN'){S.err='Tu PIN fue cambiado. Ingresa de nuevo.';S.pin=null;LS.set('pin',null)} }
  syncing=false; render();
  if(S.cola.length&&navigator.onLine) setTimeout(sync,15000);
}
async function refrescarCfg(){ try{S.cfg=await gs('getConfig',S.pin);LS.set('cfg',S.cfg);render()}catch{} }
window.addEventListener('online',sync);
setInterval(sync,60000);

// ── Pantallas ────────────────────────────────────────────────────────
function vPin(){
  const d='●'.repeat(S.pinIn.length)||'&nbsp;';
  const k=[1,2,3,4,5,6,7,8,9,'⌫',0,'OK'].map(x=>\`<button data-k="\${x}">\${x}</button>\`).join('');
  return \`<div class="pin"><h1>Control de Peajes</h1><p style="color:var(--mut)">Ingresa tu PIN de chofer</p>
  <div class="dots">\${d}</div><div class="err">\${S.err}</div><div class="keys">\${k}</div></div>\`;
}
function vCarros(){
  return \`<h2>¿Qué carro manejas hoy?</h2><div class="grid">\${S.cfg.carros.map(c=>
    \`<button class="big car" data-carro="\${c.id}">🚗 \${esc(c.nombre)}<small>\${esc(c.placa)}</small></button>\`).join('')}</div>\`;
}
function vPeajes(){
  if(!S.carro) return vCarros();
  const hoy=new Date().toDateString();
  const hoyTot=S.hist.filter(x=>new Date(x.ts).toDateString()===hoy).reduce((a,x)=>a+x.monto,0);
  return \`<h2>Toca el peaje que acabas de pasar · Hoy: \${money(hoyTot)}</h2><div class="grid">
   \${S.cfg.peajes.map(p=>\`<button class="big" data-peaje="\${p.id}">\${esc(p.nombre)}<span class="m">\${money(p.monto)}</span></button>\`).join('')}
   <button class="big alt" id="btnOtro">＋ Otro peaje</button></div>\`;
}
function vHist(){
  const sem=new Date(); sem.setDate(sem.getDate()-((sem.getDay())%7)); sem.setHours(0,0,0,0); // desde domingo 00:00
  const items=S.hist.filter(x=>new Date(x.ts)>=sem);
  const tot=items.reduce((a,x)=>a+x.monto,0);
  const pend=new Set(S.cola.map(x=>x.id));
  return \`<h2>Esta semana (desde el domingo)</h2>
  <div class="list">\${items.map(x=>{const t=new Date(x.ts);
    return \`<div class="row"><div class="t">\${t.toLocaleDateString('es',{weekday:'short'})} \${t.toTimeString().slice(0,5)}</div>
    <div class="p">\${esc(x.peaje_nombre)}<br><small style="color:var(--mut)">\${esc(x.carro)}\${pend.has(x.id)?' · ⏳ sin subir':' · ✓'}</small></div>
    <div class="v">\${money(x.monto)}</div></div>\`}).join('')||'<div class="row"><div class="p" style="color:var(--mut)">Sin registros esta semana</div></div>'}</div>
  <div class="total"><span>Total semana</span><span>\${money(tot)}</span></div>\`;
}
function vMas(){
  const mod=(i,n,d)=>\`<div class="row soon"><div style="font-size:28px">\${i}</div><div class="p"><b>\${n}</b><br><small style="color:var(--mut)">\${d}</small></div></div>\`;
  return \`<h2>Módulos</h2><div class="list">
   \${mod('⛽','Combustible','Próximamente')}\${mod('🧾','Gastos varios','Próximamente')}\${mod('📍','Viajes / rutas','Próximamente')}</div>
   <h2 style="margin-top:24px">Cuenta</h2><div class="list">
   <div class="row"><div class="p">Chofer: <b>\${esc(S.cfg.chofer.nombre)}</b></div></div>
   <div class="row" id="btnCarro"><div class="p">Cambiar de carro</div><div>›</div></div>
   <div class="row" id="btnRefresh"><div class="p">Actualizar lista de peajes</div><div>↻</div></div>
   <div class="row" id="btnSalir"><div class="p" style="color:var(--bad)">Cerrar sesión</div></div></div>\`;
}

function render(){
  if(!S.pin||!S.cfg){ $('#app').innerHTML=vPin(); return bind(); }
  const pend=S.cola.length;
  const tabs=[['peajes','🛣️','Peajes'],['hist','📋','Historial'],['mas','☰','Más']];
  const body={peajes:vPeajes,hist:vHist,mas:vMas}[S.tab]();
  $('#app').innerHTML=\`<header><div class="who">👤 \${esc(S.cfg.chofer.nombre)}</div>
    \${S.carro?\`<button class="chip" id="chipCarro">🚗 \${esc(S.carro.nombre)} ▾</button>\`:''}</header>
    <div class="sync \${pend?'pend':''}">\${pend?\`⏳ \${pend} registro(s) esperando señal — se suben solos\`:'✓ Todo sincronizado'}</div>
    <main>\${body}</main>
    <nav>\${tabs.map(([k,i,n])=>\`<button data-tab="\${k}" class="\${S.tab===k?'on':''}"><span class="i">\${i}</span>\${n}</button>\`).join('')}</nav>\`;
  bind();
}
function bind(){
  document.querySelectorAll('[data-k]').forEach(b=>b.onclick=()=>{
    const k=b.dataset.k;
    if(k==='⌫')S.pinIn=S.pinIn.slice(0,-1); else if(k==='OK'){if(S.pinIn)return login()} else if(S.pinIn.length<8)S.pinIn+=k;
    render();
  });
  document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{S.tab=b.dataset.tab;render()});
  document.querySelectorAll('[data-carro]').forEach(b=>b.onclick=()=>{S.carro=S.cfg.carros.find(c=>c.id==b.dataset.carro);save();render()});
  document.querySelectorAll('[data-peaje]').forEach(b=>b.onclick=()=>registrar(S.cfg.peajes.find(p=>p.id==b.dataset.peaje)));
  const on=(id,f)=>{const e=document.getElementById(id);if(e)e.onclick=f};
  on('chipCarro',()=>{S.carro=null;S.tab='peajes';save();render()});
  on('btnCarro',()=>{S.carro=null;S.tab='peajes';save();render()});
  on('btnRefresh',refrescarCfg);
  on('btnSalir',logout);
  on('btnOtro',()=>{$('#otroNom').value='';$('#otroMonto').value='';$('#otro').showModal()});
}
$('#otro').addEventListener('close',()=>{
  if($('#otro').returnValue!=='si')return;
  const m=parseFloat($('#otroMonto').value), n=$('#otroNom').value.trim()||'Otro peaje';
  if(m>0&&m<1000) registrar({id:null,nombre:n,monto:m});
});

render(); sync(); if(S.pin) refrescarCfg();
</script>
</body>
</html>
`;
