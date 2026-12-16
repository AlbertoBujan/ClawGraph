#!/usr/bin/env bash
# Lanza `claude` dentro de tmux (servidor propio "clawgraph") para que ClawGraph
# pueda mostrar su pantalla y enviarle mensajes y teclas desde el navegador.
# En tu terminal se ve y se usa igual que siempre.
#
#   cgclaude                 # nueva sesión en el directorio actual
#   cgclaude -r              # elegir una sesión para retomar
#   cgclaude --resume <id>   # retomar una sesión concreta
#
# Sal con /exit como siempre. Para soltar tmux sin cerrar Claude: Ctrl+b, luego d
# (vuelves con: tmux -L clawgraph attach).
DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
if [ -n "$TMUX" ]; then exec claude "$@"; fi
if ! command -v tmux >/dev/null 2>&1; then
  echo "cgclaude: falta tmux (sudo apt install tmux). Abro claude sin tmux: ClawGraph la verá, pero no podrá escribirle." >&2
  exec claude "$@"
fi
name="$(basename "$PWD" | tr -c 'A-Za-z0-9_-' '_' | cut -c1-30)-$$"
exec tmux -L clawgraph -f "$DIR/tmux.conf" new-session -s "$name" -c "$PWD" claude "$@"
