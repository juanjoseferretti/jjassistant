# Peajes — versión de prueba con WhatsApp ($0, sin servidor)

- Cada chofer registra los peajes con botones grandes. Todo queda guardado **en su teléfono**.
- El **domingo** la app le pide enviar la semana que cerró (domingo 00:00 → domingo 00:00).
  Al tocar **ENVIAR** se abre WhatsApp con el reporte listo para tu número.
- Funciona sin señal.
- Borrar un registro o cambiar la configuración pide la **clave del dueño**.

## Publicarla (una vez, gratis)
1. Entra a https://app.netlify.com/drop y crea una cuenta gratis (con Google o con el correo).
2. Arrastra la carpeta `peajes-whatsapp` completa al recuadro.
3. Netlify te da un link tipo `https://algo-123.netlify.app`. En **Site configuration → Change site name** puedes ponerle uno más fácil.

## Configurar tu teléfono (una vez)
1. Abre el link de Netlify en **tu** teléfono y llena la **Configuración**: tu nombre, tu WhatsApp, carros, peajes y tu clave.

## Enviar la app a cada chofer (por WhatsApp)
1. En la app: **Más → Ajustes** → tu clave.
2. Abajo, en **📲 Enviar la app a un chofer**, escribe su nombre y toca **Enviar link por WhatsApp**.
3. Elige el contacto del chofer y envía. Le llega un mensaje con el link y las instrucciones.
4. Al abrir el link, su app queda configurada sola: le aparece **"¡Listo, Pedro!"** con los pasos para instalarla.
   No ve tu clave. Si cambias carros o precios, guarda y vuelve a enviarle el link (sus registros se mantienen).

## Reporte semanal
- **Domingo:** aviso amarillo "envía el reporte de la semana".
- **Desde el lunes, si no lo envió:** aviso **rojo** y pantalla completa cada vez que abre la app, hasta que lo envíe.
- Si no hubo peajes, igual te llega el reporte con "Sin peajes registrados", así sabes que no se olvidó.

## Actualizar la app en Netlify
Netlify → tu sitio → **Deploys** → arrastra la carpeta `peajes-whatsapp` al recuadro de abajo. El link no cambia.

## Límites de la prueba
- Si el chofer **borra los datos de Chrome** o pierde el teléfono, se pierde lo que no haya enviado.
- El reporte llega cuando el chofer toca **ENVIAR**, no solo.
