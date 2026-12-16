# ClawGraph: arranca el visor (en WSL, en segundo plano) y lo abre en su propia ventana.
#
#   .\start.ps1                  arranca si hace falta y abre ClawGraph en su propia ventana
#                                (Chrome o Edge en modo app: sin pestañas ni barra de direcciones)
#   .\start.ps1 -Pestana         lo abre en una pestaña del navegador predeterminado
#   .\start.ps1 -Stop            para el visor
#   .\start.ps1 -Status          dice si está en marcha
#   .\start.ps1 -CrearAcceso     crea un acceso directo «ClawGraph» en el escritorio y otro en Inicio
#                                (el visor arranca solo al iniciar sesión en Windows, sin abrir el navegador)
#   .\start.ps1 -SinAutoarranque quita el arranque automático al iniciar sesión
#   .\start.ps1 -Port 9000 -Distro Ubuntu -NoBrowser
#   .\start.ps1 -Oculto          sin consola (así lo lanzan ClawGraph.cmd y los accesos directos): los errores
#                                salen en una ventana de aviso
#
# La ventana del navegador queda invisible hasta que la página ha pintado su pantalla de carga (su título pasa de
# «ClawGraph…» a «ClawGraph»): así no se ve el gris del navegador arrancando.
# Normalmente no lo llamas tú: haz doble clic en ClawGraph.cmd.
param(
  [int]$Port = 8765,
  [string]$Distro = "Ubuntu",
  [switch]$Stop,
  [switch]$Status,
  [switch]$NoBrowser,
  [switch]$CrearAcceso,
  [switch]$SinAutoarranque,
  [switch]$Pestana,
  [switch]$Oculto
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"  # la barra de progreso de Invoke-WebRequest lo hace muy lento
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$url = "http://localhost:$Port/"
$log = "/tmp/clawgraph-$Port.log"

# Sin -Distro: si no hay una llamada «Ubuntu», usa la primera Ubuntu instalada (p. ej. «Ubuntu-24.04»).
# Va en una función (wsl.exe -l tarda un cuarto de segundo): se llama cuando hace falta, no antes de abrir la ventana.
$distroExplicit = $PSBoundParameters.ContainsKey("Distro")
function Resolve-Distro {
  $installed = (wsl.exe -l -q) -replace "`0", "" | ForEach-Object { $_.Trim() } | Where-Object { $_ }
  if (-not $distroExplicit -and -not ($installed -contains $script:Distro)) {
    $other = $installed | Where-Object { $_ -like "Ubuntu*" } | Select-Object -First 1
    if ($other) { $script:Distro = $other }
  }
  if (-not ($installed -contains $script:Distro)) {
    Fail "No encuentro la distribución de WSL '$($script:Distro)'. Instaladas: $($installed -join ', ')"
  }
}

# Se comprueba contra 127.0.0.1: "localhost" resuelve antes a IPv6 (::1), que no llega a WSL,
# y PowerShell no reintenta por IPv4 (el navegador sí, por eso se abre con localhost).
# Con el puerto cerrado, Windows reintenta la conexión unos 2 s antes de fallar: por eso primero se mira si el
# puerto acepta conexiones, con un límite corto, y solo entonces se pregunta al visor.
function Test-Port {
  $c = New-Object Net.Sockets.TcpClient
  try { return ($c.ConnectAsync("127.0.0.1", $Port).Wait(150) -and $c.Connected) } catch { return $false } finally { $c.Dispose() }
}
function Test-Viewer {
  if (-not (Test-Port)) { return $false }
  try { $null = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 "http://127.0.0.1:$Port/api/state?since=999999999"; return $true } catch { return $false }
}
function Write-Step($msg, $color = "Gray") { Write-Host "  $msg" -ForegroundColor $color }
$icon = Join-Path $here "iconos\clawgraph.ico"

# Errores: en la consola y, sin ella (-Oculto), en una ventana de aviso.
$script:loadingWin = [IntPtr]::Zero  # la ventana de la página de carga, que se cierra si algo falla
function Fail($msg, $detail = "") {
  if ($script:loadingWin -ne [IntPtr]::Zero) { [CgWin]::Close($script:loadingWin) }
  Write-Step $msg Red
  if ($detail) { Write-Host $detail }
  if ($Oculto) {
    Add-Type -AssemblyName System.Windows.Forms
    $text = if ($detail) { "$msg`n`n$detail" } else { $msg }
    [void][System.Windows.Forms.MessageBox]::Show($text, "ClawGraph", "OK", "Error")
  }
  exit 1
}

# ---- ventanas de la app ----
# Al hacer clic se abre al instante la página de carga (cargando.html, copiada con tu tema), aún sin servidor.
# Chrome no deja que una página local consulte o abra localhost, así que es el lanzador quien, cuando el servidor
# contesta, abre la app en otra ventana: invisible, encima de la de carga y con la barra donde iba; cuando ha
# pintado, la muestra y cierra la de carga. Mientras una ventana no ha pintado, es transparente (WS_EX_LAYERED con
# opacidad 0, que para Chrome sigue siendo visible: carga y pinta igual), para que no se vea el gris del navegador.
# Las ventanas se reconocen por ser nuevas (clase Chrome_WidgetWin_1, la de Chrome y Edge, que no estaba antes).
function Add-Win32 {
  if ("CgWin" -as [type]) { return $true }
  try {
    Add-Type -ErrorAction Stop -TypeDefinition @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public static class CgWin {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc f, IntPtr l);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr h, int i);
  [DllImport("user32.dll")] static extern int SetWindowLong(IntPtr h, int i, int v);
  [DllImport("user32.dll")] static extern bool SetLayeredWindowAttributes(IntPtr h, uint key, byte alpha, uint flags);
  [DllImport("user32.dll")] static extern bool RedrawWindow(IntPtr h, IntPtr r, IntPtr rgn, uint flags);
  [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] static extern bool IsZoomed(IntPtr h);
  [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
  [StructLayout(LayoutKind.Sequential)] struct RECT { public int L, T, R, B; }
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
  [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr h, int attr, ref int value, int size);
  // sin las animaciones de Windows al abrir y cerrar (asoman aunque la ventana sea transparente)
  public static void NoAnim(IntPtr h) { int on = 1; DwmSetWindowAttribute(h, 3, ref on, 4); }  // DWMWA_TRANSITIONS_FORCEDISABLED
  public static void Topmost(IntPtr h, bool on) { SetWindowPos(h, new IntPtr(on ? -1 : -2), 0, 0, 0, 0, 0x0013); }  // NOMOVE|NOSIZE|NOACTIVATE
  public static string Title(IntPtr h) { StringBuilder sb = new StringBuilder(256); GetWindowText(h, sb, 256); return sb.ToString(); }
  public static IntPtr[] All() {
    List<IntPtr> l = new List<IntPtr>();
    EnumWindows(delegate (IntPtr h, IntPtr x) {
      if (!IsWindowVisible(h)) return true;
      StringBuilder sb = new StringBuilder(64);
      GetClassName(h, sb, 64);
      if (sb.ToString() == "Chrome_WidgetWin_1") l.Add(h);
      return true;
    }, IntPtr.Zero);
    return l.ToArray();
  }
  public static IntPtr Fresh(IntPtr[] before) {  // («New» chocaría con ::new de PowerShell)
    foreach (IntPtr h in All()) if (Array.IndexOf(before, h) < 0) return h;
    return IntPtr.Zero;
  }
  public static void Veil(IntPtr h) {
    SetWindowLong(h, -20, GetWindowLong(h, -20) | 0x80000 | 0x20);  // WS_EX_LAYERED | WS_EX_TRANSPARENT (sin clics)
    SetLayeredWindowAttributes(h, 0, 0, 2);                          // LWA_ALPHA, opacidad 0
  }
  public static void Unveil(IntPtr h, int exStyle) {
    SetWindowLong(h, -20, exStyle);
    RedrawWindow(h, IntPtr.Zero, IntPtr.Zero, 0x0001 | 0x0004 | 0x0400 | 0x0080);  // INVALIDATE|ERASE|FRAME|ALLCHILDREN
    SetForegroundWindow(h);
  }
  // pone h donde está over (posición, tamaño y maximizada)
  public static void PlaceOver(IntPtr h, IntPtr over) {
    if (IsZoomed(over)) { ShowWindow(h, 3); return; }  // SW_MAXIMIZE
    RECT r;
    if (GetWindowRect(over, out r)) SetWindowPos(h, IntPtr.Zero, r.L, r.T, r.R - r.L, r.B - r.T, 0x0014);  // NOZORDER|NOACTIVATE
  }
  public static void Front(IntPtr h) { SetWindowPos(h, IntPtr.Zero, 0, 0, 0, 0, 0x0013); }  // arriba del todo, sin activarla
  public static void Close(IntPtr h) { PostMessage(h, 0x0010, IntPtr.Zero, IntPtr.Zero); }  // WM_CLOSE
}
"@
    return $true
  } catch { return $false }
}

# Chrome (si está) o Edge (viene con Windows), con --app y un perfil aparte: una ventana independiente de tus
# pestañas, con su botón en la barra de tareas
function Find-Browser {
  @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
  ) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}

# Abre $target en una ventana --app, transparente hasta que su título casa con $painted (la página lo cambia tras
# pintar). Con $over (la de carga): la nueva nace detrás de ella (que queda por encima de todo mientras tanto) y se
# coloca justo donde está (Chrome le aplica después su propia posición, por eso se recoloca en cada vuelta); al
# pintar, se muestra y se cierra $over, que la deja a la vista. Devuelve la ventana (o 0).
function Show-AppWindow($exe, $target, $painted, $over = [IntPtr]::Zero) {
  $prof = Join-Path $env:LOCALAPPDATA "ClawGraph\ventana"
  # --no-proxy-server: con la detección automática del proxy de Windows (WPAD) activada, Chrome recién arrancado no
  # hace ninguna petición, ni a localhost, hasta terminarla (medido: 18 s); esta ventana solo habla con localhost
  # (los enlaces externos se abren en tu navegador). CalculateNativeWinOcclusion: sin él, Chrome puede dejar de
  # pintar una ventana tapada (la de la app, que nace detrás de la de carga).
  $argv = @("--app=$target", "--user-data-dir=`"$prof`"", "--no-first-run", "--no-default-browser-check",
            "--no-proxy-server", "--disable-features=CalculateNativeWinOcclusion")
  if (-not (Test-Path $prof)) { $argv += "--window-size=1500,950" }  # la primera vez; luego recuerda su tamaño
  $win32 = Add-Win32
  $before = if ($win32) { [CgWin]::All() } else { @() }
  if ($over -ne [IntPtr]::Zero) { [CgWin]::NoAnim($over); [CgWin]::Topmost($over, $true) }
  Start-Process -FilePath $exe -ArgumentList $argv
  if (-not $win32) { return [IntPtr]::Zero }
  $h = [IntPtr]::Zero; $ex = 0; $start = [DateTime]::UtcNow; $foundAt = $null; $uncovered = $false
  try {
    while (([DateTime]::UtcNow - $start).TotalSeconds -lt 10) {
      if ($h -eq [IntPtr]::Zero) {
        $h = [CgWin]::Fresh($before)
        if ($h -ne [IntPtr]::Zero) { $ex = [CgWin]::GetWindowLong($h, -20); [CgWin]::Veil($h); [CgWin]::NoAnim($h); $foundAt = [DateTime]::UtcNow }
      } else {
        if ($over -ne [IntPtr]::Zero) {
          [CgWin]::PlaceOver($h, $over)
          # respaldo, por si Chrome no pinta la nueva por estar tapada: la de carga deja de ir por encima
          if (-not $uncovered -and ([DateTime]::UtcNow - $foundAt).TotalSeconds -gt 2.5) {
            $uncovered = $true; [CgWin]::Topmost($over, $false); [CgWin]::Front($h)
          }
        }
        if ([CgWin]::Title($h) -match $painted) { return $h }
      }
      Start-Sleep -Milliseconds 10
    }
    Write-Step "La ventana no ha avisado de que esté pintada: la muestro igualmente." Yellow
    return $h
  } finally {
    if ($h -ne [IntPtr]::Zero) { [CgWin]::Unveil($h, $ex) }
    if ($over -ne [IntPtr]::Zero) { [CgWin]::Close($over) }
  }
}

# Tu tema y tu idioma para la página de carga: la app los manda al servidor (aspecto.json en WSL) y el lanzador los
# copia aquí al arrancar, porque la página de carga se abre antes de que el servidor esté en marcha
$lookCache = Join-Path $env:LOCALAPPDATA "ClawGraph\aspecto.json"
$loadingText = @{ es = "Cargando…"; en = "Loading…"; fr = "Chargement…"; de = "Wird geladen…" }  # los de idiomas.json
function Read-Look {
  $look = @{ theme = "moderno"; lang = "es" }
  try {
    $d = Get-Content -Raw -LiteralPath $lookCache | ConvertFrom-Json
    if ($d.theme -match '^[a-z0-9-]{1,20}$') { $look.theme = $d.theme }
    if ($loadingText.ContainsKey([string]$d.lang)) { $look.lang = $d.lang }
    foreach ($k in "bg", "panel", "border", "text", "muted", "accent") { if ($d.$k -match '^#[0-9a-f]{6}$') { $look[$k] = $d.$k } }
  } catch {}
  return $look
}
function Save-Look($l) {
  if (-not $l) { return }
  try {
    New-Item -ItemType Directory -Force (Split-Path $lookCache) | Out-Null
    $l | ConvertTo-Json -Compress | Set-Content -LiteralPath $lookCache -Encoding UTF8
  } catch {}
}
# cargando.html con tu tema, en %LOCALAPPDATA%\ClawGraph; devuelve su URL file:///
function Write-LoadingPage {
  $look = Read-Look
  $css = ($look.Keys | Where-Object { $_ -notin "theme", "lang" } | ForEach-Object { "--$($_): $($look[$_]);" }) -join " "
  $fonts = ""
  if ($look.theme -eq "retro") {  # las fuentes del tema retro, en data: (una página file:// no puede cargar otros ficheros)
    $f = @{ "CG Arcade" = "PressStart2P-Regular.ttf"; "CG Pixel" = "VT323-Regular.ttf" }
    $fonts = ($f.Keys | ForEach-Object {
      $p = Join-Path $here "fuentes\$($f[$_])"
      $adj = if ($_ -eq "CG Pixel") { " size-adjust: 135%;" } else { "" }  # como en index.html
      if (Test-Path $p) { "@font-face { font-family: `"$_`"; src: url(data:font/ttf;base64,$([Convert]::ToBase64String([IO.File]::ReadAllBytes($p))));$adj }" }
    }) -join "`n"
  }
  $html = [IO.File]::ReadAllText((Join-Path $here "cargando.html"), [Text.Encoding]::UTF8)
  $html = $html.Replace("__CG_THEME__", $look.theme).Replace("__CG_LOADING__", $loadingText[$look.lang])
  $html = $html.Replace("/*__CG_LOOK__*/", ":root { $css }").Replace("/*__CG_FONTS__*/", $fonts)
  $out = Join-Path $env:LOCALAPPDATA "ClawGraph\cargando.html"
  New-Item -ItemType Directory -Force (Split-Path $out) | Out-Null
  [IO.File]::WriteAllText($out, $html, (New-Object Text.UTF8Encoding $false))
  return ([Uri]$out).AbsoluteUri
}
# dónde va la barra de la página de carga $s segundos después de pintar: hacia el 40 % en 4 s con
# cubic-bezier(.15, .7, .3, 1), la misma curva que su CSS
function Get-BootEstimate($s) {
  $x = [Math]::Min(1.0, $s / 4.0)
  $lo = 0.0; $hi = 1.0
  for ($i = 0; $i -lt 30; $i++) {  # el t de la curva para ese x
    $t = ($lo + $hi) / 2
    $bx = 3 * (1 - $t) * (1 - $t) * $t * 0.15 + 3 * (1 - $t) * $t * $t * 0.3 + $t * $t * $t
    if ($bx -lt $x) { $lo = $t } else { $hi = $t }
  }
  $t = ($lo + $hi) / 2
  $by = 3 * (1 - $t) * (1 - $t) * $t * 0.7 + 3 * (1 - $t) * $t * $t * 1.0 + $t * $t * $t
  return [Math]::Round(0.4 * $by, 3)
}

Write-Host "ClawGraph" -ForegroundColor DarkYellow

if ($CrearAcceso) {
  # sin consola: conhost --headless ejecuta PowerShell sin ninguna ventana (-Oculto: los errores, en un aviso)
  $ps = Get-Command pwsh.exe -ErrorAction SilentlyContinue
  $psExe = if ($ps) { $ps.Source } else { "powershell.exe" }
  $conhost = Join-Path $env:SystemRoot "System32\conhost.exe"
  $psArgs = "--headless `"$psExe`" -NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $here 'start.ps1')`" -Oculto"
  $lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "ClawGraph.lnk"
  $sh = New-Object -ComObject WScript.Shell
  $s = $sh.CreateShortcut($lnk)
  $s.TargetPath = $conhost
  $s.Arguments = $psArgs
  $s.WorkingDirectory = $here
  $s.WindowStyle = 7  # minimizada
  $s.IconLocation = "$icon,0"
  $s.Description = "Visor de sesiones de Claude Code"
  $s.Save()
  Write-Step "Acceso directo creado: $lnk" Green

  # Arranque automático: acceso directo en la carpeta Inicio, sin navegador: al abrir el visor ya está en marcha.
  $auto = Join-Path ([Environment]::GetFolderPath("Startup")) "ClawGraph.lnk"
  $a = $sh.CreateShortcut($auto)
  $a.TargetPath = $conhost
  $a.Arguments = "$psArgs -NoBrowser"
  $a.WorkingDirectory = $here
  $a.WindowStyle = 7  # minimizada
  $a.IconLocation = "$icon,0"
  $a.Description = "Arranca el visor de sesiones de Claude Code al iniciar sesión"
  $a.Save()
  Write-Step "Arranque automático al iniciar sesión: $auto" Green
  Write-Step "(para quitarlo: .\ClawGraph.cmd -SinAutoarranque)"
  return
}

if ($SinAutoarranque) {
  $auto = Join-Path ([Environment]::GetFolderPath("Startup")) "ClawGraph.lnk"
  if (Test-Path $auto) { Remove-Item $auto; Write-Step "Arranque automático quitado." Green }
  else { Write-Step "No estaba activado el arranque automático." }
  return
}

if ($Stop) {
  Resolve-Distro
  # pkill sin bash de por medio: así no se mata a sí mismo
  wsl.exe -d $Distro -- pkill -f "server.py --port $Port" 2>$null
  Start-Sleep -Milliseconds 600
  if (Test-Viewer) { Write-Step "No se ha podido parar el visor del puerto $Port." Red; exit 1 }
  Write-Step "Visor parado." Green
  return
}

if ($Status) {
  if (Test-Viewer) { Write-Step "En marcha en $url" Green } else { Write-Step "Parado." Yellow }
  return
}

# Comprobaciones dentro de WSL (casi medio segundo): con consola, al arrancar; sin ella, solo si el servidor no
# arranca, para explicar por qué (con -Oculto los avisos no los vería nadie y retrasarían la ventana)
function Test-Requisitos {
  $check = wsl.exe -d $Distro -- bash -lc 'for c in python3 tmux gh claude; do command -v $c >/dev/null && echo "ok $c" || echo "falta $c"; done'
  foreach ($line in $check) {
    if ($line -like "falta python3*") { Fail "Falta python3 en WSL: sudo apt install python3" }
    if ($line -like "falta tmux*") { Write-Step "Aviso: falta tmux (sudo apt install tmux). Sin él no podrás escribir a las sesiones ni arrancarlas." Yellow }
    if ($line -like "falta gh*") { Write-Step "Aviso: falta gh (GitHub CLI). La pestaña PRs no funcionará." Yellow }
    if ($line -like "falta claude*") { Write-Step "Aviso: no encuentro 'claude' en WSL. No podrás arrancar sesiones desde el visor." Yellow }
  }
}

# La página de carga, lo primero: antes de mirar nada en WSL (ni si el servidor ya está en marcha)
$exe = if (-not $NoBrowser -and -not $Pestana) { Find-Browser }
if (-not $NoBrowser -and -not $Pestana -and -not $exe) {
  Write-Step "No encuentro Chrome ni Edge: lo abro en una pestaña de tu navegador." Yellow
  $Pestana = $true
}
if ($exe) {
  $script:loadingWin = Show-AppWindow $exe (Write-LoadingPage) '^ClawGraph…$'
  $shownAt = [DateTime]::UtcNow
}

if (Test-Viewer) {
  Write-Step "Ya estaba en marcha en $url"
} else {
  Resolve-Distro
  if (-not $Oculto) { Test-Requisitos }

  Write-Step "Arrancando el servidor en WSL ($Distro)…"
  # wsl.exe oculto que mantiene vivo el servidor; la salida va al log dentro de WSL
  Start-Process -WindowStyle Hidden -FilePath "wsl.exe" -ArgumentList @(
    "-d", $Distro, "--cd", "`"$here`"", "--", "python3", "server.py", "--port", "$Port", "--log", $log
  )
  $ok = $false
  $deadline = [DateTime]::UtcNow.AddSeconds(20)
  while ([DateTime]::UtcNow -lt $deadline) { if (Test-Viewer) { $ok = $true; break }; Start-Sleep -Milliseconds 50 }
  if (-not $ok) {
    if ($Oculto) { Test-Requisitos }
    Fail "El servidor no responde. Últimas líneas del log ($log en WSL):" ((wsl.exe -d $Distro -- tail -n 20 $log) -join "`n")
  }
  Write-Step "En marcha en $url  (log: $log en WSL)" Green
}

if ($NoBrowser) { return }
if ($Pestana) {
  Start-Process $url
} else {
  # la app, encima de la página de carga y con la barra donde iba (más lo que tarde la nueva ventana en pintar)
  $boot = Get-BootEstimate (([DateTime]::UtcNow - $shownAt).TotalSeconds + 0.3)
  $null = Show-AppWindow $exe "${url}?boot=$boot#app" '^ClawGraph(?!…)' $script:loadingWin
  $script:loadingWin = [IntPtr]::Zero
  Write-Step "Abierto en su propia ventana ($(Split-Path -Leaf $exe))."
}
# tu tema y tu idioma, para la página de carga del próximo arranque
try { Save-Look (Invoke-RestMethod -TimeoutSec 3 "http://127.0.0.1:$Port/api/state?since=999999999").uiLook } catch {}
