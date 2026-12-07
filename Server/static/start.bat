@echo off
cd /d "%~dp0"
chcp 65001 >nul
where python >nul 2>nul && (python app.py & goto :end)
where py >nul 2>nul && (py app.py & goto :end)
echo Python is not installed. Download it from python.org and tick "Add Python to PATH" during install.
:end
pause
