# Pantalla de la terminal: tmux, menús, diálogos y envío

Cómo lee y maneja ClawGraph la pantalla de Claude Code dentro de tmux. Si una versión nueva de Claude Code cambia sus menús o pies, captura la pantalla con `tmux capture-pane -p` (con `-e` si importan los colores) y ajusta el analizador que corresponda.

**Cuidado al probar**: Enter o «s» en `/effort` y `/model` guardan en `~/.claude/settings.json` del usuario. Haz copia antes, cancela siempre con Esc y no dejes un selector abierto entre pruebas.

## tmux

- Servidor propio `tmux -L clawgraph` (con `tmux.conf`) y también el tmux por defecto del usuario (`TMUX_SOCKETS`). `scan_tmux` (cada 3 s) asocia paneles a sesiones por ascendencia de PIDs.
- El texto se envía como bracketed paste + Enter; las teclas sueltas solo pueden ser las de `ALLOWED_KEYS`.
- Las sesiones nuevas se lanzan con `bash -lic 'exec claude …'` y figuran como `tmux:<nombre>` hasta que aparecen en el registro (Claude no se registra hasta pasar la pregunta de confianza de la carpeta). `scan_tmux` las saca de `self.launched` y, además, añade ahí (`found`, sin caducidad) cualquier `claude` del tmux propio que no esté registrado (`is_claude_proc`): las abiertas con `cgclaude` en una carpeta nueva o las que esperaban cuando se reinició el visor.
- `ANSI_RE` quita también los OSC que acaban en `ESC \` (los enlaces OSC 8 de la pantalla, p. ej. «Security guide»).

## Línea de estado

`scan_spinners` (cada `tick`) lee con `capture-pane` la pantalla de las sesiones ocupadas y extrae `SPINNER_RE` («✻ Verbo… (5m 9s · ↓ 29.6k tokens)») a `s["spinner"]`; sin tmux, el frontal usa `times.turnSince` y `turnTokens` (output_tokens por id de mensaje desde el último prompt).

## Captura con colores

`parse_settings` necesita la pantalla **con colores** (`capture-pane -e`). Por eso `scan_spinners`, `screen_now` y `send` capturan con `-e` y quitan los códigos (`strip_ansi`) para el resto de analizadores. `parse_special` agrupa las pantallas inconfundibles (effort, model, settings) y va antes que `parse_menu` en `parse_screen`.

## Menús

Con la sesión en `waiting` (o arrancando), `scan_spinners` pasa su pantalla por `parse_menu` → `s["menu"]` (`options` con `label`/`desc`/`checked`, `cursor`, `title`, `context`, `multi`, `sig`).

- El menú es el último bloque: la línea que empieza por «❯» y sus hermanas en la misma columna (las descripciones van más sangradas). El botón final de las de casillas, «Submit» o «Next» en los formularios de varias preguntas con pestañas, es la excepción: `MENU_ACTION_RE`, y en el frontal `MACT_RE`, que lo pinta como botón.
- El pie se reconoce sin distinguir mayúsculas (`MENU_FOOT_RE`, `DIALOG_FOOT_RE`): Claude Code 2.1.348 lo escribe en minúsculas («enter to confirm · esc to cancel»), y con el pie sin reconocer no se ve ningún menú.
- Hay menús sin números (confianza en la carpeta), así que `POST /api/menu` no manda dígitos: comprueba `sig`, mueve con ↑/↓, vuelve a leer la pantalla hasta ver el cursor en la opción pedida y solo entonces pulsa Enter (o Esc con `cancel`).
- «Type something» (`MENU_FREE_RE`; en Claude Code reciente, «Type something else», y en el frontal `FREE_RE`: si cambia el texto, actualiza los dos) es distinta: con el cursor encima se escribe (pegado) y se comprueba que el texto aparece; Enter solo en las de una respuesta (en las de casillas escribir ya marca y Enter desmarcaría). Nunca Enter con ella vacía: rechaza la pregunta entera.

## Diálogos

Los que no son lista con «❯» (el deslizador de `/effort`) los detecta `parse_dialog` cuando la sesión espera y no hay menú → `s["dialog"]` (`title`, `lines`, `foot`, `keys`, `letters`): el último bloque de pantalla entre una raya horizontal y su pie («… Esc to cancel»). El frontal (`renderDialog`) manda las teclas con `/api/send {key}`; por eso `ALLOWED_KEYS` incluye las letras sueltas.

`/effort` y `/model` tienen interfaz propia: `parse_effort` / `parse_model` y `POST /api/dialog` (`op`: `key`, `effort` con `level`, `model` con `index`/`expand`).

### `/usage` (panel «Settings»: Status · Config · Usage · Stats)

La pestaña activa solo se distingue por el fondo (`SGR_BG_RE`) y el periodo de Stats por la negrita (`SGR_BOLD_RE`). Acciones en `/api/dialog`: `tab` (←/→ en círculo; antes ↑ si el foco está en las subpestañas de Stats), `subtab` (↓ y ←/→) y `range` («r», solo con el foco abajo). La pestaña Config se muestra en solo lectura, y la tecla «f» («fix») no se ofrece porque cambia ajustes.

## Latencia

Toda acción sobre menús y diálogos (y enviar un comando que abre un selector) relee la pantalla al momento con `screen_now` y la devuelve; el frontal la aplica (`applyScreen`) y adelanta la consulta (`pollSoon`). `screen_at` evita que una lectura periódica más vieja pise la nueva y que se borre el diálogo mientras el registro tarda en marcar «en espera». Al invalidar la tarjeta usa `menuKey = null`, no `''` (es la clave de «nada que mostrar»).

## Enviar y detener

- `send()` rechaza texto si hay un selector o menú abierto en pantalla: el texto caería dentro y su Enter guardaría la opción marcada.
- **Detener** (`#stopBtn` en la caja de envío, visible si `isWorking`): `/api/send {interrupt: true}` manda Esc solo si la sesión está `busy`/`shell` (con ella libre, Esc dos veces abre el menú de volver atrás). Comprobado en Claude Code 2.1: Esc corta el turno y lo que estaba en cola se envía a continuación, no vuelve a la caja de la terminal.

## Comandos «/»

`Store.commands` → `probe_commands` (`GET /api/commands?sid=`): arranca `claude -p --input-format stream-json --output-format stream-json` en la carpeta de la sesión (tomada del servidor), con `--no-session-persistence`, sin MCP (`--strict-mcp-config`) y sin hooks (`--settings {"disableAllHooks":true}`), le manda solo el `control_request` `initialize` del protocolo del SDK y lo mata en cuanto llega el `control_response` (con `commands`: nombre, descripción, `argumentHint`, alias); no llama al modelo y tarda menos de 1 s. Caché por carpeta (`COMMANDS_TTL`), consulta en un hilo y una a la vez por carpeta (`loading` mientras tanto). Los comandos que solo existen en la terminal interactiva (`/resume`, `/exit`, `/help`…) no salen ahí: van en `TERMINAL_COMMANDS`. En el frontal: `slashUpdate`/`slashKey`/`slashComplete` (estado `SL`, caché `CMDS`), desplegable `#slashPop` en la caja de envío.

## Comandos en el transcript

Los comandos (`/effort`, `/context`…) se guardan como `system`/`local_command` o como `user` con `<command-name>` (según la versión de Claude Code; las skills y comandos de plugins en 2.1 empiezan por `<command-message>` y llevan `<command-name>` después, así que se busca la etiqueta, no el prefijo); `Transcript.local_command` emite `command` y su salida `cmdout` (`<local-command-stdout|stderr>`, sin códigos ANSI).

El modo bash («!comando») se guarda como dos registros `user` sin `origin`, `<bash-input>` y `<bash-stdout>…<bash-stderr>` (con `&gt;` y demás escapados): también van por `local_command`, como el comando `!` con la orden en `args` y su `cmdout`; `settlePending` compara sin el espacio tras «!».
