@echo off
rem First run sets up Python packages in %USERPROFILE%\.fm-assistant (short path: long ones break the text reader).
cd /d "%~dp0"
if exist "..\python\pythonw.exe" goto installed
set "VENV=%USERPROFILE%\.fm-assistant\venv"
if not exist "%VENV%\Scripts\python.exe" py -3.11 -m venv "%VENV%" || goto fail
fc /b requirements.txt "%VENV%\installed.txt" >nul 2>&1 || (
  "%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto fail
  copy /y requirements.txt "%VENV%\installed.txt" >nul
)
start "" "%VENV%\Scripts\pythonw.exe" overlay.py %*
exit /b
:fail
echo Setup failed. See the message above.
pause
:installed
rem Installed with FM27AssistantSetup.exe, which brings its own Python. Nothing outside its folder is used.
set "PY=%~dp0..\python"
set PYTHONHOME=
set PYTHONPATH=
set PYTHONNOUSERSITE=1
fc /b requirements.txt "%PY%\installed.txt" >nul 2>&1 || (
  "%PY%\python.exe" -m pip install --disable-pip-version-check --no-warn-script-location -r requirements.txt && copy /y requirements.txt "%PY%\installed.txt" >nul
)
start "" "%PY%\pythonw.exe" overlay.py %*
exit /b
