#!/usr/bin/env python3
"""Ventana propia de ClawGraph para Linux (GTK 3 + WebKit2GTK 4.1, que Ubuntu ya trae con python3-gi).

A diferencia de una ventana de Chrome (--app), aquí se puede interceptar el cierre (la ✕): en vez de cerrar,
se le pregunta a la página (window.cgQuitRequest) y es ella la que muestra el aviso de salida, con
las sesiones abiertas. La ventana solo se cierra cuando la página llama a window.close() (tras confirmar) o
si no hay sesiones abiertas.

    python3 ventana.py http://localhost:8765/

Una segunda ejecución no abre otra ventana: trae al frente la que ya hay (Gtk.Application única).
"""
import base64
import os
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")   # si no, Gdk cargaría la versión 4 y Gtk 3 ya no podría cargarse
gi.require_version("WebKit2", "4.1")
from gi.repository import GLib  # noqa: E402

APP_ID = "clawgraph.Visor"  # en Wayland es el app_id de la ventana: el .desktop lo usa en StartupWMClass
GLib.set_prgname(APP_ID)      # antes de cargar Gtk, que toma de aquí el app_id (si no, sería «ventana.py»)
from gi.repository import Gdk, Gio, Gtk, WebKit2  # noqa: E402
HERE = os.path.dirname(os.path.abspath(__file__))
ICON = os.path.join(HERE, "iconos", "clawgraph.png")
IMAGE_MAX = 10 * 1024 * 1024  # el mismo límite que el servidor
IMAGE_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}


class Visor(Gtk.Application):
    def __init__(self, url, app_id=APP_ID):
        super().__init__(application_id=app_id, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.url = url
        self.win = None
        self.closing = False   # ya confirmado: dejar cerrar
        self.asking = False    # esperando la respuesta de la página

    def do_activate(self):
        if self.win:  # segunda ejecución: la ventana ya existe
            self.win.present()
            return
        GLib.set_application_name("ClawGraph")
        win = Gtk.ApplicationWindow(application=self, title="ClawGraph")
        win.set_default_size(1500, 950)
        if os.path.exists(ICON):
            win.set_icon_from_file(ICON)
        # sin proxy: la ventana solo habla con localhost, y con un proxy del sistema (redes de empresa) podría quedarse
        # esperándolo o mandarle hasta las peticiones a localhost
        try:
            WebKit2.WebContext.get_default().get_website_data_manager().set_network_proxy_settings(WebKit2.NetworkProxyMode.NO_PROXY, None)
        except Exception:
            try:
                WebKit2.WebContext.get_default().set_network_proxy_settings(WebKit2.NetworkProxyMode.NO_PROXY, None)
            except Exception:
                pass
        view = WebKit2.WebView()
        st = view.get_settings()
        # la página distingue esta ventana por el agente de usuario (sin el aviso del navegador al cerrar)
        st.set_user_agent_with_application_details("ClawGraphVentana", "1")
        st.set_javascript_can_access_clipboard(True)
        st.set_enable_developer_extras(True)  # clic derecho → Inspeccionar
        view.connect("close", lambda v: self.really_close())  # window.close() desde la página
        view.connect("notify::title", lambda v, p: win.set_title(v.get_title() or "ClawGraph"))
        view.connect("decide-policy", self.on_policy)
        win.add(view)
        win.connect("delete-event", self.on_delete)
        win.connect("key-press-event", self.on_key)
        # atajos de navegador que WebKitGTK no trae: recargar y zoom
        acc = Gtk.AccelGroup()
        for key, fn in (("<Control>r", lambda: view.reload()), ("F5", lambda: view.reload()),
                        ("<Control>plus", lambda: view.set_zoom_level(view.get_zoom_level() + 0.1)),
                        ("<Control>equal", lambda: view.set_zoom_level(view.get_zoom_level() + 0.1)),
                        ("<Control>minus", lambda: view.set_zoom_level(max(0.3, view.get_zoom_level() - 0.1))),
                        ("<Control>0", lambda: view.set_zoom_level(1.0)),
                        ("<Control>q", lambda: self.on_delete(win, None))):
            k, m = Gtk.accelerator_parse(key)
            acc.connect(k, m, 0, lambda *a, f=fn: (f(), True)[1])
        win.add_accel_group(acc)
        view.load_uri(self.url.split("#")[0] + "#app")
        win.show_all()
        self.win, self.view = win, view
        test = os.environ.get("CG_TEST_CLOSE_AFTER")  # pruebas: simular la ✕ pasados N segundos
        if test:
            GLib.timeout_add(int(float(test) * 1000), lambda: (print("[ventana] ✕ simulada", flush=True), self.on_delete(win, None), False)[2])
            js = os.environ.get("CG_TEST_JS")  # y, 2 s después, este JavaScript (p. ej. pulsar un botón del aviso)
            if js:
                GLib.timeout_add(int(float(test) * 1000) + 2000, lambda: (self.view.evaluate_javascript(js, -1, None, None, None, None), False)[1])

    def on_key(self, win, ev):
        # Ctrl+V (o Ctrl+Mayús+V) con una imagen en el portapapeles: WebKitGTK no se la da a la página, así que se lee
        # aquí y se le pasa (cgPasteImage). Sin imagen, el pegado normal de WebKit sigue como siempre.
        ctrl = ev.state & Gdk.ModifierType.CONTROL_MASK
        if ctrl and ev.keyval in (Gdk.KEY_v, Gdk.KEY_V):
            return self.paste_image()
        return False

    def paste_image(self):
        """Pasa a la página la imagen del portapapeles (o la imagen copiada desde Archivos). True si había una."""
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        data = mime = None
        if cb.wait_is_image_available():
            pix = cb.wait_for_image()
            if pix:
                ok, data = pix.save_to_bufferv("png", [], [])
                mime = "image/png" if ok else None
        elif cb.wait_is_uris_available():  # «Copiar» sobre un fichero de imagen en Archivos
            for uri in cb.wait_for_uris() or []:
                path = Gio.File.new_for_uri(uri).get_path() or ""
                mime = IMAGE_EXT.get(os.path.splitext(path)[1].lower())
                if mime and os.path.isfile(path) and os.path.getsize(path) <= IMAGE_MAX:
                    with open(path, "rb") as f:
                        data = f.read()
                    break
                mime = None
        if not data or not mime:
            return False
        b64 = base64.b64encode(bytes(data)).decode("ascii")
        self.view.evaluate_javascript(f"window.cgPasteImage ? cgPasteImage('{b64}', '{mime}') : 'no'", -1, None, None, None, None)
        return True

    def on_policy(self, view, decision, kind):
        # los enlaces externos (PRs de GitHub…) se abren en el navegador, no dentro de la ventana
        if kind in (WebKit2.PolicyDecisionType.NAVIGATION_ACTION, WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION):
            uri = decision.get_navigation_action().get_request().get_uri()
            base = self.url.split("#")[0].rstrip("/")
            if uri and not uri.startswith(base) and not uri.startswith("about:"):
                Gio.AppInfo.launch_default_for_uri(uri, None)
                decision.ignore()
                return True
        return False

    def on_delete(self, win, event):
        if self.closing:
            return False
        if not self.asking:
            self.asking = True
            # 'close' = no hay sesiones abiertas; 'wait' = la página muestra su aviso y llamará a window.close()
            self.view.evaluate_javascript("window.cgQuitRequest ? cgQuitRequest() : 'close'", -1, None, None, None, self.on_answer)
        return True  # de momento no se cierra

    def on_answer(self, view, res):
        self.asking = False
        try:
            ans = view.evaluate_javascript_finish(res).to_string()
        except GLib.Error as e:  # la página no responde (servidor caído…): se cierra sin más
            print(f"[ventana] la página no ha contestado ({e.message}): cierro", flush=True)
            ans = "close"
        print(f"[ventana] respuesta de la página: {ans}", flush=True)
        if ans == "close":
            self.really_close()

    def really_close(self):
        self.closing = True
        if self.win:
            self.win.destroy()
        self.quit()


if __name__ == "__main__":
    sys.exit(Visor(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8765/").run([sys.argv[0]]))
