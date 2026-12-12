"""مساعد تقني — أداة المدرب لمنصة تقني (tvtclms.edu.sa).

التشغيل:  python app.py           (الوضع الحقيقي)
          python app.py --demo    (وضع العرض دون اتصال بالمنصة)
تفتح الواجهة في متصفحك على http://127.0.0.1:8765 ولا تقبل اتصالًا من خارج جهازك.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_file, send_from_directory

from taqni.engine import DemoEngine, Engine
from taqni.word_parser import parse_docx, parse_text

FROZEN = getattr(sys, "frozen", False)
# RES: ملفات الواجهة والقالب (داخل التطبيق)، DATA: الإعدادات وجلسة المتصفح والملفات الناتجة
RES = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
DATA = (Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TaqniAssistant") if FROZEN else RES
DATA.mkdir(parents=True, exist_ok=True)
BASE = RES
DEFAULT_CFG = {
    "site": "https://tvtclms.edu.sa",
    "output_dir": "",
    "browser_channel": "",
    "login_timeout_s": 300,
    "port": 8765,
}


def load_cfg() -> dict:
    p = DATA / "config.json"
    cfg = dict(DEFAULT_CFG)
    if p.exists():
        cfg.update(json.loads(p.read_text(encoding="utf-8")))
    else:
        p.write_text(json.dumps(DEFAULT_CFG, ensure_ascii=False, indent=2), encoding="utf-8")
    cfg["browser_channel"] = cfg.get("browser_channel") or None
    return cfg


def create_app(engine: Engine, demo: bool) -> Flask:
    app = Flask(__name__, static_folder=str(BASE / "static"), static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = 60 * 1024 * 1024

    @app.after_request
    def no_cache(r):
        r.headers["Cache-Control"] = "no-store"
        return r

    @app.get("/")
    def index():
        return send_from_directory(BASE / "static", "index.html")

    @app.get("/api/state")
    def state():
        out_dir = engine.cfg.get("output_dir") or str(Path.home() / "Documents" / "مساعد تقني")
        return jsonify({**engine.state, "demo": demo, "courses": engine.courses, "site": engine.site, "output_dir": out_dir})

    @app.get("/api/events")
    def events():
        return jsonify(engine.events_after(int(request.args.get("after", 0))))

    @app.get("/api/job/<int:jid>")
    def job(jid):
        j = engine.jobs.get(jid)
        if not j:
            abort(404)
        return jsonify(j)

    @app.post("/api/connect")
    def connect():
        return jsonify({"job": engine.submit("connect")})

    @app.post("/api/courses")
    def courses():
        return jsonify({"job": engine.submit("courses")})

    @app.post("/api/sections")
    def sections():
        return jsonify({"job": engine.submit("sections", courseid=int(request.json["courseid"]))})

    @app.post("/api/parse")
    def parse():
        if "file" in request.files:
            f = request.files["file"]
            suffix = Path(f.filename or "x.docx").suffix.lower()
            if suffix not in (".docx",):
                return jsonify({"error": "يُقبل ملف Word بصيغة ‎.docx فقط. إن كان الملف ‎.doc فاحفظه من Word بصيغة ‎.docx"}), 400
            with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
                f.save(tmp.name)
            try:
                return jsonify(parse_docx(tmp.name))
            finally:
                os.unlink(tmp.name)
        text = (request.json or {}).get("text", "")
        return jsonify(parse_text(text))

    @app.get("/api/template")
    def template():
        return send_file(RES / "template-questions.docx", as_attachment=True, download_name="نموذج-الأسئلة.docx")

    @app.post("/api/quiz")
    def quiz():
        d = request.json
        bad = [i + 1 for i, q in enumerate(d["questions"]) if q.get("correct") is None and q.get("kind") != "essay"]
        if bad:
            return jsonify({"error": f"حدّد الإجابة الصحيحة للأسئلة: {', '.join(map(str, bad))}"}), 400
        return jsonify({"job": engine.submit("quiz", courseid=int(d["courseid"]), section=int(d["section"]),
                                             settings=d["settings"], questions=d["questions"])})

    @app.post("/api/visibility")
    def visibility():
        d = request.json
        return jsonify({"job": engine.submit("visibility", cmid=int(d["cmid"]), visible=bool(d["visible"]))})

    @app.post("/api/assignment")
    def assignment():
        d = json.loads(request.form["data"])
        files = [(f.filename, f.read()) for f in request.files.getlist("files") if f.filename]
        return jsonify({"job": engine.submit("assignment", courseid=int(d["courseid"]), section=int(d["section"]),
                                             settings=d["settings"], files=files)})

    @app.post("/api/resource")
    def resource():
        d = json.loads(request.form["data"])
        files = [(f.filename, f.read()) for f in request.files.getlist("files") if f.filename]
        if not files:
            return jsonify({"error": "اختر ملفًا واحدًا على الأقل"}), 400
        return jsonify({"job": engine.submit("resource", courseid=int(d["courseid"]), section=int(d["section"]),
                                             settings=d["settings"], files=files)})

    @app.post("/api/teams")
    def teams():
        d = request.json
        url = (d["settings"].get("url") or "").strip()
        if url and not url.startswith("https://teams.microsoft.com/"):
            return jsonify({"error": "رابط Teams يجب أن يبدأ بـ https://teams.microsoft.com/"}), 400
        return jsonify({"job": engine.submit("teams", courseid=int(d["courseid"]), section=int(d["section"]), settings=d["settings"])})

    @app.post("/api/grades")
    def grades():
        d = request.json
        return jsonify({"job": engine.submit("grades", courseids=[int(x) for x in d["courseids"]],
                                             names_only=bool(d.get("names_only")))})

    def _allowed(path: str) -> Path:
        p = Path(path).resolve()
        allowed = [Path(engine.cfg.get("output_dir") or (Path.home() / "Documents" / "مساعد تقني")).resolve(),
                   (DATA / "output").resolve()]
        if not any(str(p).startswith(str(a)) for a in allowed) or not p.exists():
            abort(403)
        return p

    @app.get("/api/download")
    def download():
        p = _allowed(request.args["path"])
        return send_file(p, as_attachment=True, download_name=p.name)

    @app.post("/api/reveal")
    def reveal():
        p = _allowed(request.json["path"])
        target = p.parent
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", str(p)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return jsonify({"ok": True})

    return app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="وضع العرض دون اتصال بالمنصة")
    ap.add_argument("--port", type=int)
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    cfg = load_cfg()
    port = a.port or int(cfg.get("port", 8765))
    engine = (DemoEngine if a.demo else Engine)(cfg, DATA)
    app = create_app(engine, a.demo)
    url = f"http://127.0.0.1:{port}"
    print(f"\n  مساعد تقني يعمل الآن على: {url}\n  لإيقافه أغلق هذه النافذة.\n")
    if not a.no_open:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
