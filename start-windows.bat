@echo off
rem Start the overlay without a console window (needs Python + PySide6).
start "" pythonw "%~dp0merithud.py" %*
