@echo off
setlocal
cd /d "%~dp0.."

py -3 -m venv .build-venv
call .build-venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r server\requirements.txt
python -m pip install -r desktop\build-requirements.txt

pyinstaller --noconfirm --clean --onedir --console ^
  --name ClinicPro ^
  --paths . ^
  --add-data "web;web" ^
  --hidden-import waitress ^
  --hidden-import waitress.server ^
  --hidden-import waitress.channel ^
  --hidden-import server.app ^
  --collect-submodules server ^
  desktop\launcher.py

if errorlevel 1 (
  echo Build failed.
  exit /b 1
)

echo.
echo Build complete: dist\ClinicPro\ClinicPro.exe
echo Copy the entire ClinicPro folder when distributing the desktop build.
endlocal
