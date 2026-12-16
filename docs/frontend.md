# Frontal (`index.html`): paneles, grafo, aspecto y textos

Detalle de las piezas del frontal. La visión general (estado `S`, `poll`, `render`, vistas) está en `CLAUDE.md`.

## Arranque y pantalla de carga

- El script principal está en `<script type="text/x-cg-main" id="cgMain">`, que el navegador no ejecuta: lo ejecuta un script pequeño situado tras `#boot`, dos fotogramas después de pintar la pantalla de carga (si no, el script, grande y síncrono, retrasaría el primer pintado hasta acabar). Se ejecuta como script clásico, así que sus declaraciones siguen siendo globales (los `onclick` del HTML las encuentran), pero corre después de `DOMContentLoaded`: no escuches ese evento ni `load` desde él. En la consola sale como `clawgraph-main.js`.
- Al pintar, ese script cambia el título de «ClawGraph…» a «ClawGraph»: es la señal con la que el lanzador de Windows muestra la ventana (ver [lanzadores.md](lanzadores.md)).
- La barra (`#bootBar`) avanza por fases con `bootProgress(p, s)` (hacia `p` en `s` segundos, rápido al principio y frenando): pintado → 45 %, script ejecutado y datos pedidos → 80 %, datos recibidos → 95 %, primer `render()` (`bootFinish`) → 100 % y la pantalla se desvanece. Es un `transform: scaleX`, que anima el compositor, así que avanza aunque el script principal tenga ocupado el hilo. En retro, a saltos (`steps`).
- En lugar del logo, una animación de Clawd 400 al azar (`cgBootAnim`, en un `<canvas>` de 40 × 40 escalado a 80 px con `image-rendering: pixelated`, con sus colores originales). Las 400 están en `clawd-carga.jsonl` (una por línea, `{n, name, pal, frames}` codificadas como en `clawd.json`, sacadas de `https://khiqwq.github.io/clawd-400/api/frames/<nnn>.txt`). El servidor mete una en `window.CG_BOOT_ANIM` al servir la página (`boot_anim`, sustituyendo `/*__CG_BOOT_ANIM__*/null`): la de `?anim=<nnn>` si viene (la que mostraba la página de carga del lanzador de Windows), si no una al azar. Sin el fichero queda `null` y sale el logo. `cgBootAnim` está copiada en `cargando.html`: si cambias una, cambia la otra (y la tarjeta, que mide 320 × 182 en las dos).
- Si la primera consulta falla, el texto pasa a «Esperando al servidor de ClawGraph…» y la pantalla sigue hasta que conteste.

## Paneles y chats

- La conversación de una sesión (transcript, Terminal y caja de envío) no es una vista: es un panel lateral del grafo y también de PRs (`#conv`, `openConv`/`closeConv`, visible si `convShown()`; en PRs, `syncDrawers` deja hueco con `.prs.withdrawer` y el clic en una tarjeta la abre). `S.convSid` es también la sesión seleccionada en PRs.
- El de subagente (`#agDrawer`, con su propio bucle `agentPoll`, que lee `GET /api/agent`) se abre encima.
- El clic en una flecha abre el chat entre las dos sesiones (`#chat`, `openChat`/`closeChat`, `renderChat`: los `msg` de `ALL` de esa pareja, todo el historial; `S.chat.sig` evita repintar si nada cambia).
- Solo hay un panel a la vez. `syncDrawers()` los coloca. Ancho: `--drawer-w` sale de `--drawer-user` si lo hay; el asa `.dgrip` (la añade el JS al principio de `#conv`, `#chat` y `#agDrawer`) lo cambia arrastrando (`setDrawerW`, `localStorage` `cg.drawerw`, mínimo `DRAWER_MIN` y dejando `DRAWER_KEEP` px al grafo) y doble clic lo quita; en móvil no hay asa.
- Los dos chats (`renderChat` y `renderConv`) comparten piezas: `chatRow` (burbuja `.cmsg`/`.cbub`, nombre dentro, hora y tick debajo; `mine` = lo tuyo, sin avatar; sin `name` no hay línea de nombre, y lo tuyo no lo lleva salvo «Respuesta»/«Comando»), `daySep`/`dayLabel` (separador de día), `msgBody` (recorte con «Leer más», `MSG_OPEN`) y `chatTick`. `S.msgOf` (de `build()`) da el mensaje, con su estado de entrega, de cada evento `send`/`recv`.
- `settlePending` (en cada consulta, no solo al repintar) quita la burbuja «esperando a que Claude lo lea» cuando el envío aparece como `prompt` o `command`; si era un comando «/», también en cuanto Claude responde, si abre un menú o diálogo, o a los `CMD_SETTLE_MS` si la sesión no se pone a trabajar (los de interfaz, como `/mcp` o `/config`, no dejan nada en el transcript).
- La conversación se repinta entera en cada consulta: lo que se despliega (`details` con `data-k` estable, vía `convOpen()`) se recuerda en `CONV_OPEN`, apuntado en el clic.

## Texto con formato

- Enlaces: `mdLite` y `userText` pasan el texto ya escapado por `linkify` (`LINK_RE`: `[texto](url)` y URL sueltas, sin la puntuación final). Al hacer clic, ver «Abrir enlaces» en [sesiones.md](sesiones.md).
- Tablas: `mdLite` pasa cada trozo fuera de los bloques de código por `mdTables` (tablas GFM: cabecera, fila `|---|:-:|` y filas con «|»; alineación con «:»). Va ya escapado y con negrita y código aplicados. La tabla se escribe sin saltos de línea y se come las líneas en blanco de alrededor, porque `.ctext` y `.bubble` van con `pre-wrap`; el contenedor `.mdtable` se desplaza en horizontal.
- Imágenes: el mensaje lleva «Imagen adjunta: <ruta>» y `userText` lo pinta como miniatura.

## Grafo: pestañas y arrastre

- Backend (`POST /api/gtabs`, `gtabs_action`): `GTABS` / `grafo.json` = `tabs` (`[{id: t<hex>, name}]`), `assign` (sesión → pestaña, una por sesión) y `pos` (`"all"` o id de pestaña → `{nodo: [x, y]}`, nodo = id de sesión o `ext:<nombre>`; acotado a `GPOS_MAX` por pestaña). Acciones: `mktab`, `rntab`, `rmtab`, `assign`, `pos` (mezcla; `null` olvida), `resetpos`. Va también en `/api/state`.
- `curGtab()` (pestaña activa, `localStorage` `cg.gtab`), `gtabOf(sid)`, `renderGtabs()` (barra `#gtabs`; no se repinta mientras hay un `input` de nombre, y compara con `S._gtHtml`, no con `innerHTML`). «Recolocar» es `#gReset`, fuera de la barra de pestañas (abajo a la izquierda del grafo); `renderGtabs` decide si se ve.
- En el grafo, `renderSessions` solo pinta las tarjetas de la pestaña activa, y `setGtab` llama a `render()`. `setGtab` también guarda el panel de la pestaña que dejas (`panelNow()`: conversación o chat) en `TAB_PANEL` (`localStorage` `cg.tabpanel`), los cierra y reabre el de la pestaña nueva.
- En una pestaña, `renderGraph` muestra sus sesiones más las de fuera que se escriben con ellas (`.node.ghost`). Las posiciones guardadas mandan sobre la elipse automática; las que faltan van a `freeSpot`.
- El arrastre (`S._gdrag`, `pointerdown` en `#graph` y `pointermove`/`pointerup` en `document`, porque el SVG se repinta en cada fotograma) congela el encuadre (`fitGraph`), y al soltar guarda las posiciones de todos los nodos de la pestaña (o asigna la sesión si se suelta sobre otra pestaña); `S._gNoClick` evita que el soltar cuente como clic. Las escrituras (`gtPost`) suben `S._gtVer` para que una consulta en vuelo no traiga lo de antes.

## El muñeco de Claude Code (Clawd)

- Las pestañas con alguna sesión trabajando (`isWorking`: `busy` o `shell`) llevan `workSpin`. Las animaciones son de «Clawd 400» (CC BY 4.0, crédito obligatorio: comentario en el código y «Créditos» del README) y van en `clawd.json` (servido en `GET /clawd.json`, en `APP_FILES` de `empaquetar.sh`): `anims.<acción> = {n, name, pal, frames: [[filas codificadas por tramos, ms]]}`, sacadas de `https://khiqwq.github.io/clawd-400/api/frames/<nnn>.txt` (40 × 40). `CRAB_ACTIONS` dice qué número va con cada acción; para cambiar una, regenera `clawd.json`. Las letras `O` y `o` (naranja de Clawd y su sombra) se pintan con `currentColor`, el color de la sesión.
- `crabKey(s, recvAt)` decide la acción: estado (`starting`, `waiting` → pregunta/menú/permiso, `shell`, cerrada), y si trabaja, la herramienta en curso (`crabToolKey`; para Bash mira el comando, que el servidor guarda en `running[].cmd`), subagentes, segundo plano, `textAt` (escribe) o pensando; más momentos de `CRAB_MOMENT_MS` (`toolErrAt` del servidor, fin de turno, mensaje recibido, `S.mergedAt` al mergear).
- Cada fotograma se define una vez en un SVG oculto (`<g id="crab-<acción>-<n>">`) y cada muñeco es `<svg class="crab" data-key data-since data-mom data-mt><use href>`: `crabTick` cambia el `href`, así que repintar no reinicia la animación. En las pestañas (`.wspin`, `data-small`) va una versión de la del portátil a media resolución (`crab-write-<n>-s`, 15 × 11, cada 2 × 2 píxeles uno).
- En el grafo va centrado en el nodo; bajo el nombre no va el estado, solo el % de contexto (`svgStatusLine` sin etiqueta, con `restColor`).
- Nitidez: cada píxel del dibujo ocupa un número entero de píxeles de pantalla. En el grafo, `snapCrabs()` (al final de `fitGraph`) recalcula tamaño y posición con `getScreenCTM()` y `devicePixelRatio` a partir de `data-cx`/`data-cy`; en HTML, `crabUnit()` fija `--crab-u`.
- `graphBusy()` (en `render()`) lo pone en el botón «Grafo» (`#graphBusy`) cuando estás en otra vista.

## Iconos

`ICONS` guarda iconos de línea (rejilla de 24, trazo 2, sin relleno salvo `.fl`); `pi(nombre, cls)` los pinta en HTML (SVG en línea, `currentColor`, 1em; `off` = atenuado y la estrella sin rellenar) y `piSvg(nombre, x, y, lado, color)` dentro del SVG del grafo, donde un icono no puede ir dentro de un `<text>`: `svgIconText` mide el texto (`textW`) y coloca el icono delante. Para un icono nuevo, añade su dibujo a `ICONS`.

## Ajustes

`#settingsBtn`, `openSettings(sec)`; modal en modo `.setm`, que `closeModal()` quita. Columna de ajustes a la izquierda (`SETTINGS`: `id`, `name`, icono de `ICONS`, `body()` que pinta su panel) y el elegido a la derecha (`SET_SEC`). Un ajuste nuevo es una entrada más en `SETTINGS`. «Ayuda» (`setHelpBody`) lleva al recorrido y a «Cómo funciona».

## Idiomas (es, en, fr, de)

- `t('texto en español', {var})` busca en `idiomas.json` (`{en: {clave: traducción}, fr: …, de: …}`, servido en `GET /idiomas.json` y en `APP_FILES`); sin traducción queda en español.
- `LANGS`, `LANG` (de `localStorage` `cg.lang`, leído una vez al cargar; cambiarlo recarga con `cgReload()`), `LOCALE` (para `toLocale*`, `localeCompare`, `Intl`) e `I18N` (cargado con XHR síncrono antes de pintar) están al principio del `<script>`.
- El HTML fijo usa `data-i18n` (texto) y `data-i18n-t` (`title`/`aria-label`), que traduce `i18nStatic()`; el texto del `::after` de subida va en la variable CSS `--t-uploading`.
- Reglas: frases completas como clave, con `{var}` para lo variable y una clave por cada forma de plural; fechas y ordenación con `LOCALE`, nunca un locale fijo; lo que se envía a las sesiones o al servidor y lo que se compara con la pantalla de Claude Code va sin traducir; las variables locales llevan otro nombre que `t` (taparía la función).

## Tema y variantes

- `THEMES` (`moderno`, `retro`), `curTheme()`/`setTheme(id)`; se aplica con `data-theme` en `<html>` («moderno» = sin atributo), se guarda en `localStorage` `cg.theme` y un `<script>` en `<head>` lo pone antes de pintar (sin parpadeo).
- El retro es solo CSS: el bloque `[data-theme=retro]` al final del `<style>` (paleta en las variables, `border-radius: 0` global, relieve de botones en una lista `:is(...)`, fondos con `:where(...)` para no ganar en especificidad). Un botón o cuadro nuevo se añade a esas listas.
- **Variantes** (combinaciones de colores de un tema): `variants` en `THEMES` (con su muestra `sw`), `data-variant` en `<html>` (`base` = sin atributo), una por tema en `localStorage` `cg.variant.<tema>` (`applyVariant`, `setVariant`); sus colores son reglas `[data-theme=retro][data-variant=<id>]` (Retro) y `:root:not([data-theme])[data-variant=<id>]` (Moderno) que redefinen las variables; las de Moderno añaden `--code` (fondo de bloques de código), y el anillo de la sesión abierta (`.selring`) y «Detener» en el acento. Por eso en el CSS del retro los colores de la paleta van con `var()` o `color-mix()`.
- Fuentes en `fuentes/` (OFL; servidas solo las de `FONT_FILES` en `server.py`; en el paquete, por `copy_app` de `empaquetar.sh`): VT323 («CG Pixel», con `size-adjust` para que los px del CSS sigan valiendo, y el canvas de `textW` lo respeta) y Press Start 2P («CG Arcade», a 8 o 12 px, su rejilla nativa). Al cambiar de tema y al cargar las fuentes se repinta, porque el grafo mide el texto.

## Tooltips

- No hay tooltips del navegador: un manejador global (`pointerover`, solo ratón) toma el `title` del elemento, o el `<title>` hijo en el SVG del grafo, lo pasa a `data-tip`, quita el original (para que no salga también el del navegador) y a los 500 ms pinta `#cgtip` (`.cgtip`, con las variables del tema y en la lista `:is(...)` del retro). Se escriben `title` como siempre, sin nada especial.
- Como todo se repinta, `tipCheck` (cada 250 ms) vuelve a buscar el elemento bajo el ratón si el anterior ya no está, y relee el `title` si se lo han vuelto a poner. Se quita al pulsar, teclear, usar la rueda (y no vuelve hasta salir del elemento), al desplazar lo que lo contiene, al salir de la ventana y al perder el foco (por eso desaparece en las capturas de Playwright).

## Tarjetas

- Filas fijas (`actRow`, contexto y línea de PR siempre presentes) y ancho fijo para que nada se mueva bajo el ratón; la línea de PR solo navega en la tarjeta ya seleccionada.
- Menú ⋮: abrir terminal en todas, si `S.terminal`; compactar y cerrar en las abiertas; reabrir y archivar en las cerradas; llevar a una pestaña se hace arrastrando el nodo. `cardMenuItems(s)` decide qué ofrece. El desplegable `#cardMenu` está fuera de las tarjetas, con posición fija, porque se repintan en cada consulta: `renderCardMenu()` (al final de `renderSessions`) lo recoloca y lo cierra si la tarjeta desaparece.

## Primera vez: idioma, bienvenida, recorrido guiado y ayuda

- **Idioma la primera vez** (`firstRunLang()`, una vez por página, en `poll`): el servidor manda `firstRun` (`{idioma, recorrido}`, de `primera-vez.json`; sin él, servidor anterior: nada). Con `cg.lang` en este navegador, se guarda en el servidor si difiere (`POST /api/firstrun {lang}`) y no se pregunta; sin `cg.lang` y con `idioma` en el servidor, se adopta (y se recarga si no es el actual); sin ninguno, `openLangPick()`: modal `.langm` con las opciones de `LANGS`, preseleccionada la de `langGuess()` (`navigator.languages`). Título y pista vienen de `LANGS[].ask`/`hint`, cada uno en su idioma (no pasan por `t()`: aún no se sabe a cuál traducir), y cambian con la opción enfocada (el hover la enfoca). `langChoose(id)` guarda en `localStorage` y en el servidor y recarga si cambia; `closeModal()` con `.langm` abierto (Esc, clic fuera) llama a `langChoose(LANG)`. Cambiar el idioma en Ajustes también hace `POST /api/firstrun {lang}`.
- **Bienvenida** (`welcomeHtml()`): `renderSessions` la pinta en `#sessions` cuando no hay ninguna sesión que mostrar fuera de «Equipo», y pone `.app.sinsesiones`, que da a `#sessions` el hueco del grafo y oculta grafo, «Recolocar» y pestañas. No uses la clase `welcome` en `.app`: es la del panel. Solo se escribe si no está ya (`S._cardsHtml === 'welcome'`), para no perder foco ni hover. La pestaña vacía (`tab !== 'all'`) sigue con su línea corta.
- **Recorrido** (`TOUR`, `tourSteps()`, `startTour(auto)`, `endTour()`): capa `#tour` fuera de `.app` (bloqueo de clics, `#tourHole` con la sombra que oscurece el resto y `#tourBub`, la burbuja con Clawd). Cada paso tiene `sel` (uno o varios selectores; se ilumina la unión), la acción de Clawd (`crab`) y el texto; `tourAvail` decide si se puede enseñar y `tourNext`/`tourBack` (`TOUR.hist`) saltan los que no. El paso de la conversación (`conv: true`) la abre con la primera tarjeta si no hay ninguna abierta y la cierra al salir de él (`TOUR.openedConv`). La burbuja solo se reescribe al cambiar de paso; `tourPlace` (cada 200 ms y al cambiar el tamaño) vuelve a medir y solo mueve hueco y burbuja si el rectángulo ha cambiado (`TOUR.rect`), así que el repintado no la hace saltar; si lo iluminado desaparece, pasa al siguiente. Teclado en captura: Esc lo cierra (sin cerrar nada más), ←/→ cambian de paso.
- **Cuándo sale solo:** `tourAuto()`, llamado en cada consulta (no en `render()`, que no se llama si nada cambia), con `S.tourSeen === false` (`firstRun.recorrido` de `/api/state`; `undefined` con un servidor anterior: no sale), en Grafo o PRs, sin modal abierto y con alguna tarjeta, tras 2,5 s estable. Al arrancar marca `POST /api/firstrun {tour: true}` (servidor: `set_first`, `primera-vez.json`). Mientras el selector de idioma está abierto no arranca (hay un modal). Verlo otra vez (`[data-tour]`, en Ajustes → Ayuda y en la ayuda) no escribe nada.
- **Ayuda** (`#helpBtn`, `openHelp()`): modal en modo `.helpm` (que `closeModal()` quita). `[data-help]` en cualquier sitio la abre (manejador global de clics, como `[data-launch]`).
