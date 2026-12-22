@echo off
cd /d "%~dp0"
if exist .venv\ok goto abrir
echo Instalando (so na primeira vez)...
py -3.13 -m venv .venv || py -m venv .venv || goto erro
.venv\Scripts\python -m pip install -r requirements.txt || goto erro
echo ok > .venv\ok
:abrir
start "" .venv\Scripts\pythonw.exe app.py %*
exit /b
:erro
echo.
echo Falhou. Instale o Python 3.13 em python.org e tente de novo.
pause
