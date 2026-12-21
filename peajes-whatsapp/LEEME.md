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

## Entregarla a cada chofer
1. En el teléfono del chofer, abre el link en **Chrome** → menú ⋮ → **Agregar a pantalla de inicio**.
2. Abre el ícono. La primera vez sale **Configuración**: nombre del chofer, tu WhatsApp, carros, peajes y tu clave.
3. Acepta el permiso de **ubicación** (cada peaje queda marcado con 📍).

## Límites de la prueba
- Si el chofer **borra los datos de Chrome** o pierde el teléfono, se pierde lo que no haya enviado.
- El reporte llega cuando el chofer toca **ENVIAR**, no solo.
