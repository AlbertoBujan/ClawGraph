# Vista «Equipo»

Actividad en GitHub de cada persona del equipo, sin relación con las sesiones. Backend en `server.py` (`Team`, `TEAM`) y `build_team_activity.py`; frontal en `index.html` (`TM`).

## Recogida

- `build_team_activity.py`: `collect(follows, days, log)`, que lanza `TeamError` si no puede; también se ejecuta suelto (ver `--help`).
- La hace el hilo `Team.loop`: al arrancar el servidor (`manual` empieza en `True`) solo si los datos tienen más de `TEAM_STARTUP_FRESH` (12 h), porque el servidor se apaga al cerrar la ventana y se arranca en cada apertura; luego solo al pulsar «Actualizar ahora» (`op: refresh` pone `manual` y despierta el hilo). Sin actualización periódica, a propósito: la recogida gasta el límite de la API de GitHub.
- Tarda 1–3 min (8 personas, 28 repos). Personas y ramas de repos van en paralelo (`WORKERS`); la búsqueda de commits, de una en una (`SEARCH_LOCK`) y solo de la ventana de 14 días: es la que dispara el límite secundario de GitHub, y cada vez son 65 s de espera. No la amplíes a más días: con 90 tardaba 8–12 min.
- Además de los repos configurados, revisa rama a rama los descubiertos (PRs de cada persona en los últimos `DISCOVER_DAYS` = 90 días, o commits en la rama principal en la ventana). `contributionsCollection` no sirve para descubrirlos: no da los repos de organizaciones que ocultan esas contribuciones.
- Las búsquedas van a todo GitHub (lo que vea el `gh` del usuario).
- Resultado en `~/.cache/clawgraph/equipo.json` (escritura atómica), que `reload_data` relee si cambia; `equipo.lock` (`flock`) impide que dos instancias consulten a la vez.

## Configuración y API

- `GET /api/team`, `POST /api/team` con `op` `add`/`remove`/`addrepo`/`rmrepo`/`refresh`/`seen`/`unseen`.
- Equipo y repos en `~/.config/clawgraph/equipo.json` (si no existe, `DEFAULT_FOLLOWS`, vacío: lienzo en blanco; sin personas no se consulta GitHub, ni al arrancar ni con `refresh`).
- Los repos son siempre `dueño/nombre` (`REPO_RE`; en los datos, `nameWithOwner`/`full_name`); `repo_action` acepta `dueño/nombre` o URL y al añadir comprueba con `gh api repos/<dueño>/<nombre>` que existe.
- Alertas vistas: `Team.seen` (id → ms) en `~/.config/clawgraph/alertas-vistas.json` (`SEEN_ID_RE`, como mucho `SEEN_MAX` y `SEEN_DAYS`); el id lo forma el frontal (`login|tipo:…`, con lo que define la situación: fecha, nivel, PRs) para que una situación nueva vuelva a salir.
- `/api/state` solo lleva `team` (estado: `ver` = mtime de los datos, `running`, `progress`, `error`).
- Al probar con otro `XDG_CONFIG_HOME`: `gh` busca ahí su sesión, así que pasa `GH_CONFIG_DIR=~/.config/gh`.

## Frontal

- `TM`, `renderTeam`, `loadTeam`; sin tarjetas de sesiones: `setView` pone `.app.nocards`, que quita su fila de la rejilla.
- Pide `/api/team` cuando cambia `S.team.ver` y solo repinta si cambia su clave (`TM.key`); el estado de la actualización va aparte (`#tStatus`), para no borrar lo que se escribe en «Añadir».
- «Ahora» es el momento de los datos (`snapshot.date` + `time`), no el reloj; días laborables con `workdays()` (L–V desde la fecha hasta hoy).
- Las semanas (`tWeeks`, `TM.page` por persona) se recalculan en el navegador con `tStreams`, que debe agrupar igual que `build_streams` del script: si cambias uno, cambia el otro.
- Las alertas (`teamAlerts`: `[nivel, html, fecha, qué fecha, persona, id]`) se filtran con `TM.seen`; `teamBadge()` pinta el contador de la pestaña, y por eso `poll` carga `/api/team` aunque no estés en la vista.
- Enlaces solo a `https://github.com/` (`ghUrl`) y avatares solo de `avatars.githubusercontent.com`.
