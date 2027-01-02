# Mi Quiosco

Tu resumen de los últimos 7 días de podcasts, radio, vídeo y columnas, con enlaces directos a las fuentes originales y **solo contenido gratuito**.

## Arrancar

- **Lo normal:** doble clic en el acceso directo **Mi Quiosco** del Escritorio (o en `Mi Quiosco.exe`).
  Arranca el servidor sin ventana negra, abre la app en su propia ventana y lo apaga todo al cerrarla.
- **Alternativa:** doble clic en **`Iniciar.bat`** (deja una ventana negra abierta mientras la usas).
- Necesitas **Python 3.11 o superior** (ya lo tienes: 3.12). No hay que instalar nada más.

## Usar la app

- **Portada:** lo de los últimos 7 días, día a día. Arriba, un **destacado** (lo más especial de las
  últimas 48 h: una pieza de una fuente que publica poco pesa más que otra de una web que publica mucho).
  Dentro de cada día se alternan las fuentes para que ninguna ocupe una fila entera.
- **Nuevas:** lo que ha llegado desde tu última visita lleva la etiqueta «Nuevo»; pulsa la cifra
  «N nuevas desde tu última visita» para ver solo eso.
- **Ya abierto:** lo que abres o escuchas se atenúa, para distinguir de un vistazo lo pendiente.
- **Audio:** recuerda por dónde ibas en cada episodio («Continuar · quedan 12 min») y tiene botón de
  velocidad (1× a 2×). Las teclas multimedia del teclado también funcionan.
- **Buscar:** tecla `/`. Busca en títulos, resúmenes y nombres de fuente, sin importar las tildes.
- **Temas:** los chips (Actualidad, Historia, Cine, Arte y música, Humor, Columnas…) juntan audio y
  prensa del mismo tema.

## Actualizar

- **A mano:** botón **«Actualizar ahora»** (recoge los últimos 7 días).
- **Automático, cada día a las 07:00:** en silencio (sin ventanas ni avisos) recoge los últimos 7 días.
  El contenido de más de 7 días desaparece de la página, así que siempre hay más o menos la misma cantidad.
  - Con la app abierta, se hace sola. Si el ordenador estaba apagado o dormido a esa hora, se pone al
    día en cuanto vuelves: al iniciar sesión, al desbloquearlo o al abrir la app (espera a que haya red;
    sin conexión no guarda nada y lo reintenta la próxima vez).
  - Funciona **aunque la app esté cerrada** gracias a una tarea del Programador de tareas de Windows
    (la crea `programar_diaria.ps1`; basta con ejecutarla una vez). La hora es la local: si cambias de
    zona horaria, sigue siendo a las 7 de donde estés.
    Para quitarla: `powershell -ExecutionPolicy Bypass -File programar_diaria.ps1 -Quitar`.
  - Los días que se conservan (`dias_visibles`) y la hora (`hora_automatica`) se cambian en `fuentes.toml`.
- **Acumula:** cada actualización conserva lo ya recogido que siga dentro de los 7 días, aunque el feed
  de la fuente ya no lo muestre (muchos solo guardan los últimos 10-20 episodios). Si cambias la
  configuración de una fuente en `fuentes.toml`, esa fuente empieza de cero con la nueva.

## Añadir o quitar fuentes

Todo está en **`fuentes.toml`** (ábrelo con el Bloc de notas). Cada fuente es un bloque `[[fuente]]`;
al principio del archivo se explica cada campo. Para desactivar una sin borrarla: `activa = false`.
Los cambios se aplican al pulsar «Actualizar ahora», no hace falta reiniciar.

Tipos de fuente: `podcast` (feed RSS), `youtube` (ID de canal), `rss` (web o periódico) y
`autor` (busca en prensa los artículos que firma una persona y comprueba que los firma ella).

## Versión compartida

Es la que ven otras personas: el mismo contenido que la tuya **más** las fuentes marcadas con
`solo_compartida = true` en `fuentes.toml`. Ahora mismo eso es el apartado
**«Recomendaciones de edulinchi»** (Hora 25 y Sastre y Maldonado), que tiene pestaña propia,
chip de tema y el sello «Recomienda edulinchi» en la portada. En tu ventana no aparece.

- **Enlace para compartir:** https://eduardosanchezingenia-crypto.github.io/mi-quiosco/
  (repositorio: https://github.com/eduardosanchezingenia-crypto/mi-quiosco).
  En cuanto tu PC hace su actualización de la mañana, pide a GitHub que actualice también esta
  (tarda ~1 minuto). Si tu PC está apagado, GitHub lo hace igualmente por su cuenta, pero su tarea
  programada suele llegar con bastantes horas de retraso (a mediodía o por la tarde).
  Si un día falla, en el repositorio → «Actions» → «Actualizar y publicar» → «Run workflow». Quien la abra en Chrome/Edge puede instalarla como app (icono de instalar en la barra de
  direcciones, o en el móvil «Añadir a pantalla de inicio»). Cada persona tiene sus propias
  «nuevas», lo ya abierto y por dónde iba en cada audio.
- **Sigue tu configuración:** cada mañana, tras tu actualización, `publicar.py` sube a GitHub lo que
  hayas cambiado en `fuentes.toml`, `web/` o el recopilador (si no cambiaste nada, no hace nada).
  Para publicar un cambio al momento: `python publicar.py`.
- Lo que no se sube (solo sirve en tu ordenador) está en `.gitignore`: tus datos, el lanzador, etc.
- En tu ordenador se genera con `python actualizar.py --compartida` en `datos/compartida.json`
  (tu contenido sigue en `datos/contenido.json`, no se mezclan).
- Para ver cómo le queda a la otra persona: con la app abierta, entra en
  `http://localhost:8765/?compartida`.
- Hora 25 solo trae el programa completo de cada día y las ediciones de fin de semana
  (su feed publica unas 8 piezas sueltas al día). Sastre y Maldonado es semanal, así que algún
  día suelto puede no tener episodio dentro de los 7 días.

## Cómo funciona el filtro de pago

Para cada artículo de prensa, la app abre la página y:

1. Lee la marca estándar `isAccessibleForFree` que los periódicos ponen para Google.
   Si dice `false`, el artículo se descarta.
2. Busca avisos de suscripción («exclusivo para suscriptores»…; la lista está en `fuentes.toml`).
3. Si la página no se puede abrir, también se descarta.

Cuando un columnista publica la misma columna en varios periódicos, se enlaza la copia gratuita.
Cada tarjeta indica cuántos artículos se ocultaron por muro de pago.
El veredicto de cada artículo se guarda 30 días en `datos/paywall_cache.json`.

## Archivos

| Archivo | Para qué sirve |
|---|---|
| `Iniciar.bat` | Arranca la app |
| `fuentes.toml` | Tus fuentes y ajustes |
| `app.py` | Servidor local y actualización diaria |
| `programar_diaria.ps1` | Crea (o quita) la tarea diaria de Windows |
| `publicar.py` | Lleva tus cambios a la versión compartida (GitHub) |
| `.github/workflows/publicar.yml` | La tarea diaria de GitHub que actualiza y publica la versión compartida |
| `actualizar.py` | Recopilador (también funciona solo: `python actualizar.py`) |
| `web/` | Interfaz |
| `datos/` | Contenido recopilado (se regenera solo): `contenido.json` el tuyo, `compartida.json` el de la versión compartida |
