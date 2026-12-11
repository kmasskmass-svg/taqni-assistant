@echo off
chcp 65001 >nul
title مساعد تقني
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo.
  echo  لم يُعثر على Python في جهازك.
  echo  ثبّته من python.org وفعّل خيار Add python.exe to PATH ثم شغّل هذا الملف من جديد.
  echo.
  start https://www.python.org/downloads/
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo  التجهيز لأول مرة، قد يستغرق دقيقة أو دقيقتين...
  %PY% -m venv .venv || (echo  تعذّر إنشاء البيئة. & pause & exit /b 1)
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || (echo  تعذّر تثبيت المكتبات. تأكد من اتصال الإنترنت. & pause & exit /b 1)

".venv\Scripts\python.exe" app.py %*
pause
