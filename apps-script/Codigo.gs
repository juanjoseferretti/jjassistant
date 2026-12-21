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
 * Instalación: ver LEEME en el repo (apps-script/LEEME.md).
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
  return HtmlService.createHtmlOutputFromFile('Index')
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
