@echo off
setlocal
cd /d "%~dp0"
title Aplikator
if not exist ".env" copy ".env.example" ".env" >nul
set "PY=.venv\Scripts\python.exe"

rem Biblioteki sa zainstalowane i ich lista sie nie zmienila: start od razu, takze bez internetu
if not exist "%PY%" goto instalacja
fc /b requirements.txt .venv\requirements.txt >nul 2>nul
if not errorlevel 1 goto uruchom

:instalacja
where uv >nul 2>nul
if not errorlevel 1 goto uv
if not exist "%USERPROFILE%\.local\bin\uv.exe" goto szukajpy
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
goto uv

:szukajpy
where py >nul 2>nul
if errorlevel 1 goto pobierzuv
py -3 -c "import sys; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 15))" >nul 2>nul
if errorlevel 1 goto pobierzuv
echo Instaluje biblioteki, to potrwa chwile...
if not exist "%PY%" py -3 -m venv .venv
"%PY%" -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto blad
goto zapisz

:pobierzuv
echo Instaluje uv (uruchamia Pythona i biblioteki)...
winget install --id astral-sh.uv -e --accept-source-agreements --accept-package-agreements
echo.
echo Zamknij to okno i uruchom start.bat jeszcze raz.
pause
exit /b 1

:uv
echo Instaluje biblioteki, to potrwa chwile...
if exist "%PY%" goto pakiety
uv venv --python 3.12 .venv
if errorlevel 1 goto blad
:pakiety
uv pip install --python "%PY%" -r requirements.txt
if errorlevel 1 goto blad

:zapisz
copy /y requirements.txt .venv\requirements.txt >nul

:uruchom
"%PY%" -m app %*
if not errorlevel 1 exit /b 0

:blad
echo.
echo Aplikacja zakonczyla sie bledem. Tresc bledu jest powyzej.
pause
exit /b 1
