# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Qué es

ClawGraph es un visor web local, en vivo, de las sesiones de Claude Code de esta máquina: mensajes entre sesiones (`SendMessage` ⇄ `<cross-session-message>`), prompts, subagentes, contexto usado, rama git y PRs. Además deja escribir a las sesiones (vía tmux), arrancarlas, compactarlas y mergear PRs. Proyecto de código abierto (MIT).

Idioma: el código, los textos de la interfaz (luego traducidos), los comentarios, los mensajes de los scripts y la documentación van en español; solo README.md va en inglés. README.es.md es la documentación de usuario completa y README.md un resumen para GitHub: actualiza README.es.md cuando cambie un comportamiento visible, y README.md si cambia algo de lo que resume (funciones, requisitos, instalación, seguridad).

## Comandos

Sin build, dependencias, tests ni linter: Python 3.8+ de la librería estándar y un HTML con JS vanilla.

```bash
python3 server.py --port 8766            # instancia de desarrollo en primer plano (la "de verdad" suele ocupar el 8765); resto de opciones en --help
python3 -m py_compile server.py          # comprobación de sintaxis
python3 comprobar_idiomas.py             # textos de la interfaz sin traducir (en, fr, de)
./empaquetar.sh <versión>                # paquetes de release en dist/
./clawgraph.sh --status | --stop         # instancia en segundo plano (log en /tmp/clawgraph-<puerto>.log)
python3 docs/capturas/demo.py            # demo con datos inventados para las capturas del README (puerto 8767, aislada)
```

- `index.html` se lee del disco en cada petición: basta con recargar el navegador (las pestañas abiertas detectan el cambio por el mtime y ofrecen recargar). Los cambios en `server.py` exigen reiniciar el servidor.
- Para probar endpoints a mano: los GET aceptan peticiones desde 127.0.0.1 con `Host: localhost:<puerto>`; los POST además necesitan la cabecera `X-CG-Token`, que solo aparece incrustada en la página servida.
- Antes de probar `/effort` o `/model` en una sesión real, lee [docs/pantalla-terminal.md](docs/pantalla-terminal.md): pueden cambiar `~/.claude/settings.json` del usuario.

## Arquitectura

Dos ficheros hacen casi todo: `server.py` (backend) e `index.html` (frontal, con CSS y JS en línea). La vista «Equipo» usa además `build_team_activity.py`.

### Backend (`server.py`)

- **`Store`** es el estado global (`STORE`). Un hilo ejecuta `Store.loop` → `tick()` cada 1,5 s:
  1. `scan_registry`: lee `~/.claude/sessions/*.json` (sesiones vivas; descarta las de PID muerto) y crea un `Transcript` por sesión, buscando su `.jsonl` en `~/.claude/projects/*/`.
  2. `Transcript.poll`: lectura **incremental** del `.jsonl` desde el último offset (guarda la línea parcial). Antes de parsear JSON aplica un filtro barato por bytes: un tipo de registro nuevo tiene que entrar en ese filtro para llegar a `handle()`.
  3. `scan_git` (rama desde `.git/HEAD`, repo desde el remoto `origin`, compatible con worktrees), `scan_agents` (subagentes en `subagents/agent-<id>.jsonl` y `.meta.json`), `scan_tmux` y `scan_spinners` (pantalla de tmux).
- **Eventos**: `Transcript.handle()` emite eventos con `kind` (`prompt`, `atext`, `tool`, `ask`, `answer`, `branch`, mensajes entre sesiones, subagentes…) a `Store.events`, con un `seq` creciente. El estado derivado por sesión (contexto, coste, turnos, herramientas en curso, subagentes) vive en el `Transcript` y se vuelca al dict de la sesión.
- **Mensajes a mitad de turno**: lo que llega mientras Claude trabaja (prompts, mensajes de peers y subagentes, `task-notification`) se escribe como `attachment` con `attachment.type == "queued_command"`, no como registro `user`. `handle()` lo convierte en el registro `user` equivalente (marcado `queued`, que no reinicia el turno). Si Claude Code cambia de formato otra vez, mira qué tipos de registro aparecen en el `.jsonl` alrededor del texto que falta.
- **Hilos aparte** (lentos, fuera del `tick`): `git_loop` (cambios sin commitear), `pr_loop` (`gh`, cada 60 s) y `Team.loop` (vista «Equipo»).
- **Vida del servidor**: cerrar la ventana de la app apaga el servidor (y las sesiones, con aviso); el lanzador lo vuelve a arrancar en cada apertura. Todo lo que haga al arrancar se repite en cada apertura de la app.
- **API**: `GET /api/state?since=<seq>` devuelve solo los eventos nuevos más la lista completa de sesiones y repos; el resto de endpoints están en `do_GET`/`do_POST`.
- Lo que el visor guarda está en `~/.config/clawgraph/` (ver **Modelo de seguridad**), cada fichero con su variable global (`ARCHIVE`, `LIBRARY`, `GTABS`…).

### Frontal (`index.html`)

- Estado global `S`. `poll()` pide `/api/state?since=S.seq` cada 1,5 s, acumula eventos y llama a `render()`, que repinta las tarjetas y la vista activa (`S.view`: `graph`, `prs` o `team`). La conversación de una sesión, el chat entre dos sesiones y el feed de un subagente son paneles laterales, uno a la vez.
- Todo se repinta en cada consulta: lo que deba sobrevivir (desplegables abiertos, menús, animaciones) se guarda fuera del DOM.
- **Textos**: la interfaz se escribe en español y todo texto visible pasa por `t('texto en español', {var})`. Todo texto nuevo lleva su traducción en `idiomas.json` en los tres idiomas (en, fr, de): `python3 comprobar_idiomas.py` dice qué falta. Los textos que genera `server.py` (errores, progreso de «Equipo») van sin traducir.
- **Iconos**: solo iconos de línea de `ICONS` (`pi()` en HTML, `piSvg()` en el grafo); en la interfaz no van emojis.
- **Tema retro**: un botón o cuadro nuevo se añade a las listas `:is(...)`/`:where(...)` del bloque `[data-theme=retro]`, y sus colores van con `var()` o `color-mix()`.
- **Tarjetas**: filas y ancho fijos para que nada se mueva bajo el ratón; una fila nueva sigue esa regla.
- El script principal va en `<script type="text/x-cg-main" id="cgMain">` y se ejecuta después de pintar la pantalla de carga, ya pasado `DOMContentLoaded` (detalle en [docs/frontend.md](docs/frontend.md)).
- El servidor sustituye `__CG_TOKEN__` por el token al servir la página.

### Modelo de seguridad (no debilitarlo)

Quien abre la página puede escribir en sesiones de Claude (que ejecutan comandos) y mergear PRs, así que:
- Solo lectura sobre `~/.claude`. Lo único que se escribe en disco está en `~/.config/clawgraph/` (`aliases.json`: nombres puestos desde el visor; `library.json`: favoritas y carpetas; `archived.json`: sesiones cerradas archivadas; `grafo.json`: pestañas y posiciones del grafo; `equipo.json`: personas y repos de la vista «Equipo»; `alertas-vistas.json`: alertas de esa vista marcadas como vistas; `aspecto.json`: tema e idioma en uso, para la página de carga del lanzador de Windows; `primera-vez.json`: idioma elegido la primera vez y si ya se ha visto el recorrido guiado, vía `POST /api/firstrun`; `remote-key`), en `~/.cache/clawgraph/imagenes/` (imágenes adjuntas) y en `~/.cache/clawgraph/equipo.json` y `equipo.lock` (datos de la vista «Equipo»).
- Imágenes: `POST /api/upload` recibe el binario (máx. 10 MB, antes de leer JSON), decide el tipo por la cabecera del fichero (`image_ext`), nunca por el `Content-Type` ni un nombre del cliente, y crea el fichero con nombre propio `O_EXCL` y modo 0600. `GET /api/image` solo sirve nombres que casan con `IMAGE_NAME_RE` dentro de esa carpeta.
- `access()`: acceso local solo desde loopback **y** con `Host` localhost (anti DNS rebinding); en modo `--remote`, con la cookie de la clave (comparada con `hmac.compare_digest`).
- Los POST además validan `Origin` y `X-CG-Token` (aleatorio en cada arranque). Un endpoint POST nuevo hay que añadirlo a la lista blanca de `do_POST`.
- Las acciones sobre el sistema (abrir terminal, abrir enlaces) solo con acceso `local`, y las rutas se toman del servidor, nunca del cliente.
- `GET /api/dirs` (selector de carpetas de «Nueva sesión») recibe la ruta del cliente, pero solo devuelve nombres de subcarpetas, nunca ficheros ni contenido, y solo con acceso `local`.
- Merge: `gh pr merge --match-head-commit <sha>`, nunca `--admin`, y solo para repos de sesiones abiertas.

## Lanzadores

`clawgraph.sh` (Linux, con la ventana `ventana.py`), `start.ps1` + `ClawGraph.cmd` (Windows: ejecutan el servidor dentro de WSL y abren la ventana `ventana.cs`) y `cgclaude.sh` (lanza `claude` dentro de `tmux -L clawgraph`). Si cambias cómo se arranca el servidor, mantén coherentes ambos lanzadores:
- `--crear-acceso` / `-CrearAcceso` también instalan el arranque automático al iniciar sesión (`~/.config/autostart/` / carpeta Inicio de Windows), con `--no-browser`.
- Paran el servidor con `pkill -f "server.py --port $PORT"`, así que `--port` debe seguir siendo el primer argumento tras `server.py`.
- Comprueban si está vivo con `GET /api/state?since=999999999` y leen el campo `remote`.

## Releases

`./empaquetar.sh <versión>` construye en `dist/` el `.deb`, el `.zip` de Windows, el `.tar.gz` de Linux y `NOTAS.md`, con permisos normalizados (0644 / 0755). Un fichero nuevo que forme parte del programa va en `APP_FILES` (o `WIN_FILES`). La ficha del Centro de aplicaciones de Ubuntu sale de `clawgraph.metainfo.xml` (AppStream: editor, licencia, icono, capturas; el `.deb` la instala con la versión y la fecha puestas); compruébala con `appstreamcli validate --no-net` tras sustituir `@VERSION@` y `@DATE@`. `.github/workflows/release.yml` lo ejecuta al subir una etiqueta `vX.Y.Z` y publica la release: `git tag vX.Y.Z && git push origin vX.Y.Z`.

## Documentación detallada

Lee el fichero que toque antes de cambiar o depurar esa parte:

- [docs/pantalla-terminal.md](docs/pantalla-terminal.md) — todo lo que lee o teclea en la pantalla de Claude Code vía tmux: menús y preguntas, diálogos (`/effort`, `/model`, `/usage`), comandos «/» y «!», enviar y detener, línea de estado. También cuando una versión nueva de Claude Code rompe un menú.
- [docs/sesiones.md](docs/sesiones.md) — ciclo de vida de una sesión y del servidor: salir y cerrar (apagado del servidor), archivar, gestor «Sesiones», abrir terminal, carpeta o enlace, modelo y esfuerzo, compactaciones, cambios git y PRs.
- [docs/frontend.md](docs/frontend.md) — piezas del frontal: arranque y pantalla de carga, paneles y chats, grafo (pestañas, arrastre), el muñeco Clawd, iconos, ajustes, idiomas, tema y variantes, markdown, tooltips, tarjetas y su menú.
- [docs/equipo.md](docs/equipo.md) — vista «Equipo»: recogida en GitHub, configuración, alertas.
- [docs/lanzadores.md](docs/lanzadores.md) — ventanas nativas `ventana.py` (GTK/WebKit, Linux) y `ventana.cs` (WebView2, Windows: SDK descargado y compilado por `start.ps1`), ventana de Chrome `--app` (y por qué va sin proxy) y arranque en Windows: sin consola, con la página de carga local (`cargando.html`) y el cambio a la ventana de la app.
