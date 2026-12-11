#!/bin/bash
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null 2>&1; then
  echo "لم يُعثر على Python 3. ثبّته من python.org ثم شغّل هذا الملف من جديد."
  open "https://www.python.org/downloads/"
  read -n 1 -s -r -p "اضغط أي زر للإغلاق"; exit 1
fi
if [ ! -x ".venv/bin/python" ]; then
  echo "التجهيز لأول مرة، قد يستغرق دقيقة أو دقيقتين..."
  python3 -m venv .venv || { echo "تعذّر إنشاء البيئة"; exit 1; }
fi
.venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt || { echo "تعذّر تثبيت المكتبات. تأكد من اتصال الإنترنت."; exit 1; }
if [ ! -d "/Applications/Google Chrome.app" ] && [ ! -d "/Applications/Microsoft Edge.app" ] && [ ! -f ".chromium-ok" ]; then
  echo "تنزيل متصفح للأداة (مرة واحدة)..."
  .venv/bin/python -m playwright install chromium && touch .chromium-ok
fi
.venv/bin/python app.py "$@"
