# ClawGraph

*[English](README.md) · Español*

Visor local, en vivo, de las conversaciones entre sesiones de Claude Code (`SendMessage` ⇄ `<cross-session-message>`).

| | |
|---|---|
| ![Cinco sesiones flotando en un cielo nocturno de píxeles, cada una con su barra de vida, y el chat entre dos de ellas abierto](docs/capturas/graph-and-chat.png) | ![El mismo grafo sin pixel art: cada sesión en un círculo con el arco de contexto](docs/capturas/graph-circles.png) |
| **Con pixel art:** las sesiones flotan en un cielo nocturno, con una barra de vida que baja según se llena el contexto. | **Sin pixel art:** el grafo clásico, cada sesión en un círculo con el arco de contexto. Se cambia en **Ajustes › Tema**. |

| | |
|---|---|
| ![La conversación de una sesión: prompts, respuestas con tablas, herramientas y un subagente](docs/capturas/conversation.png) | ![Una sesión esperando respuesta: su pregunta sale con un botón por opción](docs/capturas/answer-from-browser.png) |
| **Panel de conversación:** todo el transcript y una caja para escribir a la sesión. | **Contestar desde aquí:** preguntas, permisos y menús como botones. |
| ![Las PRs abiertas del repo de una sesión, con checks, revisiones y botón de merge](docs/capturas/prs.png) | ![La vista Equipo: alertas y una tarjeta por persona con su actividad en GitHub](docs/capturas/team.png) |
| **PRs:** checks, revisiones y un merge con salvaguardas. | **Equipo:** en qué está cada persona, según GitHub. |
| ![Ajustes, con los temas Moderno y Retro, las variantes de Retro y el ajuste Pixel art](docs/capturas/themes.png) | ![El mismo grafo y chat con el tema Moderno, en círculos](docs/capturas/modern-theme.png) |
| **Temas:** Retro y Moderno, cada uno con sus variantes de color, y el ajuste **Pixel art**. | **La misma vista en Moderno.** |

Las capturas están en inglés y salen de una demo con sesiones y datos inventados: `python3 docs/capturas/demo.py` (ver [Capturas](#capturas)).

## Descargar e instalar

En la página de **Releases** del repositorio está cada versión ya empaquetada:

- **Ubuntu / Debian**: `clawgraph_<versión>_all.deb`. Doble clic (se abre el Centro de aplicaciones) o `sudo apt install ./clawgraph_<versión>_all.deb`. Instala ClawGraph en `/opt/clawgraph`, lo pone en el menú de aplicaciones con su icono y deja los comandos `clawgraph` y `cgclaude`. Trae también tmux y WebKit para la ventana propia. Después, `clawgraph --crear-acceso` añade el icono del escritorio y el arranque automático.
- **Windows**: `ClawGraph-<versión>-windows.zip`. Descomprímelo en un sitio fijo y haz doble clic en `ClawGraph.cmd` (ver [Windows (WSL)](#windows-wsl) y el `LEEME.txt` del zip).
- **Otras distribuciones Linux**: `ClawGraph-<versión>-linux.tar.gz`, con `./clawgraph.sh` dentro.

En todos los casos hace falta tener Claude Code instalado (en Windows, dentro de WSL).

## Arrancar desde cero

**Lo cómodo:** crea el icono una vez (`./clawgraph.sh --crear-acceso` en Ubuntu, `.\ClawGraph.cmd -CrearAcceso` en Windows). Después, un clic en **ClawGraph** (escritorio, Actividades, dock o barra de tareas) arranca el visor si hace falta y lo abre en **su propia ventana**, como una aplicación: sin pestañas ni barra de direcciones y con su icono.

Mientras carga se ve una pantalla de «Cargando…» con una animación de Clawd distinta cada vez (al azar entre las 400 de Clawd 400; al pasar el ratón, cuál es), con el tema y la variante que hayas elegido y una barra que avanza según lo que va cargando, y la interfaz aparece ya con los datos. En Windows no sale ninguna consola y la pantalla de carga aparece al instante, mientras arranca el servidor (si algo falla, un aviso dice qué).

- **En Ubuntu** la ventana es propia (`ventana.py`, con GTK y WebKit, el motor de GNOME Web, que Ubuntu ya trae): un solo icono en el dock, y un segundo clic trae al frente la que ya hay. Ctrl+R recarga, Ctrl+/Ctrl− cambian el zoom y los enlaces externos (PRs…) se abren en tu navegador. Con `--chrome` se usa Chrome en modo app como antes; si no hay WebKit para Python (`sudo apt install python3-gi gir1.2-webkit2-4.1`), también.
- **En Windows** la ventana también es propia (`ventana.cs`, con WebView2, el motor de Edge que ya trae Windows): ventana nativa de Windows, con la barra de título del color del tema, un solo botón en la barra de tareas, y un segundo clic trae al frente la que ya hay. Recuerda su posición y tamaño, F5 recarga, Ctrl+/Ctrl− cambian el zoom y los enlaces externos se abren en tu navegador. La primera vez el lanzador la prepara (unos 20 s): descarga de NuGet el SDK de WebView2 (versión fija, comprobada por su SHA-256) y la compila con el `csc.exe` de .NET Framework que trae Windows, todo en `%LOCALAPPDATA%\ClawGraph\`. Si no se puede (sin WebView2 Runtime, sin red la primera vez…), o con `-Chrome`, usa Chrome o Edge en modo app.
- **Con Chrome** (Windows con `-Chrome` o si falla la propia, Ubuntu con `--chrome`) la ventana es Chrome (o Chromium, Edge o Brave) en modo app, con un perfil aparte (`~/.config/clawgraph/ventana`, `%LOCALAPPDATA%\ClawGraph\ventana`): no se mezcla con tus pestañas y recuerda su tamaño.
- Si no hay ninguno de esos navegadores, se abre en una pestaña del predeterminado. `--pestana` (`-Pestana` en Windows) fuerza la pestaña.
- **Cerrar la ventana lo para todo**: las sesiones abiertas y el visor (el servidor). El siguiente clic en **ClawGraph** lo vuelve a arrancar. El servidor sigue en marcha si está en modo remoto (para los otros dispositivos) o si hay otra ventana o pestaña del visor abierta.
- **Las sesiones, con aviso.** Antes un aviso lista las sesiones abiertas y, al confirmar, se cierran todas (como con `/exit`, con SIGTERM a cada `claude`) y luego la ventana. Su conversación queda guardada: se reabren desde **Sesiones** → **Reabrir**. Incluye las sesiones que abriste en tu propia terminal (fuera de tmux): el aviso las lista todas.
- **La ✕ de la ventana:**
  - En la ventana propia (Ubuntu y Windows): si hay sesiones abiertas, sale ese aviso con la lista, centrado y con el estilo de la app, y **Cancelar** deja todo como estaba; si no hay ninguna, se cierra sin más. En Ubuntu, Ctrl+Q hace lo mismo.
  - En la de Chrome (`-Chrome` en Windows, `--chrome` en Ubuntu) el navegador no deja mostrar un aviso propio: sale su aviso genérico «¿Salir del sitio?» y, si aceptas, las sesiones y el servidor se paran a los 5 s. Recargar no para nada (se anula si la misma ventana vuelve a conectarse), y si cerraste la ventana sin haberla tocado desde que se abrió, el navegador no puede avisar: se para el servidor, pero las sesiones siguen abiertas (el visor las vuelve a encontrar al abrirlo).
  - Una pestaña normal o el móvil nunca paran nada al cerrarse.
- Con el arranque automático, el visor ya está en marcha al iniciar sesión; tras cerrar la ventana queda parado hasta el siguiente clic. Para pararlo sin cerrar la ventana: `--stop`.

### Linux (Ubuntu)

```bash
cd ~/Descargas/ClawGraph
bash clawgraph.sh                # arranca si hace falta y abre ClawGraph en su ventana
```

Hace lo siguiente:

1. Si el visor ya está en marcha, solo abre la ventana.
2. Si no, comprueba que haya `python3` (obligatorio), `tmux`, `gh` y `claude`, y avisa si falta alguno.
3. Arranca `server.py` en segundo plano, desligado de la terminal (`setsid nohup`), así que sigue vivo aunque la cierres. El log queda en `/tmp/clawgraph-8765.log`.
4. Espera a que responda y abre http://localhost:8765 en su propia ventana (o con `xdg-open` en una pestaña, si no hay un navegador basado en Chromium).

La primera vez también da permiso de ejecución a `clawgraph.sh` y `cgclaude.sh`, por si lo han perdido al copiarlos desde Windows. Después ya vale `./clawgraph.sh`.

```bash
./clawgraph.sh --crear-acceso    # lanzador en el menú y en el escritorio, comando `cgclaude` y arranque automático
./clawgraph.sh --sin-autoarranque  # quitar el arranque automático al iniciar sesión
./clawgraph.sh --status          # ¿está en marcha?
./clawgraph.sh --stop            # pararlo
./clawgraph.sh --pestana         # en una pestaña del navegador en vez de en su ventana
./clawgraph.sh --port 9000 --no-browser
```

`--crear-acceso` crea:
- `~/.local/share/applications/clawgraph.desktop`: aparece como «ClawGraph», con su icono, al buscar en Actividades. Puedes anclarlo al dock (clic derecho → «Añadir a favoritos»), y la ventana abierta se agrupa bajo ese icono.
- Una copia en el escritorio. En GNOME, si sale sin icono, haz clic derecho y elige «Permitir lanzar».
- `~/.config/autostart/clawgraph.desktop`: el visor arranca solo al iniciar sesión, sin abrir el navegador, así que al abrir ClawGraph ya está en marcha. Se quita con `--sin-autoarranque`.
- El enlace `~/.local/bin/cgclaude` a `cgclaude.sh`. Ubuntu mete `~/.local/bin` en el PATH al iniciar sesión si existe, así que puede que tengas que abrir una terminal nueva.

Si lo lanzas desde el escritorio y falla, el error sale como notificación (`notify-send`).

Requisitos, una sola vez:
- `python3`, que es lo único obligatorio y no necesita paquetes extra (Ubuntu ya lo trae).
- `tmux` (`sudo apt install tmux`) para escribir a las sesiones y arrancarlas.
- `gh` con sesión iniciada (`gh auth login`) para las pestañas PRs y Equipo.
- `claude` instalado.

A mano, sin el lanzador: `python3 server.py [--port 8765] [--root ~/.claude ...] [--log fichero]`.

### Desde el móvil u otro equipo (modo remoto)

Por defecto el visor solo escucha en este PC (`127.0.0.1`), porque quien abre la página puede escribir en tus sesiones de Claude (y Claude ejecuta comandos) y mergear PRs. Para entrar desde el móvil:

```bash
./clawgraph.sh --remoto          # reinicia el visor si hace falta y muestra la dirección con la clave
./clawgraph.sh --nueva-clave     # cambia la clave: todos los dispositivos autorizados pierden el acceso
```

- El visor pasa a escuchar en la red (`0.0.0.0`), pero solo deja entrar a quien presente la clave. La clave se crea la primera vez en `~/.config/clawgraph/remote-key` y solo la puede leer tu usuario.
- Abre en el móvil la dirección que muestra (`http://<ip-del-pc>:8765/?k=…`). Si tienes `qrencode` (`sudo apt install qrencode`), también sale un código QR para escanearla.
- La primera visita guarda la clave en una cookie del navegador del móvil y la quita de la URL. Después basta con `http://<ip-del-pc>:8765/`.
- Desde este PC, `localhost` sigue funcionando igual, sin clave.
- Va por HTTP sin cifrar: en la Wi-Fi de casa es razonable, pero no en una red pública. Para entrar desde fuera de casa o con cifrado, usa [Tailscale](https://tailscale.com) en el PC y en el móvil. Las direcciones `100.x` de Tailscale salen en la lista y `tailscale serve` también funciona.
- Si el móvil no conecta, revisa el cortafuegos: `sudo ufw allow 8765/tcp`.
- Para volver a «solo este PC»: `./clawgraph.sh --stop` y arrancar sin `--remoto`.
- A mano: `python3 server.py --remote [--key-file fichero]`.

### Windows (WSL)

**Doble clic en `ClawGraph.cmd`** (o en el acceso directo que crea `-CrearAcceso`). Arranca `server.py` dentro de WSL en segundo plano y abre ClawGraph en su propia ventana (ver arriba). El log queda en `/tmp/clawgraph-8765.log` de WSL.

Sin consola: el `.cmd` se relanza con `conhost.exe --headless` (su propia consola se cierra al instante) y los accesos directos de `-CrearAcceso` ya llaman así a `start.ps1`, sin ningún parpadeo. Si los creaste con una versión anterior, vuelve a ejecutar `-CrearAcceso`. Las opciones `-Status`, `-Stop` y las demás siguen mostrando su salida en la consola. Al hacer clic se abre al instante una página de carga local (`cargando.html`, con tu tema e idioma) y, cuando el servidor contesta, la app la sustituye en la misma ventana (con Chrome, en otra ventana en la misma posición; las de Chrome no se ven hasta que han pintado, para que no aparezca el gris del navegador arrancando). La ventana va sin proxy (`--no-proxy-server`): con la detección automática de proxy de Windows, tardaba hasta 18 s en cargar la primera vez. Sin consola, las comprobaciones de WSL (tmux, gh, claude) solo se hacen si el servidor no arranca.

```powershell
.\ClawGraph.cmd -CrearAcceso     # acceso directo «ClawGraph» en el escritorio y arranque automático (carpeta Inicio)
.\ClawGraph.cmd -SinAutoarranque # quitar el arranque automático
.\ClawGraph.cmd -Status          # ¿está en marcha?
.\ClawGraph.cmd -Stop            # pararlo
.\ClawGraph.cmd -Pestana        # en una pestaña del navegador en vez de en su ventana
.\ClawGraph.cmd -Chrome         # en una ventana de Chrome o Edge en modo app en vez de la propia
.\ClawGraph.cmd -Port 9000 -Distro Ubuntu -NoBrowser
```

Necesita WSL con Ubuntu (si tu distro no se llama `Ubuntu`, usa la primera `Ubuntu*` instalada, p. ej. `Ubuntu-24.04`; otra cualquiera, con `-Distro`) y los mismos requisitos de arriba instalados dentro de WSL. A mano: `wsl -d Ubuntu --cd . -- python3 server.py`.

No hace falta tener ninguna sesión abierta: se arrancan desde el propio visor con el botón **+** de arriba, junto a «Grafo». Ver también [La primera vez: bienvenida, recorrido y ayuda](#la-primera-vez-idioma-bienvenida-recorrido-y-ayuda).

## Qué lee

Lee sin modificar nada, y sin dependencias (Python 3 estándar), estos ficheros. Lo único que escribe son las acciones que lanzas tú (enviar mensajes o teclas, mergear, arrancar o compactar), en `~/.config/clawgraph/` los nombres que pones a las sesiones, tus favoritas y carpetas, las que archivas, el idioma elegido la primera vez y si ya has visto el recorrido guiado, y en `~/.cache/clawgraph/imagenes/` las imágenes que adjuntas.

- `~/.claude/sessions/*.json`: sesiones vivas (nombre, cwd, estado busy/idle, socket de mensajería).
- `~/.claude/projects/*/<sessionId>.jsonl`: transcript de cada sesión viva, leído de forma incremental.
  - Envío: `tool_use` `SendMessage` (`to`, `summary`, `message`).
  - Lo que llega mientras Claude trabaja (tus mensajes, los de otras sesiones y subagentes, los avisos de tareas terminadas) no se guarda como registro `user` sino como `attachment` de tipo `queued_command`; se trata igual.
  - Recepción: registro `user` con `origin.kind == "peer"` (`from` = socket del emisor, `body`).
  - El envío y la recepción se emparejan por emisor, destinatario y texto; así se calcula la latencia y se detectan los mensajes que aún no han llegado.
  - Además: prompts escritos por el usuario (`origin.kind == "human"`) y subagentes (`Agent` + hand-backs).

## La primera vez: idioma, bienvenida, recorrido y ayuda

![El recorrido guiado: Clawd explica el grafo en una burbuja](docs/capturas/tour.png)

- **Idioma:** la primera vez que abres ClawGraph, Clawd te pide el idioma (español, inglés, francés o alemán), con el de tu sistema ya marcado. El título cambia al idioma de la opción que señalas. Esc o cerrar deja el que hay. Se guarda en `~/.config/clawgraph/primera-vez.json`: otra ventana o navegador (Chrome, el móvil) que aún no tenga idioma usa ese sin volver a preguntar, y cambiarlo en **Ajustes** también lo actualiza ahí. Si ya habías elegido idioma en una versión anterior, no pregunta.
- **Bienvenida:** sin ninguna sesión abierta, en lugar del grafo sale Clawd con tres pasos para empezar (arrancar una sesión, verla trabajar como tarjeta y nodo, arrancar otra para ver las flechas de los mensajes), su propio botón **+ Arrancar una sesión** y una nota: las sesiones abiertas en tu terminal también salen, pero para escribirles tienen que ir dentro de tmux (con el **+** o con `cgclaude`). En una pestaña del grafo sin sesiones sigue saliendo solo «No hay sesiones en la pestaña…».
- **Recorrido guiado:** la primera vez que hay alguna sesión, Clawd ilumina en seis pasos el botón **+**, **Sesiones**, una tarjeta, el grafo, el panel de conversación (lo abre él si no hay ninguno abierto, y lo cierra al pasar de paso) y los botones de ayuda y ajustes. **Siguiente**, **Atrás** y **Saltar**; Esc lo cierra y ← / → cambian de paso. Si algo de un paso no está a la vista (en PRs no hay grafo), ese paso se salta. Que ya lo has visto se guarda en el mismo `primera-vez.json`, así que vale para la ventana propia, Chrome y cualquier otra ventana. Se vuelve a ver desde **Ajustes → Ayuda → Ver el recorrido otra vez**.
- **Ayuda:** el botón **?** de la cabecera, junto a Ajustes, abre «Cómo funciona»: qué es cada parte, qué significan los estados de las tarjetas, la barra de contexto y el contador de cambios, qué cuentan las flechas, por qué hace falta tmux para escribir a una sesión, el modo remoto y un enlace al recorrido.

## Responder desde el navegador (tmux)

Para escribir a una sesión, esa sesión tiene que correr dentro de tmux. Arráncala con el lanzador; en tu terminal se ve y se usa igual que siempre:

```bash
cgclaude                 # sesión nueva en la carpeta actual
cgclaude --resume <id>   # retomar una sesión
```

`cgclaude` existe si has ejecutado `./clawgraph.sh --crear-acceso`. Si no, usa la ruta completa (`~/Descargas/ClawGraph/cgclaude.sh`) o en WSL `/mnt/c/Users/<tú>/Documents/ClawGraph/cgclaude.sh`.

Para una sesión que ya está abierta: haz `/exit` en ella y retómala con el comando que muestra el panel de su conversación (incluye su id).

- Usa un servidor tmux propio (`tmux -L clawgraph`, configurado en `tmux.conf`), así que no toca tu `~/.tmux.conf`. También detecta las sesiones que lances en tu tmux habitual.
- **Comandos con «/»:** al escribir `/` al principio de la caja sale la lista de comandos de esa sesión, como en la terminal: los de Claude Code, tus skills y comandos, los de los plugins y los del proyecto, con su descripción y sus argumentos. Se filtra mientras escribes, también por alias y por lo que va tras los dos puntos (`/hand` encuentra `/mi-plugin:handoff`). ↑/↓ elige, **Enter** lo envía (igual que en la terminal), **Tab** o un clic lo completa para añadir argumentos y **Esc** cierra la lista. La lista la da el propio Claude Code, arrancado un instante en la carpeta de la sesión sin llamar al modelo, sin guardar nada y sin hooks. Se guarda unos minutos.
- El texto se envía como pegado (bracketed paste) seguido de Enter. Las teclas rápidas (Esc, Ctrl+C, ↑/↓, 1/2/3, ⇧Tab) solo aceptan una lista cerrada.
- **Detener**: mientras la sesión trabaja, junto a «Enviar» aparece **Detener**, que la interrumpe como Esc en la terminal. Lo que hayas enviado mientras trabajaba (en cola) no se pierde: Claude lo recibe justo después. Solo actúa si la sesión sigue trabajando: con ella libre, un Esc de más abriría el menú para volver atrás en la conversación.
- Seguridad: el envío exige un token aleatorio que se genera en cada arranque y va incrustado en la página. Además, el servidor rechaza cualquier petición cuyo `Host` u `Origin` no sea localhost (protección frente a CSRF y DNS rebinding).

## Sesiones: abrir, organizar y arrancar

El botón **Sesiones** abre el gestor de sesiones: todas tus conversaciones de Claude Code (las 300 más recientes, y además siempre las favoritas, las que están en una carpeta y las archivadas), con un buscador por nombre, título, carpeta de trabajo, repo o rama.

- **A la izquierda:** Todas · Abiertas · Favoritas · Recientes · tus carpetas · Sin carpeta · Archivadas, con cuántas hay en cada una. **Recientes** son las 10 últimas conversaciones en usarse (abiertas, cerradas o archivadas: al cerrar una sesión desde el visor se archiva), de la más reciente a la más antigua.
- **En cada sesión:**
  - **La estrella** la añade a favoritas o la quita. Las favoritas llevan una estrella en su tarjeta.
  - **El lápiz** le cambia el nombre (el mismo que el lápiz de las tarjetas). Enter guarda, Esc cancela y vacío vuelve al nombre original.
  - **El desplegable de carpeta** la mueve a una carpeta. También puedes arrastrar la fila a una carpeta de la izquierda, o a Favoritas.
  - **La caja de archivo** la archiva, y **Desarchivar** la vuelve a mostrar.
  - **Abrir** muestra la conversación de una sesión abierta (y cierra el gestor). **Reabrir** retoma una cerrada sin cerrar el gestor, por si quieres reabrir más: su botón pasa a «Reabriendo…» y, cuando la sesión aparece, a «Abrir».
- **Carpetas:** se crean con **+** junto a «Carpetas» y se renombran o borran con el lápiz y la papelera al pasar el ratón; la papelera pide una segunda pulsación para confirmar. Son de un solo nivel y cada sesión está en una como mucho. Al borrar una carpeta, sus sesiones pasan a «Sin carpeta», no se borra ninguna conversación.
- **Dónde se guardan:** favoritas y carpetas en `~/.config/clawgraph/library.json`, y los nombres en `aliases.json`. Como los nombres, solo existen en el visor: Claude no se entera.

### Nueva sesión

El botón **+** de la cabecera, justo antes de «Grafo», abre solo el formulario de sesión nueva, sin el gestor (lo mismo que el botón de la bienvenida cuando no hay ninguna). Dentro del gestor, **+ Nueva sesión** muestra el mismo formulario. En los dos casos abre Claude dentro de tmux (`tmux -L clawgraph`).

- **Carpeta de trabajo:** una de las carpetas donde has usado Claude recientemente (con su repo y su rama) u otra ruta absoluta (vale `~/…`). **Elegir carpeta…** abre el selector de carpetas de la app, con su tema: un clic entra en una carpeta, la flecha sube y **Usar esta carpeta** elige la que estás viendo. Marca los repos git con su rama, tiene accesos a tu carpeta personal, a la raíz y, en WSL, a tu carpeta de Windows y sus unidades (`/mnt/c`…), un filtro por nombre (Enter entra en la primera que casa y borrar con el filtro vacío sube) y la opción de ver las carpetas ocultas. También puedes escribir o pegar una ruta arriba. Esc vuelve al formulario. Solo desde este PC.
- **Conversación:** nueva, o continuar la última de esa carpeta (`--continue`). Para retomar una concreta, búscala en las listas y pulsa **Reabrir** (`--resume <id>`).
- **Nombre:** viene relleno con el nombre de la carpeta de trabajo y cambia con ella mientras no lo toques; puedes escribir otro (o dejarlo vacío para el nombre de siempre).
- **Guardarla en y favorita:** opcionales. Se aplican, como el nombre, en cuanto la sesión se registra. Si abres el formulario desde el gestor estando dentro de una carpeta, esa carpeta viene ya elegida.
- **Cómo se lanza:** con `bash -lic 'exec claude …'`, para que tenga el mismo PATH que tu terminal. No se pasan opciones de permisos: se aplican tus ajustes de siempre.
- **Tras «Arrancar»:** el formulario del botón **+** se cierra (la conversación de la sesión se abre sola en cuanto aparece). El del gestor sigue abierto, con el nombre de vuelta al de la carpeta, para que puedas arrancar otra enseguida (se cierra con ✕ o Esc).
- **Mientras arranca:** aparece al momento como «(arrancando)» y se abre su conversación. Si pregunta si confías en la carpeta, la pregunta sale ahí con botones para contestar. En cuanto se registra, pasa a ser la sesión normal.
- **Verla en tu terminal:** `tmux -L clawgraph attach -t <nombre>` (el nombre de la sesión de tmux sale con `tmux -L clawgraph ls`).

## Sesiones cerradas: reabrir y archivar

Las sesiones que se cierran mientras el visor está en marcha siguen en las tarjetas (como «cerrada») si tuvieron actividad hoy. Su menú **⋮** (arriba a la derecha de la tarjeta) ofrece:

- **Reabrir**: la retoma con `claude --resume <id>` dentro de tmux, en su carpeta (como en **Sesiones**), con su conversación completa y su nombre. Al aparecer se abre su conversación.
- **Archivar**: la oculta de las tarjetas y del grafo.

Las archivadas están en **Sesiones** → **Archivadas**. Desde ahí puedes **Reabrirlas** (y dejan de estar archivadas) o **Desarchivarlas**. Se guardan en `~/.config/clawgraph/archived.json`, así que se mantienen al reiniciar el visor. Solo se pueden archivar sesiones cerradas. Desde **Sesiones** se puede archivar cualquier conversación cerrada, aunque no tenga tarjeta.

## Cambiar el nombre de una sesión

Pasa el ratón por una tarjeta (o por la cabecera del panel de conversación) y pulsa **el lápiz**, o usa el lápiz de cada sesión en **Sesiones**, para darle a la sesión un nombre que reconozcas de un vistazo; un emoji delante ayuda.

- Solo cambia cómo se ve en ClawGraph: tarjetas, grafo, conversación, chats entre sesiones y PRs. Claude y los mensajes entre sesiones (`SendMessage`) siguen usando el nombre real, que aparece en gris bajo el tuyo y al pasar el ratón.
- Se guarda en `~/.config/clawgraph/aliases.json` por id de sesión, así que se mantiene al reiniciar el visor.
- Para volver al nombre original: deja el campo vacío o pulsa «Volver a …».

## Compactar

**Compactar** está en el menú **⋮** de cada tarjeta abierta (arriba a la derecha). Solo se puede usar con la sesión **en espera** y corriendo en tmux; si no, aparece desactivado con el motivo.

- El botón solo abre un diálogo de confirmación con la sesión, su contexto actual y la rama.
- El foco está en «Cancelar», y `/compact` solo se envía si pulsas «Compactar».
- Justo antes de enviarlo se comprueba que la sesión sigue en espera.

## Cerrar una sesión

**Cerrar sesión** está en el menú **⋮** de cada tarjeta abierta. La cierra como con `/exit`: su conversación queda guardada y la tarjeta pasa a «cerrada», desde donde puedes reabrirla (o desde **Sesiones**).

- Pide confirmación, con el foco en «Cancelar». Avisa si la sesión está trabajando (lo que tenga a medias se interrumpe) o si corre en tu terminal, fuera de tmux.
- El servidor le manda SIGTERM tras comprobar que el proceso es `claude` (SIGKILL si a los 4 s no ha salido), igual que al salir de la app.

## Enlaces en el chat

Las URL que aparecen en los mensajes (las de una PR de GitHub, por ejemplo) y los enlaces de markdown (`[texto](url)`) se pueden pulsar. Se abren en tu navegador de siempre, con tus sesiones iniciadas, y no en la ventana del visor, que usa un perfil aparte. Desde otro dispositivo (modo remoto) se abren en una pestaña nueva de ese navegador.

Las tablas de markdown que escriben las sesiones (`| col | col |` con la fila `|---|---|` debajo) se ven como tablas. Si son más anchas que el panel, se desplazan de lado.

## Abrir una terminal en la carpeta de una sesión

**Abrir WSL aquí** (en Linux, **Abrir terminal aquí**), en el menú **⋮** de cada tarjeta, abierta o cerrada, abre una terminal en la carpeta de esa sesión: para lanzar los tests o lo que necesites sin buscar la ruta.

- En WSL abre una pestaña de Windows Terminal con tu misma distribución (`wsl.exe --cd <carpeta>`); si no tienes Windows Terminal, la consola de Windows. En Linux usa la terminal del escritorio (`x-terminal-emulator`, `gnome-terminal`, `konsole`…).
- La carpeta es la actual de la sesión (si se ha movido a un worktree, esa).
- Solo aparece al usar el visor desde este equipo: desde otro dispositivo (modo remoto) no se ofrece, porque la ventana se abriría en el PC.

## PRs y merge

La pestaña **PRs** muestra las PRs abiertas de cada repositorio de GitHub de las sesiones abiertas, sacadas del remoto `origin` de su `.git/config`. Usa tu `gh` (el de WSL en Windows), con tu login, y se refresca cada 60 s o con «↻ Actualizar». La conversación de la sesión seleccionada sigue abierta a la derecha, igual que en el grafo: al pulsar una tarjeta en PRs se abre la suya, y se cierra con ✕ o Esc.

- **Qué muestra de cada PR:** estado de merge, revisión, checks (pasa el ratón para ver cuáles fallan), ramas, tamaño, etiquetas y qué sesión trabaja en esa rama. La tarjeta de cada sesión también enseña la PR de su rama: con la sesión ya seleccionada, un clic en esa línea abre la pestaña PRs. En una tarjeta no seleccionada, el clic solo la selecciona, para no saltar a PRs sin querer al cambiar de sesión.
- **Cuándo se puede mergear:** el botón «Mergear…» solo se activa si GitHub la da por mergeable (`CLEAN`, `HAS_HOOKS` o `UNSTABLE`), no es borrador y tienes permiso de escritura. Si no se puede, indica el motivo.
- **Cómo se confirma:** el diálogo deja elegir el método (solo los que permite el repo) y si borrar la rama remota.
- **Salvaguardas del merge:**
  - Se ejecuta `gh pr merge --match-head-commit <sha>`, así que si alguien ha subido commits después de que vieras la PR, GitHub lo rechaza.
  - Nunca se usa `--admin`, de modo que las reglas de protección de la rama se respetan.
  - Solo se aceptan repos de las sesiones abiertas.
  - `gh` se ejecuta desde la carpeta de ClawGraph y nunca toca los working trees de las sesiones.
  - Cada merge queda registrado en la salida del servidor.

## Equipo: ¿en qué está cada persona?

La pestaña **Equipo** (junto a PRs) no tiene que ver con las sesiones (por eso en ella no salen sus tarjetas): responde a una pregunta, **¿está trabajando cada persona del equipo y en qué?**, con lo que se ve en GitHub a través de tu `gh`: lo público y lo privado a lo que tu cuenta tenga acceso. No usa Jira.

Empieza **en blanco**: no sigue a nadie hasta que añades a las personas que quieras por su login de GitHub. Mientras el equipo esté vacío no consulta GitHub.

- **Cuándo se actualiza:** si hay alguien en el equipo, al arrancar ClawGraph (el servidor, no al abrir otra ventana) si los datos tienen más de 12 horas, y cuando pulsas «Actualizar ahora». No hay actualización periódica. Tarda 1–3 minutos (GitHub limita las búsquedas), y mientras tanto se siguen viendo los datos anteriores.
- **Qué mira:** de cada persona, en los últimos 14 días:
  - sus commits en la rama por defecto de cualquier repo, y en **todas las ramas** de los repos del equipo y de los repos en los que ha tenido PRs en los últimos 90 días o commits en la rama por defecto en los últimos 14 (así se ve el trabajo en ramas feature antes del merge);
  - sus PRs, las reviews que ha hecho a otros y las que tiene pendientes.
- **Qué enseña:**
  - **Alertas** (con su contador, «N alertas», junto al título y en la pestaña Equipo): quien lleva 2 o más días laborables sin actividad (rojo a partir de 5), PRs con el CI en rojo, con cambios pedidos, esperando review, abiertas hace mucho o aprobadas sin mergear (las PRs en borrador no dan alertas, tampoco como reviews pendientes), reviews pendientes desde hace días y commits sin clave de ticket («ver cuáles» los lista, con enlace a cada uno). Se pueden ordenar por gravedad (rojo, ámbar, azul), por persona o por fecha (lo más reciente arriba); el orden elegido se recuerda. Cada alerta lleva a la derecha su fecha (pasa el ratón para ver de qué es): la última actividad, cuándo se abrió la PR o su último cambio, cuándo se pidió la review o el último commit sin ticket.
  - **Vista:** el botón de cada alerta la oculta y la quita del contador. Las ocultas están en «Ver las vistas (N)», con **Recuperar** por si te equivocas. Si la situación cambia (otra fecha de última actividad, pasa de ámbar a rojo, se pide otra review, aparece otro commit sin ticket), es una alerta nueva y vuelve a salir. Se guardan en `~/.config/clawgraph/alertas-vistas.json` (como mucho 120 días).
  - **Una tarjeta por persona:** estado, última actividad, tira de 7 días, en qué trabaja (agrupado por ticket) y contadores. Cada tarjeta puede ir a la semana anterior con «‹ 7 días antes».
  - **La ficha** de la persona que pulses: en qué ha trabajado por ticket, PRs abiertas, reviews que le esperan, lo mergeado, las reviews hechas y todos sus commits.
- **Quién está en el equipo:** se añade (por login de GitHub) o se quita abajo del todo, y entra en la siguiente actualización (al arrancar o con «Actualizar ahora»). La lista está en `~/.config/clawgraph/equipo.json`.
- **Repos revisados rama a rama:** debajo, en su propia sección. La lista se despliega con un clic, se quita un repo con su **×** y se añade escribiendo `dueño/nombre` o su URL (se comprueba en GitHub que existe). También sugiere, con un botón **+**, los repos donde el equipo ha tenido commits o PRs y que no están en la lista. Esta lista solo hace falta para ver commits en ramas sin PR en repos donde nadie ha tenido PRs en 90 días ni commits en la rama principal en 14: lo demás (rama principal, PRs, reviews) se busca en todo GitHub. Se guarda en el mismo `equipo.json`. Los datos recogidos se guardan en `~/.cache/clawgraph/equipo.json`.
- Una alerta roja significa «pregúntale», no «no trabaja»: no se ven los análisis, las reuniones, el soporte ni el trabajo hecho fuera de GitHub.
- La recogida también se puede lanzar a mano: `python3 build_team_activity.py equipo.json --out datos.json` (con `equipo.json` = `{"users": ["login", …], "repos": ["dueño/nombre", …]}`) (escribe el JSON y una línea `OK: …`).

## Ajustes y tema

El botón del engranaje, arriba a la derecha, abre **Ajustes**: a la izquierda, la lista de ajustes; al pulsar uno, se abre a la derecha. Hay tres:

- **Idioma**: español, inglés, francés o alemán. Al cambiarlo, la página se recarga. La primera vez se elige al abrir la app (ver arriba). Se traduce toda la interfaz; lo que viene de fuera se queda como llega: las conversaciones, la pantalla de Claude Code y algunos mensajes y avisos del servidor (errores, progreso de la vista «Equipo»), que siguen en español.
- **Tema**: cambia el aspecto de toda la interfaz y, con **Pixel art**, el del grafo.
- **Ayuda**: **Ver el recorrido otra vez** y **Cómo funciona** (lo mismo que el botón **?**).

Temas:

- **Moderno**: la interfaz de siempre, oscura y con bordes redondeados.
- **Retro**: pixelada, como una consola de 8 bits. Usa fuentes de píxeles, esquinas rectas, botones en relieve que se hunden al pulsarlos y sombras duras. Las animaciones van a saltos y la pantalla lleva unas líneas suaves de monitor CRT.

Cada tema tiene **variantes**, que son combinaciones de colores del mismo tema. Moderno tiene cinco: **Original**, **Carbón frío**, **Grafito cálido**, **Pizarra profunda** y **Gris neutro**; en ellas los bloques de código tienen su propio fondo, y el anillo de la sesión abierta y el botón «Detener» van en el color de acento. Retro tiene otras cinco: **Original**, **Monocromo técnico** (pizarra fría con cian), **Ámbar y carbón**, **Bosque y cobre** y **Ciruela y cian**. Cada tema recuerda su variante. Los colores de cada sesión (nodos, flechas y tarjetas) no cambian con la variante.

**Pixel art** (casilla en la misma página, marcada de serie; solo con el tema Retro: con Moderno el grafo va siempre en círculos y la casilla queda desactivada): las sesiones flotan en un cielo nocturno de píxeles, con luna, estrellas que titilan, alguna estrella fugaz, nubes que cruzan, montañas y una casita entre los pinos con humo en la chimenea. Cada muñeco lleva encima una **barra de vida**: llena con el contexto vacío, pierde segmentos según se llena (verde, ámbar o rojo), y la sesión abierta se marca con una flecha que bota encima. Sin marcar, el grafo de siempre: cada sesión en un círculo con el arco de contexto alrededor y un anillo en la abierta. Con «reducir movimiento» en el sistema, el cielo se queda quieto.

El tema, la variante y el pixel art se aplican al momento y se guardan en el navegador (cada navegador o dispositivo recuerda los suyos).

## Vistas

Los iconos de la interfaz son de línea, sencillos, y van dibujados en la propia página: se ven igual en cualquier sistema, sin depender de sus emojis.

Tres pestañas: **Grafo** (la inicial), **PRs** y **Equipo** (esta, sin relación con las sesiones: ver arriba). Las flechas cuentan los mensajes de hoy (desde las 00:00), y solo las sesiones cerradas con actividad hoy tienen tarjeta.

No hay avisos de confirmación (mensaje enviado, texto copiado, sesión movida…): el resultado se ve en la propia interfaz. Solo sale un aviso abajo cuando algo falla.

- **Grafo**: las sesiones como nodos y el número de mensajes en cada sentido. Las flechas van del color de quien escribe y son algo más gruesas cuantos más mensajes hay. Si el último es de hace menos de 2 minutos, la flecha brilla y unos puntos avanzan por ella hacia el destinatario. Haz clic en una flecha para abrir el **chat** entre esas dos sesiones.
  - **Mover los nodos**: arrastra una sesión (su muñeco, o su círculo sin pixel art) a donde quieras; sus flechas y subagentes lo siguen. Al soltar se guardan las posiciones de todos los nodos de la pestaña, así que los demás ya no se recolocan solos, y las sesiones nuevas van a un hueco libre. El encuadre se ajusta al soltar para que quepa todo. Esc durante el arrastre lo cancela. **Recolocar** (botón pequeño abajo a la izquierda del grafo; sale si has movido algún nodo de la pestaña y pide dos clics) vuelve a la colocación automática de esa pestaña.
  - **Pestañas del grafo** (encima del dibujo): **Todas** muestra siempre todas las sesiones; **+** crea otra pestaña y te deja escribir su nombre. Doble clic en una pestaña cambia el nombre (Enter guarda, Esc cancela) y su **✕** la borra con un segundo clic (sus sesiones siguen en «Todas»). Si alguna sesión de una pestaña está trabajando, la pestaña lleva delante el muñeco de Claude Code trabajando (al pasar el ratón, cuántas); «Todas» lo lleva si trabaja cualquiera. Desde PRs o Equipo, el mismo indicador aparece en el botón **Grafo**. Dentro de cada nodo del grafo está también el muñeco, del color de la sesión, y su animación cambia según lo que hace: libre medita, piensa, escribe la respuesta, lee o busca en el código, lo edita, ejecuta comandos (con animaciones propias para git, PRs con `gh`, tests, compilar, instalar dependencias y desplegar), busca en internet, usa MCP (Jira/Confluence y GitHub aparte), lanza subagentes o los espera, escribe a otra sesión, planifica, carga una skill, compacta, te pregunta, pide permiso, tiene un menú abierto, arranca o está cerrada. Si está libre y tienes su panel abierto, deja de meditar y se sienta a su escritorio con un café, atenta a lo que le escribas. Además, unos segundos al terminar el turno, cuando falla una herramienta, al recibir un mensaje de otra sesión y al mergear una PR de su repo desde el visor. Las animaciones son de [Clawd 400](https://github.com/khiqwq/clawd-400) (ver «Créditos»). Bajo el nombre no va el estado (lo dice el muñeco) ni el contexto (lo dicen la barra de vida o el arco y la cabecera del panel): solo el engranaje de subagentes trabajando, si los hay.
    - **Las sesiones que arrancas o reabres entran en la pestaña en la que estás** (desde «Nueva sesión», «+ Arrancar una sesión aquí» o «Reabrir»), y ya salen en ella mientras arrancan. En «Todas» no se les asigna pestaña (una reabierta conserva la que tenía).
    - **Cada pestaña recuerda su panel abierto** (la conversación de una sesión o el chat entre dos sesiones): al cambiar de pestaña se cierra el de la que dejas y se reabre el que tenías en la que llegas. Se recuerda también si recargas la página.
    - Arriba solo salen las **tarjetas** de las sesiones de la pestaña activa (en «Todas», todas). Si la pestaña está vacía, sale «+ Arrancar una sesión aquí». En PRs siempre salen todas.
    - Cada sesión está como mucho en una pestaña. Para llevarla a una, **suelta su nodo sobre el nombre de la pestaña**. Soltarlo sobre «Todas» la saca de su pestaña.
    - Una sesión arrancada con «Nueva sesión» mientras estás en una pestaña entra en esa pestaña. Las que arrancas desde tu terminal salen solo en «Todas» hasta que las muevas.
    - Si una sesión de la pestaña se escribe con otra que está en otra pestaña (o sin pestaña), esa otra aparece **atenuada** («↗ en «…»») con su flecha; un clic en ella te lleva a su pestaña.
    - Cada pestaña recuerda su propia colocación. Las pestañas, la pestaña de cada sesión y las posiciones se guardan en `~/.config/clawgraph/grafo.json`; la pestaña que estás viendo es de cada ventana.
  - **Clic en el círculo de una sesión** (o en su tarjeta) para abrir su **conversación** en un panel a la derecha. Otro clic en el mismo círculo, ✕ o Esc lo cierran. Doble clic en una tarjeta la abre desde cualquier pestaña. Para hacerlo más ancho o más estrecho, arrastra su borde izquierdo; el ancho vale para los tres paneles laterales (conversación, chat entre sesiones y subagente) y se recuerda. Doble clic en ese borde vuelve al ancho de siempre.
    - El panel se abre siempre en *Conversación*; *Terminal* solo si lo eliges (y se mantiene mientras sigas en esa sesión).
    - *Conversación*: el transcript completo en burbujas de chat, con el mismo formato que el chat entre sesiones (ver más abajo). Lo tuyo va a la derecha, en verde, sin avatar y sin nombre, como en WhatsApp (solo se marca «Respuesta» o «Comando» cuando lo es); lo de Claude y lo de otras sesiones, a la izquierda, con su avatar y su color. Claude firma con el nombre de la sesión (el que le hayas puesto con el lápiz, si lo cambiaste). Los mensajes con otras sesiones llevan sus ✓ / ✓✓ y salen recortados si son largos. Las herramientas van agrupadas (lo que despliegas se queda desplegado hasta que lo vuelves a pulsar), las compactaciones marcadas con el contexto de antes y de después, y los mensajes de otras sesiones. Incluye los mensajes que escribes mientras Claude trabaja.
    - Mientras Claude trabaja, abajo aparece su línea de estado como en la terminal: «✻ Transfiguring… (5m 9s · ↓ 29.6k tokens)» y debajo las herramientas en curso. Si la sesión corre en tmux, se lee de su pantalla (mismo verbo y datos); si no, se compone con el tiempo del turno y los tokens generados según el transcript.
    - *Terminal*: la pantalla real del terminal en vivo (requiere tmux), útil para ver menús de permisos.
    - En la cabecera, junto a Conversación/Terminal, el **modelo y el esfuerzo** de la sesión («Opus 5.5 · alto»): los de su última petición a Claude, también el esfuerzo «solo esta sesión», que no queda en la configuración. Si los cambias con `/model` o `/effort`, se actualizan al momento. Detrás va el **contexto usado** («Opus 5.5 · alto · 412k de 1M (41%)»), con el % en verde, ámbar o rojo; al pasar el ratón, los tokens exactos. No viene en los transcripts: se deduce del modelo (1M en Opus, Sonnet y Fable 5 o posteriores y en los «[1m]», 200k en el resto) o lo fijas con `--context-window`.
    - Abajo, la caja para escribir y las teclas rápidas. Lo que escribes y no envías se guarda por sesión: sigue ahí aunque cambies de vista o de sesión, o recargues la página (se olvida a los 14 días).
    - **Contestar desde aquí**: cuando Claude espera tu respuesta en un menú de la terminal (un permiso, una pregunta con opciones, la confianza en una carpeta nueva…), aparece encima de la caja la tarjeta «● Claude espera tu respuesta» con esas mismas opciones como botones, y «Cancelar (Esc)».
      - Las opciones se leen de la pantalla de la sesión (hace falta tmux), así que coinciden con lo que ves en Terminal. Al pulsar una, el visor comprueba que el menú sigue siendo el mismo, mueve la selección con ↑/↓, comprueba que ha llegado y pulsa Enter.
      - En las preguntas de casillas, cada clic marca o desmarca una opción; al terminar, «Submit» y luego «Submit answers» en el repaso. Cuando Claude hace varias preguntas a la vez (pestañas arriba: «Alcance · Cómo apagar · Submit»), el botón es «Next →», que guarda lo marcado y pasa a la siguiente.
      - «Type something» («Type something else» en las versiones recientes de Claude Code) abre un campo para escribir tu propia respuesta. En las preguntas de una respuesta, «Responder» la envía; en las de casillas, «Añadir» la marca como una opción más (luego «Submit» o «Next»). Esta opción nunca se elige vacía: en la terminal, Enter sin texto rechaza la pregunta.
      - **`/effort` y `/model` tienen su propia interfaz**:
        - `/effort`: botones Bajo · Medio · Alto · Muy alto · Máximo, el interruptor de Ultracode y el coste estimado.
        - `/model`: la lista de modelos (con «✔ actual» y «Más modelos») y, debajo, el esfuerzo de ese modelo.
        - Al terminar, **Guardar como predeterminado** (también para las sesiones nuevas), **Solo esta sesión** o **Cancelar**.
      - **`/usage`** (también `/status`, `/config` y `/stats`) abre «Ajustes de Claude Code» con sus pestañas:
        - **Uso**: barras de la sesión actual y de la semana, con cuándo se reinician, qué está gastando tu uso, créditos y el coste de esta sesión. «Por día» y «Por semana» cambian el periodo del desglose.
        - **Estado**: versión, cuenta, modelo, servidores MCP…
        - **Estadísticas**: Resumen o Modelos, y Todo · Últimos 7 días · Últimos 30 días, con las gráficas de Claude Code.
        - **Configuración**: los ajustes de Claude Code, en solo lectura. Para cambiarlos, usa `/config` en la vista Terminal.
        - ✕ lo cierra.
      - **Otros diálogos de Claude Code** que no son una lista de opciones: sale «● Claude Code espera en un diálogo» con ese trozo de la pantalla y las teclas que indica su pie (←, →, Tab, atajos de una letra…), más «Cancelar (Esc)» y «Aceptar (Enter)».
      - **Al momento:** cada clic devuelve la pantalla ya actualizada (unos 120-200 ms), sin esperar al refresco periódico.
      - **Con un menú o diálogo abierto no se puede escribir en la caja:** el texto caería dentro y su Enter guardaría la opción marcada. Contéstalo o cancélalo primero.
    - **Comandos** (`/effort`, `/context`, `/model`…): escríbelos en la caja como en la terminal. En la conversación salen como mensaje tuyo marcado «Comando», con su resultado debajo (plegado si es largo). Si el comando abre un diálogo, contéstalo con la tarjeta de arriba.
    - **Imágenes**: pégalas en la caja con Ctrl+V (también una imagen copiada desde Archivos), arrástralas encima o elígelas con «Imagen», junto a las teclas rápidas (en el móvil, desde la galería o la cámara). Ves una miniatura con ✕ para quitarla antes de enviar. Al enviar, el mensaje lleva una línea «Imagen adjunta: <ruta>» por imagen y Claude la abre con su herramienta de lectura; en tu bocadillo se ve la imagen.
      - Se guardan en `~/.cache/clawgraph/imagenes/` (solo legibles por tu usuario) y se borran a los 30 días. Hasta 10 MB cada una; PNG, JPEG, GIF o WebP.
      - Como la carpeta está fuera del proyecto, según tus permisos Claude puede pedirte confirmación para leerla: contéstale desde la vista Terminal o añade `Read(~/.cache/clawgraph/imagenes/**)` a los permisos permitidos de Claude Code.
    - Las tarjetas tienen siempre las mismas filas y el mismo ancho, para que no se muevan bajo el ratón al cambiar de sesión.
  - **Tiempos**: «Y trabajando» bajo cada sesión, con un reloj delante (al pasar el ratón, desde cuándo está abierta). Bajo el nombre no va el número de mensajes: ya se cuentan en las flechas.
    - «Trabajando» suma la duración de los turnos de Claude (`turn_duration`) más el turno en curso.
    - Cada subagente muestra cuánto lleva trabajando (o cuánto tardó, si ya terminó).
  - **Contexto**: la barra de vida encima de cada muñeco (o, sin pixel art, el arco alrededor del nodo) y la cabecera de su panel indican cuánto de la ventana de contexto está usando la sesión. Es verde por debajo del 50 %, ámbar hasta el 80 % y rojo a partir de ahí.
    - Se calcula con el `usage` de su última respuesta (`input + cache_creation + cache_read`).
    - La ventana no viene en los transcripts: se deduce del modelo (1M para Opus/Sonnet/Fable 5, 200k para Haiku). Fuérzala con `--context-window 200000` si hace falta.
    - Al pasar el ratón ves los tokens exactos, el modelo y el coste acumulado. Las tarjetas muestran una barra con lo mismo.
  - **Qué está haciendo**: bajo el nodo, una palabra según la herramienta en curso: «▶ Leyendo», «Buscando», «Escribiendo», «Ejecutando», «Probando» (tests), «Versionando» (git y gh), «Navegando», «Consultando» (MCP), «Delegando» (subagentes), «Planificando», «Estudiando» (skills), «Pensando», «Compactando», o «Esperando» si solo queda algo en segundo plano. El detalle («▶ Herramienta: descripción») sale al pasar el ratón, en la tarjeta y en la conversación. **Clic en esa palabra** abre la vista **Histórico** de su panel (también con el botón «Histórico», junto a «Conversación» y «Terminal», aunque la sesión esté libre): todas las herramientas que ha usado, de la más reciente a la más antigua, agrupadas bajo cada mensaje tuyo, con la hora, la palabra de cada una, el detalle y cuánto duró; arriba, cuántas veces ha hecho cada cosa (clic en una para filtrar). Junto al nodo, cada subagente muestra solo su nombre y el tiempo que lleva; su descripción y su comando actual, en el tooltip y en su panel.
  - Junto a cada sesión aparecen sus **subagentes**: en ámbar con pulso los que están trabajando ahora, y en verde ✓ los terminados en los últimos 10 min. Pasa el ratón por encima para ver la descripción, desde cuándo trabajan y si llevan rato sin escribir. La tarjeta de la sesión muestra un engranaje con el número de activos.
  - **Clic en un subagente** para abrir a la derecha un panel con lo que está haciendo, en vivo: la tarea que recibió, lo que va escribiendo y cada herramienta con su entrada y su resultado (despliégala para verlos; ✓ / ✗ / ··· si sigue en curso). Arriba se ven su estado, cuánto lleva, el modelo, el contexto usado y el comando actual. Se abre encima del panel de conversación, si está abierto, y al cerrarlo vuelves a ella. Se cierra con ✕, Esc o volviendo a hacer clic en el subagente. Se lee de `subagents/agent-<id>.jsonl` de forma incremental (`/api/agent`); si el transcript pasa de 2 MB, se muestra solo el final.
  - El estado sale del transcript: lanzamiento (`Agent`), reanudación (`SendMessage` aceptado), hand-back, `task-notification` y el resultado de los agentes en primer plano. Lo complementan `subagents/agent-<id>.meta.json` (tipo) y la fecha de su `.jsonl` (última actividad). Los agentes de una ejecución anterior de la sesión (antes de un `claude -r`) no se muestran como activos.
  - **Chat entre dos sesiones** (clic en una flecha): toda su conversación, como un grupo de WhatsApp en el que eres observador (solo lectura). Cada burbuja lleva quién lo dice y a quién («A → B»), con su color, el resumen del mensaje en negrita y, debajo, la hora y si ha llegado: ✓ enviado y aún no recibido, ✓✓ entregado (al pasar el ratón, a qué hora y cuánto tardó), una señal de advertencia si no se pudo entregar.
    - **Formato común de los dos chats** (este y la conversación de una sesión): el nombre va dentro de la burbuja y la hora debajo del mensaje. Los mensajes seguidos del mismo remitente (menos de 5 min entre ellos) no repiten nombre ni avatar. Al cambiar de día sale un separador, como en WhatsApp: «Hoy», «Ayer», el día de la semana para 2 y 3 días atrás y, desde 4 días atrás, la fecha entera («2 de diciembre de 2026»). Al subir, el día de lo que estás leyendo queda flotando arriba (salvo si es hoy).
    - Sale el historial completo. La cabecera dice cuántos mensajes hay en total y cuántos son de hoy, que son los que cuentan las flechas.
    - Los mensajes largos salen recortados, con «Leer más» (desplegarlo en un chat lo despliega también en el otro). «Copiar» (al pasar el ratón) copia el texto. Se actualiza en vivo.
    - La flecha de la conversación abierta queda resaltada. Se cierra con ✕, Esc o volviendo a hacer clic en la flecha. Abrir la conversación de una sesión o un subagente lo cierra.
- **Rama git**: aparece en cada tarjeta. Se lee en vivo de `.git/HEAD` del cwd de la sesión. Los cambios de rama salen en la conversación de la sesión.
- **Cambios sin commitear** (como el número de «Source Control» de VS Code): a la derecha de la rama, la tarjeta muestra **± N**, los ficheros modificados, nuevos, borrados o renombrados de la carpeta de la sesión. Al pasar el ratón sale el desglose y cuántos están ya en el índice. Sale en rojo si hay conflictos y no sale si no hay cambios. Se recalcula cada 10 s, solo para las sesiones abiertas, con `git status --no-optional-locks`: no bloquea el repo ni estorba a un commit de la sesión. **Al pulsarlo** se abre la lista de esos ficheros, agrupados (con conflicto, modificados, nuevos, renombrados, borrados), con las líneas añadidas y quitadas de cada uno y una marca en los que ya están en el índice; «Actualizar» la vuelve a leer.

## Capturas

Las del README salen de `docs/capturas/demo.py`, que monta una demo con datos inventados y arranca el visor de verdad con ella, aislado del resto del equipo:

- Cinco sesiones en inglés (prompts, respuestas, herramientas, un subagente, una pregunta pendiente y mensajes entre ellas), cada una dentro de un tmux propio de la demo con una pantalla fija de Claude Code, para que salgan la caja de escribir, la vista Terminal, la línea de estado y la pregunta con sus botones.
- Repos git reales con cambios sin commitear, un `gh` falso con PRs inventadas (no sale nada a la red) y los datos de la vista «Equipo» ya recogidos, de cuatro personas inventadas.
- Su propia configuración, caché y servidor tmux: no ve tus sesiones ni toca tu `~/.config/clawgraph`.

```bash
python3 docs/capturas/demo.py            # en http://localhost:8767/; Ctrl+C la para y lo borra todo
python3 docs/capturas/demo.py --port 9000 --dir /tmp/demo   # otra carpeta (se conserva al salir)
```

La primera vez la página se recarga una vez para ponerse en inglés (el idioma de la demo). Las capturas son de 1600 × 1000 (la de PRs, de 1600 × 600), con el tema Retro y pixel art (`graph-circles.png`, sin él).

## Créditos

Las animaciones del muñeco (Clawd) son de **Clawd 400 by 风花叶 — CC BY 4.0** ([github.com/khiqwq/clawd-400](https://github.com/khiqwq/clawd-400), licencia [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)); van en `clawd.json`, y la lista de qué animación corresponde a cada acción está en `CRAB_ACTIONS` (`index.html`). Cambio: el naranja del muñeco y su sombra pasan al color de cada sesión. La pantalla de carga muestra una al azar de las 400, sin cambios, desde `clawd-carga.jsonl`. Es arte de fans no oficial: Claude, Claude Code y el personaje de Clawd son de Anthropic, y la licencia no da derechos sobre ellos.

Las fuentes del tema «Retro» están en `fuentes/` y tienen licencia [SIL Open Font License 1.1](https://openfontlicense.org/) (textos en `fuentes/OFL-*.txt`): **VT323** (© 2011 The VT323 Project Authors) y **Press Start 2P** (© 2012 The Press Start 2P Project Authors, nombre reservado «Press Start 2P»). Se usan sin modificar.
