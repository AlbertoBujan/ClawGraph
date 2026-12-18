#!/usr/bin/env bash
# Construye los paquetes de una versión de ClawGraph en dist/:
#
#   dist/clawgraph_<versión>_all.deb           Ubuntu/Debian (doble clic o: sudo apt install ./clawgraph_…deb)
#   dist/ClawGraph-<versión>-windows.zip       Windows (el servidor corre dentro de WSL)
#   dist/ClawGraph-<versión>-linux.tar.gz      otras distribuciones Linux
#   dist/NOTAS.md                                texto de la release (cómo instalar)
#
#   ./empaquetar.sh 1.2.0
#
# Lo usa el workflow .github/workflows/release.yml al subir una etiqueta v1.2.0; también se puede lanzar a mano.
# Solo necesita dpkg-deb, zip y tar (en Ubuntu vienen o: sudo apt install zip).
set -euo pipefail

VERSION="${1:-}"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+([.~+-][0-9A-Za-z.]+)?$ ]] || { echo "Uso: $0 <versión>   (p. ej. 1.2.0)" >&2; exit 2; }
DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
OUT="$DIR/dist"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
rm -rf "$OUT"; mkdir -p "$OUT"

# lo que forma el programa (lo demás del repo es documentación interna o de desarrollo)
APP_FILES=(server.py build_team_activity.py index.html clawd.json clawd-carga.jsonl idiomas.json clawgraph.sh cgclaude.sh ventana.py tmux.conf README.md README.es.md LICENSE)
WIN_FILES=(ClawGraph.cmd start.ps1 cargando.html ventana.cs)

copy_app() {  # copy_app <destino>
  mkdir -p "$1/iconos"
  for f in "${APP_FILES[@]}"; do cp "$DIR/$f" "$1/"; done
  cp "$DIR"/iconos/clawgraph.{svg,png,ico} "$1/iconos/"
  mkdir -p "$1/fuentes"  # tema «Retro»: las fuentes y sus licencias (OFL)
  cp "$DIR"/fuentes/*.ttf "$DIR"/fuentes/OFL-*.txt "$1/fuentes/"
  echo "$VERSION" > "$1/VERSION"
  # permisos estándar, no los de la copia local (puede tener ficheros 0600 que, instalados, nadie más podría leer)
  find "$1" -type d -exec chmod 0755 {} +
  find "$1" -type f -exec chmod 0644 {} +
  chmod 0755 "$1/clawgraph.sh" "$1/cgclaude.sh" "$1/ventana.py"
}

# ---------- .deb ----------
PKG="$WORK/deb"
copy_app "$PKG/opt/clawgraph"
mkdir -p "$PKG/usr/bin" "$PKG/usr/share/applications" "$PKG/usr/share/icons/hicolor/256x256/apps" \
         "$PKG/usr/share/icons/hicolor/scalable/apps" "$PKG/usr/share/metainfo" "$PKG/DEBIAN"
# ficha del Centro de aplicaciones (AppStream): nombre, editor, licencia, icono, capturas, fecha de la versión
sed "s/@VERSION@/$VERSION/g; s/@DATE@/$(date -u +%F)/g" "$DIR/clawgraph.metainfo.xml" \
  > "$PKG/usr/share/metainfo/io.github.albertobujan.clawgraph.metainfo.xml"
ln -s ../../opt/clawgraph/clawgraph.sh "$PKG/usr/bin/clawgraph"
ln -s ../../opt/clawgraph/cgclaude.sh "$PKG/usr/bin/cgclaude"
cp "$DIR/iconos/clawgraph.png" "$PKG/usr/share/icons/hicolor/256x256/apps/clawgraph.png"
cp "$DIR/iconos/clawgraph.svg" "$PKG/usr/share/icons/hicolor/scalable/apps/clawgraph.svg"
# StartupWMClass: el app_id de la ventana propia (ventana.py), para que el dock la agrupe bajo este icono
cat > "$PKG/usr/share/applications/clawgraph.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=ClawGraph
Comment=Visor de sesiones de Claude Code
Comment[en]=Claude Code session viewer
Keywords=Claude;IA;AI;sesiones;sessions;agentes;agents;
Exec=clawgraph
Icon=clawgraph
Terminal=false
Categories=Development;
StartupWMClass=clawgraph.Visor
StartupNotify=true
EOF
SIZE="$(du -sk "$PKG" | cut -f1)"
cat > "$PKG/DEBIAN/control" <<EOF
Package: clawgraph
Version: $VERSION
Architecture: all
Maintainer: AlbertoBujan <71450050+AlbertoBujan@users.noreply.github.com>
Installed-Size: $SIZE
Depends: python3 (>= 3.8)
Recommends: tmux, python3-gi, gir1.2-webkit2-4.1
Suggests: gh
Section: devel
Priority: optional
Homepage: https://github.com/AlbertoBujan/ClawGraph
Description: Visor local, en vivo, de las sesiones de Claude Code
 Muestra las sesiones de Claude Code de este equipo (mensajes entre sesiones,
 prompts, subagentes, contexto, rama git y PRs) y deja escribirles, contestar
 sus menús, arrancarlas, organizarlas y mergear PRs desde una ventana propia.
 Necesita Claude Code instalado; tmux para escribir a las sesiones.
EOF
cat > "$PKG/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null && update-desktop-database -q /usr/share/applications || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t /usr/share/icons/hicolor || true
exit 0
EOF
cp "$PKG/DEBIAN/postinst" "$PKG/DEBIAN/postrm"
chmod 0755 "$PKG/DEBIAN/postinst" "$PKG/DEBIAN/postrm"
find "$PKG/usr/share" -type f -exec chmod 0644 {} +
find "$PKG" -type d -exec chmod 0755 {} +
dpkg-deb --root-owner-group --build "$PKG" "$OUT/clawgraph_${VERSION}_all.deb" >/dev/null

# ---------- Windows (.zip) ----------
W="$WORK/ClawGraph"
copy_app "$W"
for f in "${WIN_FILES[@]}"; do cp "$DIR/$f" "$W/"; done
# ClawGraph.cmd tiene que llevar CRLF aunque el repo se haya clonado en Linux
sed -i 's/\r$//; s/$/\r/' "$W/ClawGraph.cmd"
cat > "$W/LEEME.txt" <<'EOF'
ClawGraph para Windows
========================

1. Descomprime esta carpeta en un sitio fijo, por ejemplo Documentos\ClawGraph.
2. Necesitas WSL con Ubuntu y, dentro de Ubuntu: python3, tmux y Claude Code
   (sudo apt install python3 tmux; Claude Code se instala como en Linux).
3. Doble clic en ClawGraph.cmd: arranca el visor dentro de WSL y lo abre en su propia ventana.
4. Para tener el icono en el escritorio y que arranque solo al iniciar sesión:
   abre una terminal en esta carpeta y ejecuta:  .\ClawGraph.cmd -CrearAcceso

Más detalles en README.es.md (en inglés, README.md).
EOF
sed -i 's/\r$//; s/$/\r/' "$W/LEEME.txt"
(cd "$WORK" && zip -qr -X "$OUT/ClawGraph-${VERSION}-windows.zip" ClawGraph)

# ---------- Linux genérico (.tar.gz) ----------
L="$WORK/linux/clawgraph-$VERSION"
copy_app "$L"
tar -C "$WORK/linux" --owner=0 --group=0 -czf "$OUT/ClawGraph-${VERSION}-linux.tar.gz" "clawgraph-$VERSION"

# ---------- notas de la release ----------
cat > "$OUT/NOTAS.md" <<EOF
## Instalar

**Ubuntu / Debian** — descarga \`clawgraph_${VERSION}_all.deb\` y ábrelo con doble clic (Centro de aplicaciones), o:
\`\`\`bash
sudo apt install ./clawgraph_${VERSION}_all.deb
\`\`\`
Aparece «ClawGraph» en el menú de aplicaciones. Para tener además el icono en el escritorio y que el visor arranque solo al iniciar sesión: \`clawgraph --crear-acceso\`. Necesitas Claude Code instalado; el paquete instala también tmux y WebKit para la ventana propia.

**Windows** — descarga \`ClawGraph-${VERSION}-windows.zip\`, descomprímelo en un sitio fijo (p. ej. Documentos\\ClawGraph) y haz doble clic en \`ClawGraph.cmd\`. Necesita WSL con Ubuntu y, dentro, python3, tmux y Claude Code (instrucciones en \`LEEME.txt\`).

**Otras distribuciones Linux** — descomprime \`ClawGraph-${VERSION}-linux.tar.gz\` y ejecuta \`./clawgraph.sh\` (necesita python3; recomendados tmux y python3-gi con WebKit2GTK 4.1).
EOF

ls -la "$OUT"
