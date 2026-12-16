# Sesiones: ciclo de vida, gestión y acciones del sistema

Backend y frontal de lo que se hace con una sesión fuera de escribirle: salir y cerrar, archivar, el gestor «Sesiones», las acciones que tocan el sistema (terminal, carpeta, enlaces) y los datos que se le añaden (modelo, compactaciones, cambios git, PRs).

## Detección

`pid_alive` compara `procStart` con `/proc/<pid>/stat`: tras reiniciar los PIDs se reutilizan y un registro viejo podría parecer vivo.

## Salir y cerrar

Cerrar la ventana de la app lo para todo: las sesiones abiertas (con aviso) y el servidor.

- `POST /api/shutdown`: `now` cierra las sesiones indicadas; `schedule` (`sessions`: si cerrar también las sesiones) lo programa `SHUTDOWN_GRACE` s más tarde (lo ejecuta `check_shutdown` en el `tick`) y cualquier `GET /api/state?client=<id>` de la misma ventana lo anula, porque es una recarga.
- Tras cerrar las sesiones, `exit_server` apaga el servidor (`os._exit`), salvo en modo remoto (`REMOTE_KEY`) o si otra ventana (`Store.clients`, que apunta cada `client` de `/api/state`) ha consultado hace menos de `CLIENT_ALIVE` s; es generoso porque Chrome espacia hasta un minuto las consultas de las pestañas en segundo plano.
- `kill_sessions` manda SIGTERM al `pid` del registro tras comprobar en `/proc/<pid>/cmdline` que es `claude` (SIGKILL a los 4 s), y cierra con `kill-session` las que aún arrancan.
- Se quitó a propósito el aviso de retomar al abrir la app; las conversaciones se reabren desde «Sesiones».
- Frontal: `IS_APP` (el lanzador abre `…/#app`; se guarda en `sessionStorage`), `CLIENT` (id por ventana, en `sessionStorage`), `beforeunload` (aviso del navegador, solo con sesiones abiertas) y `pagehide` → `scheduleExit(sessions)` (`fetch` `keepalive`); `sessions` solo si hubo interacción (`navigator.userActivation`), porque sin ella el navegador no ha podido preguntar. En la ventana nativa, `cgQuitRequest` y la confirmación de `openQuit` esperan a ese aviso (máx. 1,5 s) antes de cerrar la ventana (`closeAppWindow()`: `window.close()`, o `postMessage('close')` en la de Windows), que podría cortarlo. `S.exitAware` (el servidor manda `exitOnClose`) evita mandar el aviso a un servidor anterior, que cerraría las sesiones con cualquier `schedule`. `cgReload()` y la salida confirmada en el aviso (`openQuit`) marcan `leaving` para no avisar. No hay botón «Salir»: el aviso solo lo abre la ✕ de la ventana propia (`ventana.py` en Linux, `ventana.cs` en Windows, ver [lanzadores.md](lanzadores.md)).
- Cerrar una sola sesión desde su tarjeta (`closeSession`) usa `POST /api/shutdown {action: "now", sids: [sid]}`.

## Archivar

`POST /api/archive {sid, archived}` (solo sesiones cerradas, aunque el visor no las haya visto en esta ejecución: busca su transcript) guarda en `ARCHIVE` / `archived.json` nombre, carpeta y título; `archived` en `/api/state` alimenta `isHidden()`, que oculta las archivadas y cerradas de tarjetas y grafo. La lista está en el gestor «Sesiones» → «Archivadas». `launch(mode="resume")` desarchiva. Reabrir una cerrada es `/api/launch` con `resume`.

## Gestor «Sesiones»

- Backend: `sessions_index` (`GET /api/sessions`) lista las `INDEX_MAX` conversaciones más recientes de `projects/*/*.jsonl`, más las favoritas, las que están en carpetas y las archivadas aunque sean antiguas. Cachea la lista de ficheros unos segundos y en cada petición añade lo que cambia: abierta, alias y archivada.
- `library_action` (`POST /api/library`: `fav`, `move`, `mkdir`, `rnfolder`, `rmfolder`) guarda en `LIBRARY` / `library.json` las favoritas, las carpetas (un nivel, ids `f<hex>` creados por el servidor) y `placement` (sesión → carpeta). `library` va también en `/api/state` para la ★ de las tarjetas.
- Frontal: estado `SM`, `openSessions(view)`, `smRender`/`smMain`/`smList`; usa el modal en modo `.wide`. Sus manejadores están delegados en `#modal`, que se reescribe entero; `closeModal()` quita `.wide`.
- Arrancar o reabrir no cierra el gestor (se pueden lanzar varias seguidas): cada una se apunta en la lista `S.launches` con la carpeta, la ★, el nombre y la pestaña del grafo (`launchTab()`; al reabrir, también `sid`), y `checkLaunched` → `checkLaunch` → `applyLaunchPrefs` los aplica cuando aparece su id real (la pestaña, lo primero y al momento en local). Mientras arranca, `gtabOf` ya la cuenta en esa pestaña.
- En la lista, `SM.reopening` pinta «Reabriendo…» y `smLiveRefresh` (en cada consulta) repinta las filas cuando cambia qué sesiones están abiertas.

## Acciones del sistema (solo con acceso `local`)

- **Abrir terminal** (`POST /api/terminal {sid}`, `Store.terminal_action` → `open_terminal`): en la carpeta de la sesión (`curCwd`, o `cwd`), tomada del servidor y nunca del cliente. `/api/state` lleva `terminal` (`terminal_kind()`: `wsl`, `linux` o `null`, y `null` desde otro dispositivo), que decide si el menú ⋮ lo ofrece (`termItem`). En WSL: `wt.exe new-tab wsl.exe -d $WSL_DISTRO_NAME --cd <ruta>` (wt.exe por `PATH` o en `WindowsApps` del perfil; con «;» en la ruta, que wt.exe toma por separador, o sin wt.exe, `cmd.exe /c start wsl.exe …`) y con `cwd` en la carpeta del programa, porque un .exe no arranca en una ruta solo de Linux. En Linux: la primera terminal de escritorio que encuentra, arrancada en esa carpeta.
- **Elegir carpeta** (`GET /api/dirs?path=&hidden=1`, `list_dirs`; «Nueva sesión» → «Elegir carpeta…»): el selector lo pinta la página (`openDirPicker`: tapa el `.smform`, que se oculta sin perder lo escrito, y llama a `done(ruta|null)`; Esc lo cierra antes que el modal). El servidor solo devuelve nombres de subcarpetas (nunca ficheros), ordenados, hasta `DIRS_MAX` (`truncated` si hay más), con `branch` en las que son repo (se mira en las `GIT_MARK_MAX` primeras, `read_git_branch`), `parent` y los accesos de `dir_places()` (carpeta personal; en WSL, `/mnt/c/Users/<usuario>` con `Desktop` y las unidades `/mnt/<letra>`; la raíz). Sin `hidden`, se saltan los nombres que empiezan por `.` o `$`. Solo con acceso `local` (si no, 403); el botón sale si `S.local`.
- **Abrir enlaces** (`POST /api/open {url}`, `open_url`): solo `http(s)` (`URL_OPEN_RE`); `/api/state` lleva `local`. En WSL lo abre `wslview` o `explorer.exe <url>` (navegador predeterminado de Windows), en Linux `xdg-open`. Existe porque la ventana de Chrome/Edge `--app` usa un perfil aparte, sin las sesiones del usuario. En el frontal, un manejador de `click` en captura manda cualquier `a[href^=http]` a `/api/open` si `S.local` y no es la ventana nativa (`ventana.py` ya los abre en el navegador con `decide-policy`, y `ventana.cs` con `NavigationStarting`/`NewWindowRequested`); si falla, `window.open`.

## Datos añadidos a la sesión

- **Modelo y esfuerzo** (`s["llm"]`): de los registros `api-request` del hilo principal (`querySource == "repl_main_thread"`: `params.model` y `params.output_config.effort`, que incluye el esfuerzo «solo esta sesión»); la salida de `/model` y `/effort` («Set model to…», «Set effort level to…») lo actualiza sin esperar a la siguiente petición. `model_label` pasa `claude-opus-5-5` a «Opus 5.5».
- **Compactaciones**: el registro `system`/`compact_boundary` (con `compactMetadata.preTokens`/`postTokens`) pone el contexto al valor de después de compactar y emite el evento `compact`; si no, el contexto no bajaría hasta la siguiente respuesta.
- **Cambios sin commitear** (`s["changes"]`): el hilo `git_loop` llama a `git_changes(cwd)` cada `GIT_STATUS_EVERY` s para las carpetas de las sesiones abiertas (`git -C <cwd> --no-optional-locks -c core.fsmonitor=false status --porcelain=v1 -z -uall`: sin `index.lock` y sin ejecutar nada de la configuración del repo). Va aparte porque en `/mnt/c` tarda segundos. `scan_git` lo copia de `Store.gitchg`.
- **Lista de esos cambios** (clic en el contador de la tarjeta → `openChanges(sid)`, modal con clase `chgm`): `GET /api/changes?sid=` → `Store.changes` → `git_files(cwd)`, con la carpeta de la sesión que tiene el servidor (nunca una ruta del cliente). Hace el mismo `git status` más `git diff HEAD --numstat -z --no-ext-diff --no-textconv` (las líneas +/−; sin HEAD, sin líneas) y cuenta las líneas de los nuevos sin seguimiento si son texto y no pasan de 1 MB (`CHANGES_COUNT_MAX`); como mucho `CHANGES_MAX` ficheros (`truncated`). Las rutas de `--porcelain` van desde la raíz del repo (`rev-parse --show-toplevel`), no desde la carpeta de la sesión. Se pide al abrir el modal y con «Actualizar»: no hay sondeo.
- **PRs**: el hilo `pr_loop` llama a `gh` cada 60 s para los repos de las sesiones vivas, siempre con `cwd` en la carpeta de ClawGraph, nunca en los working trees de las sesiones.
