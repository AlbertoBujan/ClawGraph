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
#
# Normalmente no lo llamas tú: haz doble clic en ClawGraph.cmd.
param(
  [int]$Port = 8765,
  [string]$Distro = "Ubuntu",
  [switch]$Stop,
  [switch]$Status,
  [switch]$NoBrowser,
  [switch]$CrearAcceso,
  [switch]$SinAutoarranque,
  [switch]$Pestana
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$url = "http://localhost:$Port/"
$log = "/tmp/clawgraph-$Port.log"

# Sin -Distro: si no hay una llamada «Ubuntu», usa la primera Ubuntu instalada (p. ej. «Ubuntu-24.04»).
if (-not $PSBoundParameters.ContainsKey("Distro")) {
  $installed = (wsl.exe -l -q) -replace "`0", "" | ForEach-Object { $_.Trim() } | Where-Object { $_ }
  if (-not ($installed -contains $Distro)) {
    $other = $installed | Where-Object { $_ -like "Ubuntu*" } | Select-Object -First 1
    if ($other) { $Distro = $other }
  }
}

# Se comprueba contra 127.0.0.1: "localhost" resuelve antes a IPv6 (::1), que no llega a WSL,
# y PowerShell no reintenta por IPv4 (el navegador sí, por eso se abre con localhost).
function Test-Viewer {
  try { $null = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 "http://127.0.0.1:$Port/api/state?since=999999999"; return $true } catch { return $false }
}
function Write-Step($msg, $color = "Gray") { Write-Host "  $msg" -ForegroundColor $color }
$icon = Join-Path $here "iconos\clawgraph.ico"

# Ventana propia: Chrome (si está) o Edge (viene con Windows) con --app y un perfil aparte, para que sea
# una ventana independiente de tus pestañas, con su botón en la barra de tareas.
function Open-App {
  $candidates = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
  )
  $exe = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
  if (-not $exe) {
    Write-Step "No encuentro Chrome ni Edge: lo abro en una pestaña de tu navegador." Yellow
    Start-Process $url
    return
  }
  $prof = Join-Path $env:LOCALAPPDATA "ClawGraph\ventana"
  $argv = @("--app=${url}#app", "--user-data-dir=`"$prof`"", "--no-first-run", "--no-default-browser-check")
  if (-not (Test-Path $prof)) { $argv += "--window-size=1500,950" }  # la primera vez; luego recuerda su tamaño
  Start-Process -FilePath $exe -ArgumentList $argv
  Write-Step "Abierto en su propia ventana ($(Split-Path -Leaf $exe))."
}

Write-Host "ClawGraph" -ForegroundColor DarkYellow

if ($CrearAcceso) {
  $lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "ClawGraph.lnk"
  $sh = New-Object -ComObject WScript.Shell
  $s = $sh.CreateShortcut($lnk)
  $s.TargetPath = Join-Path $here "ClawGraph.cmd"
  $s.WorkingDirectory = $here
  $s.WindowStyle = 7  # minimizada
  $s.IconLocation = "$icon,0"
  $s.Description = "Visor de sesiones de Claude Code"
  $s.Save()
  Write-Step "Acceso directo creado: $lnk" Green

  # Arranque automático: acceso directo en la carpeta Inicio, sin navegador: al abrir el visor ya está en marcha.
  $auto = Join-Path ([Environment]::GetFolderPath("Startup")) "ClawGraph.lnk"
  $a = $sh.CreateShortcut($auto)
  $a.TargetPath = Join-Path $here "ClawGraph.cmd"
  $a.Arguments = "-NoBrowser"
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

if (Test-Viewer) {
  Write-Step "Ya estaba en marcha en $url"
} else {
  # comprobaciones mínimas dentro de WSL
  $distros = (wsl.exe -l -q) -replace "`0", "" | Where-Object { $_.Trim() }
  if (-not ($distros | Where-Object { $_.Trim() -eq $Distro })) {
    Write-Step "No encuentro la distribución de WSL '$Distro'. Instaladas: $($distros -join ', ')" Red; exit 1
  }
  $check = wsl.exe -d $Distro -- bash -lc 'for c in python3 tmux gh claude; do command -v $c >/dev/null && echo "ok $c" || echo "falta $c"; done'
  foreach ($line in $check) {
    if ($line -like "falta python3*") { Write-Step "Falta python3 en WSL: sudo apt install python3" Red; exit 1 }
    if ($line -like "falta tmux*") { Write-Step "Aviso: falta tmux (sudo apt install tmux). Sin él no podrás escribir a las sesiones ni arrancarlas." Yellow }
    if ($line -like "falta gh*") { Write-Step "Aviso: falta gh (GitHub CLI). La pestaña PRs no funcionará." Yellow }
    if ($line -like "falta claude*") { Write-Step "Aviso: no encuentro 'claude' en WSL. No podrás arrancar sesiones desde el visor." Yellow }
  }

  Write-Step "Arrancando el servidor en WSL ($Distro)…"
  # wsl.exe oculto que mantiene vivo el servidor; la salida va al log dentro de WSL
  Start-Process -WindowStyle Hidden -FilePath "wsl.exe" -ArgumentList @(
    "-d", $Distro, "--cd", "`"$here`"", "--", "python3", "server.py", "--port", "$Port", "--log", $log
  )
  $ok = $false
  for ($i = 0; $i -lt 40; $i++) { Start-Sleep -Milliseconds 500; if (Test-Viewer) { $ok = $true; break } }
  if (-not $ok) {
    Write-Step "El servidor no responde. Últimas líneas del log ($log):" Red
    wsl.exe -d $Distro -- tail -n 20 $log
    exit 1
  }
  Write-Step "En marcha en $url  (log: $log en WSL)" Green
}

if ($NoBrowser) { return }
if ($Pestana) { Start-Process $url } else { Open-App }
