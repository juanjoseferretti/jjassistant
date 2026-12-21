# Flota en Google Sheets — costo $0

Reemplaza la versión de Railway. No hay servidor: todo vive en tu Google Drive.

- **La hoja es tu panel.** Ahí ves cada peaje apenas el chofer lo toca.
- **El chofer** usa la misma app de botones grandes, desde un link.
- **Cada domingo a las 9:00** (hora Ecuador) te llega un correo con el total por carro y por chofer, el monto que debe reponer cada socio y un archivo CSV por carro (se abre en Excel) para reenviárselo.
- **Corte:** domingo 00:00 → domingo 00:00.

Hoja: [Flota — Control de Peajes](https://docs.google.com/spreadsheets/d/1D3WnqPcu1ipgAREFQNaH7dQ3FK7zDUg0RFhyZKhba4A/edit)

## Instalación (una sola vez, unos 5 minutos, mejor desde la computadora)

1. Abre la hoja y ve al menú **Extensiones → Apps Script**.
2. Verás un archivo `Código.gs`. Borra todo lo que tiene y pega el contenido de **`Codigo.gs`**. Guarda (ícono de disquete).
3. Junto a **Archivos**, toca **＋ → HTML** y ponle de nombre exactamente `Index`. Borra lo que trae, pega el contenido de **`Index.html`** y guarda.
4. Arriba, junto al botón **▶ Ejecutar**, elige la función **`instalar`** y toca **Ejecutar**.
   - Google te pedirá permisos. Toca **Revisar permisos**, elige tu cuenta y, si dice "Google no verificó esta app", toca **Configuración avanzada → Ir a Flota (no seguro) → Permitir**.
   - Es normal: la "app" es tu propio código y solo accede a tu hoja y a tu correo.
   - Esto crea las pestañas de la hoja y programa el correo de los domingos.
5. Toca **Implementar → Nueva implementación**. En el engranaje ⚙ elige **Aplicación web**:
   - **Ejecutar como:** Yo
   - **Quién tiene acceso:** Cualquier usuario
   - Toca **Implementar** y **copia la URL** (termina en `/exec`). Ese es el link del chofer.

## Cargar los datos (en la hoja)

| Pestaña | Qué poner |
|---|---|
| **Peajes** | Nombre, Monto (ej. 1), Orden (1, 2, 3… el orden de los botones) |
| **Carros** | Nombre (ej. Carro 2), Placa, Socio que repone (vacío si el carro es tuyo) |
| **Choferes** | Nombre, PIN (4 a 8 números, distinto para cada uno) |
| **Config** | `email_reporte`: ya trae tu correo. Para enviarlo a varios, sepáralos con comas |

En la columna **Activo**, deja vacío o pon SI. Para dar de baja a un chofer, carro o peaje, pon **NO**: no lo borres, así el historial queda intacto.

## Entregarle la app al chofer

1. Mándale por WhatsApp la URL `/exec` y su PIN.
2. Que la abra en **Chrome → menú ⋮ → Agregar a pantalla de inicio**. Queda como un ícono más.
   En iPhone: **Safari → Compartir → Agregar a inicio**.
3. Pídele que acepte el permiso de **ubicación**: cada peaje queda con su GPS como prueba.

## Día a día

- **Registro equivocado:** el chofer tiene 8 segundos para tocar DESHACER. Después, pon **SI** en la columna **Anulado** de la pestaña Registros.
- **Probar el correo ya:** en Apps Script, elige la función `enviarReporteAhora` y toca Ejecutar.
- **Sin señal:** si la app ya estaba abierta, los toques se guardan en el teléfono y se suben solos al volver la señal. *Ojo:* a diferencia de la versión anterior, la app **no abre** si no hay señal en el momento de abrirla. Recomienda al chofer abrirla antes de salir y no cerrarla.

## Si cambio el código más adelante

En Apps Script, pega el código nuevo, guarda y ve a **Implementar → Gestionar implementaciones → ✏️ → Versión: Nueva versión → Implementar**. **La URL del chofer no cambia.**
