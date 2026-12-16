// Ventana propia de ClawGraph para Windows (WinForms + WebView2), el equivalente de ventana.py en Linux.
//
// A diferencia de una ventana de Chrome (--app), aquí se puede interceptar el cierre (la ✕): en vez de cerrar, se le
// pregunta a la página (window.cgQuitRequest) y es ella la que muestra su aviso de salida, con los estilos de la app.
// La ventana solo se cierra cuando la página lo pide (postMessage('close'), tras confirmar o si no hay sesiones
// abiertas): window.close() no sirve, porque Chromium solo deja cerrar las ventanas que abrió un script.
//
// No se compila en el repo: start.ps1 la compila la primera vez con el csc.exe de .NET Framework, que viene con
// Windows (por eso es C# 5: sin $"", ?. ni =>), contra el SDK de WebView2 que descarga de NuGet (ver start.ps1).
//
//   ClawGraph.exe <url> <cargando.html> <carpeta de datos> [#fondo #barra #texto #borde] [--anim=<nnn>]
//
// Mientras el servidor no contesta muestra la página de carga; cuando contesta, abre la app con ?boot=<barra>#app
// (y &anim=<nnn>, la animación que mostraba la página de carga, para que la de la app siga con la misma).
// Una segunda ejecución no abre otra ventana: trae al frente la que ya hay.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

static class Programa {
  [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr ctx);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern uint RegisterWindowMessage(string s);
  [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
  public static uint MsgShow;

  [STAThread]
  static void Main(string[] args) {
    if (args.Length < 3) { MessageBox.Show("Uso: ClawGraph.exe <url> <cargando.html> <carpeta de datos>", "ClawGraph"); return; }
    MsgShow = RegisterWindowMessage("ClawGraph.Ventana.Mostrar");
    bool first;
    using (Mutex m = new Mutex(true, "ClawGraph.Ventana." + new Uri(args[0]).Port, out first)) {
      if (!first) { PostMessage(new IntPtr(0xffff), MsgShow, IntPtr.Zero, IntPtr.Zero); return; }  // HWND_BROADCAST
      try { SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch { }  // PER_MONITOR_AWARE_V2: nítida en pantallas con escala
      Application.EnableVisualStyles();
      Application.SetCompatibleTextRenderingDefault(false);
      Application.Run(new Ventana(args));
    }
  }
}

class Ventana : Form {
  [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr h, int attr, ref int value, int size);

  readonly string url, loading, dataDir, placeFile;
  string anim = "";
  readonly WebView2 view = new WebView2();
  readonly DateTime shownAt = DateTime.UtcNow;
  bool appLoaded;   // ya está la app (no la página de carga)
  bool closing;     // ya confirmado: dejar cerrar
  bool asking;      // esperando la respuesta de la página
  Color bg = Color.FromArgb(0x0e, 0x10, 0x16), bar = Color.FromArgb(0x15, 0x19, 0x22),
        text = Color.FromArgb(0xe7, 0xe9, 0xef), border = Color.FromArgb(0x26, 0x2c, 0x39);

  public Ventana(string[] all) {
    System.Collections.Generic.List<string> rest = new System.Collections.Generic.List<string>();
    foreach (string a in all) {
      if (a.StartsWith("--anim=")) { string n = a.Substring(7); if (n.Length == 3 && char.IsDigit(n[0]) && char.IsDigit(n[1]) && char.IsDigit(n[2])) anim = n; }
      else rest.Add(a);
    }
    string[] args = rest.ToArray();
    url = args[0].Split('#')[0];
    loading = args[1];
    dataDir = args[2];
    placeFile = Path.Combine(dataDir, "ventana.txt");
    if (args.Length >= 7) { bg = Hex(args[3], bg); bar = Hex(args[4], bar); text = Hex(args[5], text); border = Hex(args[6], border); }
    Text = "ClawGraph";
    BackColor = bg;
    try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
    StartPosition = FormStartPosition.Manual;
    RestorePlace();
    view.Dock = DockStyle.Fill;
    view.DefaultBackgroundColor = bg;  // sin el blanco de WebView2 antes de pintar la página
    Controls.Add(view);
    Load += delegate { Init(); };
    HandleCreated += delegate { Paint_(); };
  }

  static Color Hex(string s, Color dflt) {
    try { if (s.Length == 7 && s[0] == '#') return Color.FromArgb(Convert.ToInt32(s.Substring(1), 16) | unchecked((int)0xff000000)); } catch { }
    return dflt;
  }
  static int ColorRef(Color c) { return c.R | (c.G << 8) | (c.B << 16); }

  // barra de título con los colores del tema (Windows 11; en Windows 10 solo el modo oscuro o claro)
  void Paint_() {
    int dark = (text.GetBrightness() > bg.GetBrightness()) ? 1 : 0;
    if (DwmSetWindowAttribute(Handle, 20, ref dark, 4) != 0) DwmSetWindowAttribute(Handle, 19, ref dark, 4);  // modo oscuro
    int v = ColorRef(bar); DwmSetWindowAttribute(Handle, 35, ref v, 4);     // DWMWA_CAPTION_COLOR
    v = ColorRef(text); DwmSetWindowAttribute(Handle, 36, ref v, 4);        // DWMWA_TEXT_COLOR
    v = ColorRef(border); DwmSetWindowAttribute(Handle, 34, ref v, 4);      // DWMWA_BORDER_COLOR
  }

  async void Init() {
    try {
      CoreWebView2EnvironmentOptions opts = new CoreWebView2EnvironmentOptions();
      // sin proxy: con la detección automática del proxy de Windows, Chromium recién arrancado no hace ninguna
      // petición, ni a localhost, hasta terminarla (medido: 18 s); la ventana solo habla con localhost
      opts.AdditionalBrowserArguments = "--no-proxy-server";
      CoreWebView2Environment env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(dataDir, "webview2"), opts);
      await view.EnsureCoreWebView2Async(env);
    } catch (Exception e) {
      MessageBox.Show("No se ha podido abrir la ventana (WebView2):\n\n" + e.Message, "ClawGraph", MessageBoxButtons.OK, MessageBoxIcon.Error);
      closing = true; Close(); return;
    }
    CoreWebView2 core = view.CoreWebView2;
    // la página distingue esta ventana por el agente de usuario (sin el aviso del navegador al cerrar)
    core.Settings.UserAgent = core.Settings.UserAgent + " ClawGraphVentana/1";
    core.Settings.IsStatusBarEnabled = false;
    core.Settings.IsPasswordAutosaveEnabled = false;
    core.Settings.IsGeneralAutofillEnabled = false;
    core.DocumentTitleChanged += delegate { Text = string.IsNullOrEmpty(core.DocumentTitle) ? "ClawGraph" : core.DocumentTitle; };
    core.WindowCloseRequested += delegate { ReallyClose(); };  // por si acaso: la página cierra con postMessage('close')
    core.NewWindowRequested += delegate (object s, CoreWebView2NewWindowRequestedEventArgs e) { e.Handled = true; External(e.Uri); };
    core.NavigationStarting += delegate (object s, CoreWebView2NavigationStartingEventArgs e) {
      if (e.Uri.StartsWith(url) || e.Uri.StartsWith("about:") || e.Uri.StartsWith("data:") || e.Uri.StartsWith("file:")) return;
      e.Cancel = true; External(e.Uri);  // enlaces externos (PRs de GitHub…): en tu navegador
    };
    core.WebMessageReceived += OnMessage;
    core.Navigate(new Uri(loading).AbsoluteUri);
    WaitServer();
  }

  // mensajes de la página (postMessage): 'close' tras confirmar la salida (window.close() no funciona en una
  // ventana que no abrió un script) y 'look …', su tema, para pintar la barra de título igual
  void OnMessage(object s, CoreWebView2WebMessageReceivedEventArgs e) {
    string m;
    try { m = e.TryGetWebMessageAsString(); } catch { return; }
    if (m == "close") { ReallyClose(); return; }
    if (m == null || !m.StartsWith("look ")) return;
    string[] p = m.Substring(5).Split(' ');
    if (p.Length < 4) return;
    bg = Hex(p[0], bg); bar = Hex(p[1], bar); text = Hex(p[2], text); border = Hex(p[3], border);
    BackColor = bg; view.DefaultBackgroundColor = bg;
    Paint_();
  }

  static void External(string uri) {
    if (uri != null && (uri.StartsWith("http://") || uri.StartsWith("https://")))
      try { Process.Start(new ProcessStartInfo(uri) { UseShellExecute = true }); } catch { }
  }

  // espera a que el servidor conteste y abre la app con la barra de carga donde iba
  void WaitServer() {
    Uri probe = new Uri(new Uri(url.Replace("localhost", "127.0.0.1")), "api/state?since=999999999");
    Task.Run(delegate {
      while (!IsDisposed) {
        try {
          HttpWebRequest r = (HttpWebRequest)WebRequest.Create(probe);
          r.Proxy = null; r.Timeout = 1500;
          r.Headers["Cache-Control"] = "no-cache";
          using (r.GetResponse()) { }
          break;
        } catch { Thread.Sleep(80); }
      }
      try {
        BeginInvoke((MethodInvoker)delegate {
          double boot = BootEstimate((DateTime.UtcNow - shownAt).TotalSeconds + 0.2);
          appLoaded = true;
          view.CoreWebView2.Navigate(url + "?boot=" + boot.ToString(System.Globalization.CultureInfo.InvariantCulture) +
            (anim != "" ? "&anim=" + anim : "") + "#app");
        });
      } catch (InvalidOperationException) { }  // la ventana ya se ha cerrado
    });
  }

  // dónde va la barra de la página de carga s segundos después de abrirla: hacia el 40 % en 4 s con
  // cubic-bezier(.15, .7, .3, 1), la misma curva que el CSS de cargando.html
  static double BootEstimate(double s) {
    double x = Math.Min(1.0, s / 4.0), lo = 0, hi = 1, t;
    for (int i = 0; i < 30; i++) {
      t = (lo + hi) / 2;
      double bx = 3 * (1 - t) * (1 - t) * t * 0.15 + 3 * (1 - t) * t * t * 0.3 + t * t * t;
      if (bx < x) lo = t; else hi = t;
    }
    t = (lo + hi) / 2;
    return Math.Round(0.4 * (3 * (1 - t) * (1 - t) * t * 0.7 + 3 * (1 - t) * t * t + t * t * t), 3);
  }

  protected override void OnFormClosing(FormClosingEventArgs e) {
    if (closing || !appLoaded || view.CoreWebView2 == null || e.CloseReason == CloseReason.WindowsShutDown) {
      SavePlace(); base.OnFormClosing(e); return;
    }
    e.Cancel = true;  // de momento no se cierra
    if (!asking) Ask();
  }

  // 'close' = no hay sesiones abiertas (la página ya ha avisado al servidor); 'wait' = la página muestra su aviso y
  // llamará a window.close(). Si la página no contesta (servidor caído…), se cierra sin más.
  async void Ask() {
    asking = true;
    string ans = "close";
    try {
      Task<string> js = view.CoreWebView2.ExecuteScriptAsync("window.cgQuitRequest ? cgQuitRequest() : 'close'");
      if (await Task.WhenAny(js, Task.Delay(3000)) == js) ans = js.Result.Trim('"');
    } catch { }
    asking = false;
    if (ans != "wait") ReallyClose();
  }

  void ReallyClose() { closing = true; BeginInvoke((MethodInvoker)Close); }

  protected override void WndProc(ref Message m) {
    if (m.Msg == (int)Programa.MsgShow && Programa.MsgShow != 0) {  // segunda ejecución: al frente
      if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
      Activate();
    }
    base.WndProc(ref m);
  }

  // posición y tamaño de la ventana, para la próxima vez
  void RestorePlace() {
    Rectangle r = new Rectangle(0, 0, 1500, 950);
    bool max = false, ok = false;
    try {
      string[] p = File.ReadAllText(placeFile).Trim().Split(' ');
      r = new Rectangle(int.Parse(p[0]), int.Parse(p[1]), int.Parse(p[2]), int.Parse(p[3]));
      max = p.Length > 4 && p[4] == "max";
      foreach (Screen sc in Screen.AllScreens) if (sc.WorkingArea.IntersectsWith(r)) ok = true;
    } catch { }
    if (!ok) {  // la primera vez (o si la pantalla ya no está): centrada en la principal
      Rectangle wa = Screen.PrimaryScreen.WorkingArea;
      r.Width = Math.Min(r.Width, wa.Width); r.Height = Math.Min(r.Height, wa.Height);
      r.X = wa.X + (wa.Width - r.Width) / 2; r.Y = wa.Y + (wa.Height - r.Height) / 2;
    }
    Bounds = r;
    if (max) WindowState = FormWindowState.Maximized;
  }

  void SavePlace() {
    try {
      Rectangle r = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
      File.WriteAllText(placeFile, r.X + " " + r.Y + " " + r.Width + " " + r.Height + (WindowState == FormWindowState.Maximized ? " max" : ""));
    } catch { }
  }
}
