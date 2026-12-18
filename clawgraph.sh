#!/usr/bin/env bash
# ClawGraph para Linux (Ubuntu): arranca el visor en segundo plano y abre el navegador.
# Equivalente a ClawGraph.cmd / start.ps1 de Windows.
#
#   ./clawgraph.sh                   arranca si hace falta y abre ClawGraph en su propia ventana
#                                      (ventana.py con GTK + WebKit; si no hay, Chrome/Chromium/Edge/Brave
#                                      en modo app; si tampoco, en una pestaña)
#   ./clawgraph.sh --chrome          la ventana con Chrome (modo app) aunque haya WebKit
#   ./clawgraph.sh --pestana         abre http://localhost:8765 en una pestaña del navegador
#   ./clawgraph.sh --remoto          además deja entrar al móvil u otros equipos con una clave
#                                      (muestra la dirección y un código QR para escanearla)
#   ./clawgraph.sh --nueva-clave     cambia la clave del modo remoto: los dispositivos ya autorizados pierden el acceso
#   ./clawgraph.sh --stop            para el visor
#   ./clawgraph.sh --status          dice si está en marcha (y en qué modo)
#   ./clawgraph.sh --crear-acceso    icono en el menú de aplicaciones y en el escritorio,
#                                      el comando `cgclaude` en ~/.local/bin y el arranque
#                                      automático del visor al iniciar sesión
#   ./clawgraph.sh --sin-autoarranque  quita el arranque automático al iniciar sesión
#   ./clawgraph.sh --port 9000 --no-browser
#
# Si no tiene permiso de ejecución: bash clawgraph.sh
set -u

DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
PORT=8765
ACTION=start
BROWSER=1
APP=1
NATIVE=1
REMOTE=0
NEWKEY=0

while [ $# -gt 0 ]; do
  case "$1" in
    --port|-p)       PORT="${2:-}"; shift ;;
    --port=*)        PORT="${1#*=}" ;;
    --stop)          ACTION=stop ;;
    --status)        ACTION=status ;;
    --crear-acceso)  ACTION=acceso ;;
    --no-browser)    BROWSER=0 ;;
    --remoto)        REMOTE=1 ;;
    --nueva-clave)   REMOTE=1; NEWKEY=1 ;;
    --sin-autoarranque) ACTION=noauto ;;
    --pestana|--pestaña) APP=0 ;;
    --chrome)        NATIVE=0 ;;
    -h|--help)       sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Opción desconocida: $1 (usa --help)" >&2; exit 2 ;;
  esac
  shift
done
case "$PORT" in ''|*[!0-9]*) echo "Puerto no válido: $PORT" >&2; exit 2 ;; esac

URL="http://localhost:$PORT/"
LOG="/tmp/clawgraph-$PORT.log"
# misma ruta que usa server.py por defecto
KEYFILE="${XDG_CONFIG_HOME:-$HOME/.config}/clawgraph/remote-key"
# arranque automático al iniciar sesión (estándar XDG: GNOME, KDE, XFCE…)
AUTOSTART="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/clawgraph.desktop"
ICON="$DIR/iconos/clawgraph.png"
# perfil propio del navegador para la ventana de ClawGraph: así es un proceso aparte, con su icono en el
# dock (StartupWMClass=ClawGraph) y sin mezclarse con tus pestañas
APP_PROFILE="${XDG_CONFIG_HOME:-$HOME/.config}/clawgraph/ventana"

# Colores solo si hay terminal
if [ -t 1 ]; then R=$'\e[31m'; G=$'\e[32m'; Y=$'\e[33m'; O=$'\e[38;5;179m'; B=$'\e[1m'; N=$'\e[0m'; else R= G= Y= O= B= N=; fi
step() { echo "  ${2:-}$1${N}"; }
# Sin terminal (lanzado desde el escritorio) los errores también salen como notificación
fail() {
  step "$1" "$R"
  [ -t 1 ] || { command -v notify-send >/dev/null && notify-send -i dialog-error "ClawGraph" "$1"; }
  exit 1
}

# Estado del visor, consultado a 127.0.0.1 con Python (curl no viene instalado por defecto en Ubuntu).
# Escribe "remote" o "local" y devuelve 0 si está en marcha; devuelve 1 si no responde.
viewer_mode() {
  python3 - "$PORT" <<'PY' 2>/dev/null
import json, sys, urllib.request
# sin proxy: con http_proxy en el entorno (redes de empresa), urllib mandaría al proxy hasta la petición a 127.0.0.1
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
d = json.load(op.open(f"http://127.0.0.1:{sys.argv[1]}/api/state?since=999999999", timeout=5))
print("remote" if d.get("remote") else "local")
PY
}
test_viewer() { viewer_mode >/dev/null; }

stop_viewer() {
  pkill -f "server.py --port $PORT" 2>/dev/null
  for _ in $(seq 10); do sleep 0.3; test_viewer || return 0; done
  return 1
}

start_viewer() {
  command -v python3 >/dev/null || fail "Falta python3: sudo apt install python3"
  # el puerto ya está cogido pero no contesta como el visor: si es un ClawGraph colgado (o de una versión anterior)
  # se para; si es otro programa, se dice cuál en vez de fallar con «Address already in use» en el log
  if ! python3 -c 'import socket,sys; s=socket.socket(); s.bind(("127.0.0.1", int(sys.argv[1])))' "$PORT" 2>/dev/null; then
    if pgrep -f "server.py --port $PORT" >/dev/null; then
      step "Había un ClawGraph en el puerto $PORT que no contesta: lo reinicio." "$Y"
      pkill -f "server.py --port $PORT"; sleep 1
    else
      local who; who="$(ss -ltnpH "sport = :$PORT" 2>/dev/null | grep -o 'users:(("[^"]*' | head -n1 | cut -d'"' -f2)"
      fail "El puerto $PORT lo está usando otro programa${who:+ ($who)}. Ciérralo o arranca con: clawgraph --port 8766"
    fi
  fi
  command -v tmux   >/dev/null || step "Aviso: falta tmux (sudo apt install tmux). Sin él no podrás escribir a las sesiones ni arrancarlas." "$Y"
  command -v gh     >/dev/null || step "Aviso: falta gh (GitHub CLI). La pestaña PRs no funcionará." "$Y"
  # claude se busca con una shell de login interactiva, igual que al arrancar sesiones desde el visor
  bash -lic 'command -v claude' >/dev/null 2>&1 || step "Aviso: no encuentro 'claude'. No podrás arrancar sesiones desde el visor." "$Y"

  local extra=()
  [ "$REMOTE" = 1 ] && extra=(--remote)
  step "Arrancando el servidor${extra:+ en modo remoto}…"
  # setsid + nohup: sigue vivo aunque cierres la terminal; la salida va al log
  ( cd "$DIR" && setsid nohup python3 server.py --port "$PORT" --log "$LOG" "${extra[@]}" >/dev/null 2>&1 & )
  local ok=0
  for _ in $(seq 40); do sleep 0.5; if test_viewer; then ok=1; break; fi; done
  if [ "$ok" != 1 ]; then
    step "El servidor no responde. Últimas líneas del log ($LOG):" "$R"
    tail -n 20 "$LOG" 2>/dev/null
    fail "El servidor no ha arrancado (mira $LOG)."
  fi
  step "En marcha en $URL  (log: $LOG)" "$G"
}

# Direcciones para entrar desde otro dispositivo, con la clave, y un QR de la primera
show_remote() {
  local key ip kind first="" lines=""
  key="$(tr -d '[:space:]' < "$KEYFILE" 2>/dev/null)"
  [ -n "$key" ] || { step "No encuentro la clave en $KEYFILE." "$R"; return; }
  for ip in $(hostname -I 2>/dev/null); do
    case "$ip" in
      *:*) continue ;;                                         # IPv6: el servidor escucha solo en IPv4
      192.168.*|10.*) kind="red local" ;;
      100.6[4-9].*|100.[7-9][0-9].*|100.1[01][0-9].*|100.12[0-7].*) kind="Tailscale" ;;
      172.1[6-9].*|172.2[0-9].*|172.3[01].*) kind="red local o Docker" ;;
      *) kind="otra red" ;;
    esac
    lines+="    http://$ip:$PORT/?k=$key   ($kind)"$'\n'
    [ -z "$first" ] && [ "$kind" = "red local" ] && first="http://$ip:$PORT/?k=$key"
  done
  [ -n "$lines" ] || { step "No he podido averiguar la IP de este PC (hostname -I)." "$Y"; return; }
  [ -n "$first" ] || first="$(printf '%s' "$lines" | head -n1 | awk '{print $1}')"
  echo
  step "${B}Para entrar desde el móvil${N} (misma Wi-Fi), abre en su navegador:"
  printf '%s' "$lines"
  if command -v qrencode >/dev/null; then
    echo; step "o escanea este código:"
    qrencode -t ANSIUTF8 -m 2 "$first"
  else
    step "(con «sudo apt install qrencode» te muestro además un código QR para escanearla)"
  fi
  echo
  step "La clave queda guardada en el navegador del móvil; luego basta con http://<ip>:$PORT/"
  step "Quien tenga esta dirección controla tus sesiones de Claude: no la compartas." "$Y"
  step "Para quitar el acceso a todos los dispositivos: ./clawgraph.sh --nueva-clave"
  step "Si el móvil no conecta, puede ser el cortafuegos: sudo ufw allow $PORT/tcp"
}

# Navegador basado en Chromium para el modo app (--app abre la página en una ventana sin pestañas ni barra)
app_browser() {
  local b
  for b in google-chrome google-chrome-stable chromium chromium-browser microsoft-edge microsoft-edge-stable brave-browser brave; do
    command -v "$b" >/dev/null && { echo "$b"; return 0; }
  done
  return 1
}

# Identificador con el que el dock reconoce la ventana (StartupWMClass del lanzador). En Wayland Chrome
# ignora --class y usa «<navegador>-<host>__-<perfil>»; en X11 lo pone como nombre de instancia, así que
# vale para los dos. El perfil es «Default» porque la ventana tiene su propia carpeta de perfil.
# ¿Hay GTK 3 + WebKit2GTK 4.1 para Python? (Ubuntu los trae: python3-gi, gir1.2-webkit2-4.1)
has_native() {
  python3 -c 'import gi; gi.require_version("Gtk", "3.0"); gi.require_version("WebKit2", "4.1"); from gi.repository import WebKit2' >/dev/null 2>&1
}

app_wmclass() {
  local b pre
  # la ventana propia se identifica así (APP_ID de ventana.py)
  [ "$NATIVE" = 1 ] && has_native && { echo clawgraph.Visor; return; }
  b="$(app_browser)" || { echo ClawGraph; return; }
  case "$b" in
    google-chrome*) pre=chrome ;;
    chromium*) pre=chromium ;;
    microsoft-edge*) pre=msedge ;;
    brave*) pre=brave ;;
  esac
  echo "$pre-localhost__-Default"
}

open_browser() {
  [ "$BROWSER" = 1 ] || return 0
  local b prof="$APP_PROFILE" first=()
  # ventana propia: a diferencia de Chrome, puede interceptar la ✕ y mostrar el aviso de «Salir» con las sesiones
  if [ "$APP" = 1 ] && [ "$NATIVE" = 1 ] && has_native; then
    ( cd "$DIR" && setsid python3 ventana.py "$URL" </dev/null >>"$LOG" 2>&1 & )
    step "Abierto en su propia ventana."
    return 0
  fi
  if [ "$APP" = 1 ] && b="$(app_browser)"; then
    # el Chromium de snap no puede escribir en las carpetas ocultas de tu home: su perfil va en ~/snap
    case "$b" in chromium*) [ -x /snap/bin/chromium ] && prof="$HOME/snap/chromium/common/clawgraph-ventana" ;; esac
    [ -d "$prof" ] || first=(--window-size=1500,950)   # la primera vez; luego recuerda su tamaño
    mkdir -p "$prof"
    # #app: así la página sabe que es la ventana de la app (al cerrarla, ofrece cerrar las sesiones)
    # --no-proxy-server: con detección automática de proxy, Chrome recién arrancado no hace ninguna petición (ni a
    # localhost) hasta terminarla; esta ventana solo habla con localhost
    ( setsid "$b" --app="${URL}#app" --class=ClawGraph --user-data-dir="$prof" --no-proxy-server \
        --no-first-run --no-default-browser-check "${first[@]}" </dev/null >/dev/null 2>&1 & )
    step "Abierto en su propia ventana ($b)."
    return 0
  fi
  [ "$APP" = 1 ] && step "No encuentro Chrome, Chromium, Edge ni Brave: lo abro en una pestaña de tu navegador." "$Y"
  if command -v xdg-open >/dev/null; then
    xdg-open "$URL" >/dev/null 2>&1 &
  else
    step "Abre $URL en el navegador." "$Y"
  fi
}

echo "${O}ClawGraph${N}"

# Los ficheros copiados desde Windows pueden llegar sin permiso de ejecución
chmod +x "$DIR/cgclaude.sh" "$DIR/clawgraph.sh" 2>/dev/null

case "$ACTION" in
  acceso)
    apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
    mkdir -p "$apps"
    desktop_file="$apps/clawgraph.desktop"
    cat > "$desktop_file" <<EOF
[Desktop Entry]
Type=Application
Name=ClawGraph
Comment=Visor de sesiones de Claude Code
Exec=bash "$DIR/clawgraph.sh"
Path=$DIR
Icon=$ICON
Terminal=false
Categories=Development;
StartupWMClass=$(app_wmclass)
StartupNotify=true
EOF
    chmod +x "$desktop_file"
    step "Lanzador en el menú de aplicaciones: $desktop_file" "$G"

    desk="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
    if [ -d "$desk" ] && [ "$desk" != "$HOME" ]; then
      cp "$desktop_file" "$desk/ClawGraph.desktop"
      chmod +x "$desk/ClawGraph.desktop"
      # GNOME exige marcarlo como de confianza para poder lanzarlo con doble clic
      gio set "$desk/ClawGraph.desktop" metadata::trusted true 2>/dev/null
      step "Acceso directo en el escritorio: $desk/ClawGraph.desktop" "$G"
      step "(si GNOME lo muestra sin icono: clic derecho → «Permitir lanzar»)"
    fi

    # Al iniciar sesión arranca el visor sin abrir el navegador: al abrirlo ya está en marcha.
    mkdir -p "$(dirname "$AUTOSTART")"
    cat > "$AUTOSTART" <<EOF
[Desktop Entry]
Type=Application
Name=ClawGraph
Comment=Arranca el visor de sesiones de Claude Code al iniciar sesión
Exec=bash "$DIR/clawgraph.sh" --no-browser
Path=$DIR
Icon=$ICON
Terminal=false
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=5
EOF
    step "Arranque automático al iniciar sesión: $AUTOSTART" "$G"
    step "(para quitarlo: ./clawgraph.sh --sin-autoarranque)"

    mkdir -p "$HOME/.local/bin"
    ln -sf "$DIR/cgclaude.sh" "$HOME/.local/bin/cgclaude"
    step "Comando cgclaude: ~/.local/bin/cgclaude → $DIR/cgclaude.sh" "$G"
    case ":$PATH:" in
      *":$HOME/.local/bin:"*) ;;
      *) step "~/.local/bin aún no está en tu PATH: abre una terminal nueva o cierra sesión y vuelve a entrar." "$Y" ;;
    esac
    exit 0
    ;;

  noauto)
    if [ -f "$AUTOSTART" ]; then rm -f "$AUTOSTART"; step "Arranque automático quitado." "$G"
    else step "No estaba activado el arranque automático."; fi
    exit 0
    ;;

  stop)
    stop_viewer || fail "No se ha podido parar el visor del puerto $PORT."
    step "Visor parado." "$G"
    exit 0
    ;;

  status)
    if mode="$(viewer_mode)"; then
      if [ "$mode" = remote ]; then step "En marcha en $URL, en modo remoto (acepta otros dispositivos con clave)." "$G"
      else step "En marcha en $URL, solo para este PC." "$G"; fi
    else
      step "Parado." "$Y"
    fi
    exit 0
    ;;
esac

# --- arrancar ---
if [ "$NEWKEY" = 1 ]; then
  rm -f "$KEYFILE"
  step "Clave anterior borrada: los dispositivos que ya tenían acceso tendrán que volver a escanear el código."
fi

if mode="$(viewer_mode)"; then
  if [ "$REMOTE" = 1 ] && { [ "$mode" != remote ] || [ "$NEWKEY" = 1 ]; }; then
    if [ "$NEWKEY" = 1 ]; then step "Reiniciando el visor para aplicar la clave nueva…"
    else step "Reiniciando el visor: estaba solo para este PC y pasa a modo remoto…"; fi
    stop_viewer || fail "No se ha podido parar el visor del puerto $PORT."
    start_viewer
  elif [ "$mode" = remote ]; then
    step "Ya estaba en marcha en $URL (modo remoto)"
    REMOTE=1
  else
    step "Ya estaba en marcha en $URL"
  fi
else
  start_viewer
fi

[ "$REMOTE" = 1 ] && show_remote
open_browser
