"""مساعد تقني — نقطة تشغيل التطبيق المكتبي.

يشغّل الخادم المحلي في الخلفية ويعرض الواجهة في نافذة تطبيق مستقلة (WebView2 على Windows).
إن تعذّرت النافذة لأي سبب تُفتح الواجهة في المتصفح الافتراضي.
التشغيل بوضع العرض: TaqniAssistant.exe --demo
"""
from __future__ import annotations

import socket
import sys
import threading
import time
import webbrowser

from werkzeug.serving import make_server

from app import DATA, DemoEngine, Engine, create_app, load_cfg

APP_NAME = "مساعد تقني"


def free_port(preferred: int) -> int:
    for port in (preferred, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("لا يوجد منفذ متاح")


def main():
    demo = "--demo" in sys.argv
    cfg = load_cfg()
    engine = (DemoEngine if demo else Engine)(cfg, DATA)
    app = create_app(engine, demo)
    port = free_port(int(cfg.get("port", 8765)))
    server = make_server("127.0.0.1", port, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/"

    try:
        import webview

        for key, val in (("ALLOW_DOWNLOADS", True), ("OPEN_EXTERNAL_LINKS_IN_BROWSER", True)):
            try:
                webview.settings[key] = val
            except Exception:
                pass
        webview.create_window(APP_NAME + (" — وضع العرض" if demo else ""), url,
                              width=1440, height=920, min_size=(1000, 680), text_select=True)
        webview.start(gui="edgechromium" if sys.platform.startswith("win") else None,
                      private_mode=False, storage_path=str(DATA / "webview"))
    except Exception as e:  # لا WebView2: نستعمل المتصفح الافتراضي
        print("WebView unavailable:", e)
        webbrowser.open(url)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
    finally:
        try:
            jid = engine.submit("shutdown")
            for _ in range(40):
                if engine.jobs[jid]["status"] in ("done", "error"):
                    break
                time.sleep(0.1)
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
