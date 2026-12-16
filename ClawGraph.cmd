@echo off
rem Doble clic: arranca ClawGraph (si no lo estaba) y lo abre en su propia ventana.
rem Opciones: ClawGraph.cmd -Pestana | -Stop | -Status | -CrearAcceso | -SinAutoarranque | -Port 9000
rem Usa PowerShell 7 (pwsh) si existe; si no, el de Windows
where pwsh >nul 2>nul
if %errorlevel%==0 (
  pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
)
if errorlevel 1 pause
