@echo off
rem Doble clic: arranca ClawGraph (si no lo estaba) y lo abre en su propia ventana, sin consola.
rem Opciones: ClawGraph.cmd -Pestana | -Chrome | -Stop | -Status | -CrearAcceso | -SinAutoarranque | -Port 9000
rem Usa PowerShell 7 (pwsh) si existe; si no, el de Windows
set "CG_PS=powershell"
where pwsh >nul 2>nul
if %errorlevel%==0 set "CG_PS=pwsh"
rem Abrir la ventana (sin opciones, o solo -Pestana / -NoBrowser / -Chrome): se relanza sin consola con conhost --headless
rem (la de este .cmd se cierra al instante) y los errores salen en una ventana de aviso. El resto, en esta consola.
if "%~1"=="" goto oculto
if /i "%~1"=="-Pestana" if "%~2"=="" goto oculto
if /i "%~1"=="-NoBrowser" if "%~2"=="" goto oculto
if /i "%~1"=="-Chrome" if "%~2"=="" goto oculto
%CG_PS% -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
if errorlevel 1 pause
exit /b
:oculto
start "" "%SystemRoot%\System32\conhost.exe" --headless %CG_PS% -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -Oculto %*
