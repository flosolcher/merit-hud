@echo off
rem Build a standalone Windows program (dist\merithud.exe) with PyInstaller.
cd /d "%~dp0"
py -3 -m venv .build-venv || goto :error
call .build-venv\Scripts\activate.bat
pip install --quiet --upgrade pip pyinstaller PySide6 || goto :error
python merithud.py --write-icon build\icon.ico || goto :error
pyinstaller --noconfirm --onefile --windowed --name merithud --icon build\icon.ico merithud.py || goto :error
echo built: dist\merithud.exe
goto :eof
:error
echo build failed
exit /b 1
