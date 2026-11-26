@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY (where python >nul 2>nul && set PY=python)
if not defined PY (
  echo Python 3 не найден. Установите с python.org (галочка "Add to PATH" и tcl/tk^) и запустите снова.
  pause
  exit /b 1
)
%PY% -c "import paramiko" >nul 2>nul
if errorlevel 1 (
  echo Первый запуск: ставлю paramiko ^(SSH-библиотека^)...
  %PY% -m pip install --user paramiko
  if errorlevel 1 ( echo Не удалось поставить paramiko. Нужен интернет на этом ПК. & pause & exit /b 1 )
)
%PY% routerforge.py
if errorlevel 1 pause
