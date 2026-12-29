@echo off
cd /d "%~dp0"
set "PYW=%LOCALAPPDATA%\Programs\Python\Python310\pythonw.exe"
if exist "%PYW%" (
    start "" "%PYW%" "%~dp0main.py"
) else (
    start "" pyw -3.10 "%~dp0main.py"
)
