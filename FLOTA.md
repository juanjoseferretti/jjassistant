# Flota — Control de peajes

App para que cada chofer registre los peajes que paga, por carro. El dueño recibe
el resumen por WhatsApp cada **domingo a las 9:00** (hora Ecuador).

## Links
| Qué | URL |
|---|---|
| App del chofer (instalable en Android/iPhone) | `https://jjassistant.up.railway.app/flota/` |
| Panel del dueño | `https://jjassistant.up.railway.app/flota/admin` |

## Puesta en marcha (una sola vez)
1. Railway → servicio `jjassistant` → Variables → agregar `FLOTA_ADMIN_KEY` = una clave larga tuya.
2. Confirmar que el volumen está montado en `/data` (ahí se guarda `flota.db`, igual que `estado.json`).
3. Entrar al panel → cargar **Peajes** (nombre + monto), **Carros** (placa + socio que repone) y **Choferes** (nombre + PIN de 4–8 números).
4. Al chofer: abrir el link en Chrome → menú ⋮ → **Agregar a pantalla de inicio**. Entra con su PIN.
   En iPhone: Safari → Compartir → **Agregar a inicio**.

## Reglas
- **Corte semanal:** domingo 00:00 → domingo 00:00 (7 días). Lo que pase el domingo entre 00:00 y 09:00 entra en la semana siguiente.
  Se cambia en `flota.semana_cerrada()`.
- **Sin señal:** el toque se guarda en el teléfono y se sube solo cuando vuelve la cobertura. Nunca se duplica.
- **Errores:** el chofer tiene 8 segundos para DESHACER. Después, el dueño anula desde el panel (✕).
- **GPS:** si el chofer da permiso de ubicación, cada registro guarda dónde se tocó (prueba para el socio).
- **Reporte para el socio:** link firmado (no se puede alterar) con detalle, total, botón de Excel (CSV) e imprimir/PDF.
