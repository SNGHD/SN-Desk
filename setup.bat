@echo off
cd /d "%~dp0"
echo Setting up SN Desk (Python 3.10+ required)...
py -3 -m venv .venv || python -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
if not exist config.toml copy config.example.toml config.toml
if not exist .vscode xcopy /E /I /Y vscode-config .vscode >nul
echo.
echo Done. Edit config.toml (add your e-mail under [sec]) and double-click run.bat
pause
