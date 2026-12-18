# Ventanas de la aplicación

Qué ventana abren los lanzadores (`clawgraph.sh`, `start.ps1` + `ClawGraph.cmd`). Las reglas de coherencia entre lanzadores están en `CLAUDE.md`.

## Ventana nativa (`ventana.py`, Linux)

Se usa si hay GTK 3 + WebKit2GTK 4.1 para Python (`has_native`); `--chrome` fuerza la ventana de Chrome.

- Es un `Gtk.Application` único (`APP_ID` `clawgraph.Visor`, fijado con `GLib.set_prgname` antes de importar Gtk, porque es el app_id de Wayland que usa `StartupWMClass`).
- `Gdk` tiene que fijarse a la versión 3.0 antes de importarlo, o se carga Gdk 4 y Gtk 3 ya no carga.
- Intercepta `delete-event` (la ✕) y pregunta a la página con `cgQuitRequest()`: si devuelve `'close'` cierra, y con `'wait'` la página muestra el aviso de salida (`openQuit`) y llamará a `window.close()` (señal `close` del WebView). La página la reconoce por el agente de usuario (`NATIVE`) y en ella no usa `beforeunload`/`pagehide`.
- Los enlaces los abre en el navegador con `decide-policy`.
- WebKitGTK no entrega a la página las imágenes del portapapeles (el evento `paste` llega vacío), así que `on_key` atiende Ctrl+V: si hay una imagen (o un fichero de imagen copiado desde Archivos) la lee con GTK (`paste_image`) y se la pasa en base64 a `cgPasteImage()` de la página; con texto no intercepta nada.
- Pruebas sin ratón: las variables de entorno `CG_TEST_CLOSE_AFTER` y `CG_TEST_JS` simulan la ✕ y un clic; `Visor(url, app_id=…)` permite probar con otro id sin chocar con la ventana abierta.

## Ventana nativa de Windows (`ventana.cs`, WinForms + WebView2)

La equivalente de `ventana.py`: una ventana de Windows de verdad que intercepta la ✕, con el mismo protocolo (`cgQuitRequest()` → `'close'`/`'wait'`), salvo el cierre: la página lo pide con `chrome.webview.postMessage('close')` (`closeAppWindow()`), porque en WebView2 `window.close()` no hace nada (Chromium solo deja cerrar las ventanas que abrió un script; comprobado) y ni siquiera llega `WindowCloseRequested`. La página la reconoce por el agente de usuario (`ClawGraphVentana/1`, `NATIVE`).

- **Preparación** (`Get-Ventana` en `start.ps1`): el repo solo lleva el fuente. El SDK de WebView2 (paquete NuGet `Microsoft.Web.WebView2`, versión fija `$wv2Version` y SHA-256 `$wv2Sha256` del `.nupkg`) se descarga una vez a `%LOCALAPPDATA%\ClawGraph\webview2-sdk\<versión>\` (solo `Core.dll`, `WinForms.dll` de `lib/net462`, `WebView2Loader.dll` de `runtimes/win-<arch>/native` y su `LICENSE.txt`). Se compila con el `csc.exe` de .NET Framework 4 (viene con Windows; solo C# 5: sin `$""`, `?.` ni `=>`) a `%LOCALAPPDATA%\ClawGraph\ventana\<hash de ventana.cs>-<versión>-<arch>\ClawGraph.exe`, con las DLL al lado. Una carpeta por compilación: una ventana abierta de la versión anterior no impide compilar la nueva, y las viejas se borran cuando ya no están en uso. Para actualizar el SDK, cambia versión y SHA-256 a la vez (el SHA-256 es el del `.nupkg` entero).
- Si falta WebView2 Runtime (viene con Windows 10 y 11; se mira en el registro de EdgeUpdate), falla la descarga o no compila, avisa y usa Chrome (`-Chrome` lo fuerza).
- **Arranque**: el lanzador la abre lo primero, con la página de carga (`ClawGraph.exe <url> <cargando.html> <carpeta de datos> [#bg #panel #text #border]`, los colores de `aspecto.json`), y ya no hace falta el juego de dos ventanas de Chrome: la propia ventana consulta `/api/state` en `127.0.0.1` (sin proxy) y, cuando contesta, navega a `<url>?boot=<barra estimada>#app` (`BootEstimate`, la misma curva que `cargando.html`). Si el servidor no arranca, `Fail` mata el proceso.
- WebView2 va con `--no-proxy-server` (el mismo retraso de 18 s que Chrome) y un perfil en `%LOCALAPPDATA%\ClawGraph\webview2`. Fondo (`DefaultBackgroundColor`) del color del tema, para que no se vea blanco.
- **Barra de título**: modo oscuro (atributo DWM 20) y, en Windows 11, colores de barra, texto y borde (35, 36, 34) = `--panel`, `--text`, `--border`, los de la cabecera de la app. La página los manda al cambiar de tema con `chrome.webview.postMessage('look #bg #panel #text #border')` (en `poll()`, junto a `look=`).
- Instancia única por puerto (mutex `ClawGraph.Ventana.<puerto>`): la segunda ejecución difunde el mensaje registrado `ClawGraph.Ventana.Mostrar` y sale; la primera se trae al frente.
- Posición, tamaño y si estaba maximizada: `%LOCALAPPDATA%\ClawGraph\ventana.txt`. Con PerMonitorV2 (nítida con escala de pantalla).
- Enlaces: cualquier navegación fuera de `<url>` (salvo `about:`, `data:` y `file:` de la página de carga) y cualquier ventana nueva se abren en el navegador predeterminado. F5, zoom y F12 (herramientas de desarrollo) son los de WebView2; el pegado de imágenes funciona sin ayuda (no hace falta `cgPasteImage`).
- Si la página no contesta a `cgQuitRequest` en 3 s, o aún está la página de carga, la ✕ cierra sin más.

## Windows: sin consola y con la pantalla de carga al instante

- `ClawGraph.cmd` sin opciones (o solo `-Pestana` / `-NoBrowser` / `-Chrome`) se relanza con `conhost.exe --headless … start.ps1 -Oculto` y sale; los accesos de `-CrearAcceso` apuntan directamente a esa orden. Con `-Oculto`, `Fail` muestra los errores en un `MessageBox` (y cierra la ventana de carga). El resto de opciones sigue en la consola.
- Orden: lo primero, la página de carga (`Write-LoadingPage` copia `cargando.html` a `%LOCALAPPDATA%\ClawGraph\` con tu tema, idioma y, en retro, las fuentes en `data:`), antes de mirar nada en WSL; después `Resolve-Distro` (`wsl.exe -l`, ~0,25 s), el servidor y, cuando contesta, la app.
- Lo que sigue (hasta las opciones de Chrome) es la ventana de Chrome; la propia (arriba) no lo necesita.
- Chrome no deja que una página `file://` consulte ni abra `localhost` (protección de la red local: la petición o la navegación se quedan colgadas, y en una ventana `--app` no hay dónde dar permiso; probado en Chrome 158). Por eso la página de carga no hace nada más que pintar, y es el lanzador quien abre la app (`Show-AppWindow` con `$over`) en otra ventana: nace detrás de la de carga (que se pone por encima de todo, `Topmost`), se recoloca encima (`PlaceOver`, en cada vuelta, porque Chrome le aplica después su propia posición), y al pintar se muestra y se cierra la de carga. Animaciones de Windows desactivadas en las dos (`NoAnim`, `DWMWA_TRANSITIONS_FORCEDISABLED`). La app recibe `?boot=` con la barra estimada (`Get-BootEstimate`, misma curva que el CSS de `cargando.html`).
- Mientras una ventana no ha pintado es transparente (`Veil`: `WS_EX_LAYERED` con opacidad 0 y `WS_EX_TRANSPARENT`), y para Chrome sigue visible. La señal de pintado es el título: `cargando.html` pasa de «ClawGraph (cargando)» a «ClawGraph…»; la app, de «ClawGraph…» a «ClawGraph» (patrón `^ClawGraph(?!…)`, que admite lo que el navegador añada). Las ventanas nuevas se reconocen por no estar antes (`CgWin.All`/`Fresh`; un método llamado `New` chocaría con `::new` de PowerShell).
- Opciones de Chrome: `--no-proxy-server` (con la detección automática del proxy activada en Windows, Chrome recién arrancado no hace ninguna petición, ni a localhost, hasta terminarla: medido 18 s frente a 0,65 s; era el gris largo con «localhost_») y `--disable-features=CalculateNativeWinOcclusion` (que pinte la ventana tapada). Si la app no pinta en 2,5 s, la de carga deja de ir por encima.
- Comprobar el servidor: con el puerto cerrado, Windows reintenta la conexión unos 2 s, así que `Test-Viewer` mira antes el puerto (`Test-Port`, límite de 150 ms). Con `-Oculto`, las comprobaciones de WSL (`Test-Requisitos`) solo se hacen si el servidor no arranca.
- Animación de la pantalla de carga: `Write-LoadingPage` coge una línea al azar de `clawd-carga.jsonl` (sin parsear el JSON; con `System.Random`, porque `Get-Random` tarda 200 ms en su primera llamada), la incrusta en `cargando.html` y deja su número en `$script:bootAnim`, que va a la app como `&anim=<nnn>` (ventana de Chrome) o `--anim=<nnn>` (`ventana.cs`), para que la pantalla de carga de la app siga con la misma.
- Tema e idioma: la app los manda al servidor (`look=` en `/api/state`, al pintar y al cambiar), que los guarda en `~/.config/clawgraph/aspecto.json` y los devuelve en `uiLook`; el lanzador los copia a `%LOCALAPPDATA%\ClawGraph\aspecto.json` (`Save-Look`) al final de cada arranque. Un cambio de tema se ve en la página de carga a partir del arranque siguiente al siguiente.
- La pantalla de carga de la propia app (`#boot`) está en [frontend.md](frontend.md).

## Linux: proxy y puerto ocupado

- `clawgraph.sh` comprueba si el visor vive (`viewer_mode`) con urllib **sin proxy** (`ProxyHandler({})`): con `http_proxy` en el entorno, urllib manda al proxy hasta la petición a `127.0.0.1`; el lanzador creía que el servidor no había arrancado, salía con error (desde el icono solo se veía el cursor de carga) y los siguientes intentos chocaban con «Address already in use». `ventana.py` pone también WebKit sin proxy.
- Antes de arrancar, si el puerto está cogido y no contesta como el visor: si es un `server.py --port <puerto>` (colgado o de otra versión) lo para y arranca de nuevo; si es otro programa, falla diciendo cuál (`ss`).

## Ventana de Chrome (resto de casos)

- Chrome/Chromium/Edge/Brave con `--app`, `--no-proxy-server` (ver arriba) y un perfil aparte (`~/.config/clawgraph/ventana`, `%LOCALAPPDATA%\ClawGraph\ventana`); `--pestana` / `-Pestana` abre una pestaña normal.
- En Wayland Chrome ignora `--class` y la ventana se identifica como `chrome-localhost__-Default` (comprobado con `WAYLAND_DEBUG=client`); por eso `app_wmclass` pone ese valor en `StartupWMClass` del `.desktop`, para que el dock la agrupe bajo el icono.
- Iconos en `iconos/` (SVG fuente, PNG para Linux, ICO para los accesos de Windows).
