# -*- mode: python ; coding: utf-8 -*-
# يبني ملفًا تنفيذيًّا واحدًا بنافذة تطبيق (بلا نافذة سوداء)
from PyInstaller.utils.hooks import collect_all

datas = [("static", "static"), ("template-questions.docx", "."), ("assets/icon.png", "assets")]
binaries, hiddenimports = [], ["clr"]
for pkg in ("playwright", "webview"):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hiddenimports += h

a = Analysis(["desktop.py"], pathex=[], binaries=binaries, datas=datas, hiddenimports=hiddenimports,
             hookspath=[], runtime_hooks=[], excludes=["tkinter", "pkg_resources", "setuptools"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="TaqniAssistant", debug=False, strip=False,
          upx=False, console=False, icon="assets/icon.ico", version=None)
