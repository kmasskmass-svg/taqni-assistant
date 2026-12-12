"""المحرّك: خيط واحد يملك المتصفح وينفّذ المهام بالترتيب، ويسجّل كل خطوة."""
from __future__ import annotations

import itertools
import queue
import random
import re
import threading
import time
import traceback
from datetime import date, datetime
from pathlib import Path

from .excel_export import write_workbook
from .mobile_api import MobileAPI, MobileAPIError
from .xml_builder import build_xml


class Engine:
    def __init__(self, cfg: dict, base_dir: Path):
        self.cfg = cfg
        self.base_dir = base_dir
        self.site = cfg["site"].rstrip("/")
        self.api = MobileAPI(self.site)
        self.events: list[dict] = []
        self._seq = itertools.count(1)
        self._lock = threading.Lock()
        self.jobs: dict[int, dict] = {}
        self._jobseq = itertools.count(1)
        self.q: queue.Queue = queue.Queue()
        self.state = {"browser": False, "session": False, "token": False, "user": None, "busy": None}
        self.courses: list[dict] = []
        self.browser = None
        threading.Thread(target=self._loop, daemon=True).start()

    # ------------------------------------------------------------ logging
    def log(self, level: str, msg: str, job: int | None = None):
        with self._lock:
            self.events.append({"seq": next(self._seq), "t": datetime.now().strftime("%H:%M:%S"),
                                "level": level, "msg": msg, "job": job})
            self.events = self.events[-500:]

    def events_after(self, seq: int):
        with self._lock:
            return [e for e in self.events if e["seq"] > seq]

    # ------------------------------------------------------------ jobs
    def submit(self, kind: str, **args) -> int:
        jid = next(self._jobseq)
        self.jobs[jid] = {"id": jid, "kind": kind, "status": "queued", "result": None, "error": None}
        self.q.put((jid, kind, args))
        return jid

    def _loop(self):
        while True:
            jid, kind, args = self.q.get()
            job = self.jobs[jid]
            job["status"] = "running"
            self.state["busy"] = kind
            self._job = jid
            try:
                job["result"] = getattr(self, f"job_{kind}")(**args)
                job["status"] = "done"
            except Exception as e:  # يُعرض للمستخدم بلغة واضحة
                job["status"] = "error"
                job["error"] = str(e)
                if "جلسة الدخول" in str(e):
                    self.state["session"] = False
                    self.state["token"] = False
                self.log("error", str(e), jid)
                traceback.print_exc()
            finally:
                self.state["busy"] = None

    def _l(self, level, msg):
        self.log(level, msg, getattr(self, "_job", None))

    # ------------------------------------------------------------ browser helpers
    def _browser(self):
        from .browser import TaqniBrowser
        if self.browser is None:
            self.browser = TaqniBrowser(self.site, self.base_dir / "profile", self._l, self.cfg.get("browser_channel"))
        self.browser.start()
        self.state["browser"] = True
        return self.browser

    # ------------------------------------------------------------ job: connect
    def job_connect(self):
        b = self._browser()
        self._l("step", "التحقق من جلسة الدخول")
        b.login(timeout_s=int(self.cfg.get("login_timeout_s", 300)))
        self.state["session"] = True
        self._l("step", "تفعيل القراءة السريعة للدرجات (واجهة داخلية في المنصة، لا علاقة لها بجوالك)")
        try:
            if b.mobile_token(self.api):
                self.state["token"] = True
                self.state["user"] = self.api.fullname
                self._l("ok", f"القراءة السريعة مفعّلة باسم: {self.api.fullname}")
            else:
                self._l("info", "القراءة السريعة غير متاحة الآن؛ ستُقرأ الدرجات من صفحة التقديرات، والنتيجة نفسها")
        except Exception as e:
            self._l("info", f"القراءة السريعة غير متاحة ({e})؛ ستُقرأ الدرجات من صفحة التقديرات")
        return self.job_courses()

    def job_courses(self):
        self._l("step", "قراءة قائمة المقررات")
        try:
            cs = self.api.courses() if self.state["token"] else self._browser().courses()
        except MobileAPIError:
            cs = self._browser().courses()
        out = []
        for c in cs:
            m = re.match(r"^(.*?)\s*\(([^)]*)\)\s*-\s*(\d+)\s*$", c["fullname"])
            out.append({**c, "subject": (m.group(1) if m else c["fullname"]).strip(),
                        "mode": m.group(2) if m else "", "section": m.group(3) if m else c.get("shortname", "")})
        out.sort(key=lambda c: (c["subject"], str(c["section"])))
        self.courses = out
        self._l("ok", f"عدد الشعب: {len(out)}")
        return out

    def job_sections(self, courseid: int):
        return self._browser().sections(courseid)

    def job_shutdown(self):
        if self.browser:
            self.browser.stop()
        return True

    # ------------------------------------------------------------ job: quiz
    def job_quiz(self, courseid: int, section: int, settings: dict, questions: list[dict]):
        b = self._browser()
        name = settings["name"]
        total_marks = sum((q.get("mark") or settings.get("mark", 1)) for q in questions)
        xml = build_xml(questions, default_mark=float(settings.get("mark", 1)),
                        shuffle_answers=bool(settings.get("shuffle_answers", True)))
        self._l("step", f"١ من ٦ — إنشاء سجل الاختبار «{name}» (مخفي)")
        cmid = b.create_quiz(courseid, section, {
            "name": name, "intro": settings.get("intro", ""),
            "open": _dt(settings["open"]), "close": _dt(settings["close"]),
            "minutes": int(settings.get("minutes") or 0), "attempts": int(settings.get("attempts", 1)),
            "grademethod": settings.get("grademethod", "1"),
            "gradepass": settings.get("gradepass") or "",
            "shuffle_answers": bool(settings.get("shuffle_answers", True)), "seb": bool(settings.get("seb"))})
        self._l("ok", f"أُنشئ الاختبار (رقم {cmid})")
        self._l("step", f"٢ من ٦ — استيراد {len(questions)} سؤالًا إلى بنك الأسئلة")
        n, category = b.import_xml(cmid, xml, name)
        self._l("ok", f"استوردت المنصة {n} سؤالًا")
        self._l("step", "٣ من ٦ — إضافة الأسئلة إلى الاختبار")
        slots = b.add_bank_questions(cmid, name, category)
        if slots != len(questions):
            self._l("warn", f"في الاختبار {slots} سؤالًا والمتوقع {len(questions)}")
        self._l("step", f"٤ من ٦ — ضبط الدرجة النهائية على {settings['max_grade']}")
        b.set_max_grade(cmid, float(settings["max_grade"]))
        if settings.get("shuffle_questions"):
            self._l("step", "٥ من ٦ — تفعيل خلط ترتيب الأسئلة")
            b.set_shuffle_questions(cmid, True)
        else:
            self._l("step", "٥ من ٦ — ترتيب الأسئلة ثابت")
        self._l("step", "٦ من ٦ — التحقق من الإعدادات كما حفظتها المنصة")
        v = b.verify_quiz(cmid)
        v["cmid"] = cmid
        v["expected_sum"] = total_marks
        self._l("ok", "اكتمل الاختبار، وهو مخفي عن المتدربين حتى تضغط «إظهار للمتدربين»")
        return v

    def job_visibility(self, cmid: int, visible: bool):
        self._browser().set_visible(cmid, visible)
        self._l("ok", "أصبح النشاط ظاهرًا للمتدربين" if visible else "أصبح النشاط مخفيًّا")
        return {"cmid": cmid, "visible": visible}

    # ------------------------------------------------------------ job: assignment
    def job_assignment(self, courseid: int, section: int, settings: dict, files: list[tuple[str, bytes]]):
        b = self._browser()
        self._l("step", f"إنشاء الواجب «{settings['name']}»" + (" (مخفي)" if not settings.get("visible") else ""))
        cmid = b.create_assignment(courseid, section, {
            "name": settings["name"], "intro": settings.get("intro", ""), "instructions": settings.get("instructions", ""),
            "open": _dt(settings.get("open")), "due": _dt(settings.get("due")), "cutoff": _dt(settings.get("cutoff")),
            "allow_file": bool(settings.get("allow_file", True)), "allow_text": bool(settings.get("allow_text")),
            "max_files": int(settings.get("max_files") or 1), "max_attempts": int(settings.get("max_attempts") or 1),
            "max_grade": float(settings.get("max_grade") or 10), "gradepass": settings.get("gradepass") or "",
            "visible": bool(settings.get("visible"))}, files)
        self._l("ok", f"أُنشئ الواجب (رقم {cmid})")
        self._l("step", "التحقق من الإعدادات كما حفظتها المنصة")
        v = b.verify_assignment(cmid)
        v["cmid"] = cmid
        return v

    # ------------------------------------------------------------ job: files
    def job_resource(self, courseid: int, section: int, settings: dict, files: list[tuple[str, bytes]]):
        b = self._browser()
        out = []
        single = len(files) == 1
        for fname, data in files:
            stem = fname.rsplit(".", 1)[0]
            name = (settings.get("name") or stem) if single else stem
            self._l("step", f"رفع الملف «{fname}» باسم «{name}»" + ("" if settings.get("visible") else " (مخفي)"))
            r = b.create_resource(courseid, section, name, settings.get("intro", ""), fname, data, bool(settings.get("visible")))
            self._l("ok", f"رُفع «{name}»")
            out.append(r)
        return {"items": out}

    # ------------------------------------------------------------ job: teams
    def job_teams(self, courseid: int, section: int, settings: dict):
        b = self._browser()
        self._l("step", f"إنشاء فصل افتراضي «{settings['name']}» في Teams")
        r = b.create_teams(courseid, section, settings["name"], settings.get("intro", ""),
                           (settings.get("url") or "").strip() or None, bool(settings.get("visible")))
        self._l("ok", "أُنشئ الفصل الافتراضي، ورابطه جاهز للنسخ")
        return r

    # ------------------------------------------------------------ job: grades
    def job_grades(self, courseids: list[int], names_only: bool = False):
        out_dir = Path(self.cfg.get("output_dir") or (Path.home() / "Documents" / "مساعد تقني"))
        out_dir.mkdir(parents=True, exist_ok=True)
        sheets = []
        by_id = {c["id"]: c for c in self.courses}
        for cid in courseids:
            c = by_id.get(cid, {"fullname": str(cid), "subject": str(cid), "section": str(cid)})
            self._l("step", f"قراءة {'أسماء' if names_only else 'درجات'} {c['subject']} — شعبة {c['section']}")
            data = None
            if self.state["token"]:
                try:
                    if names_only:
                        people = self.api.participants(cid)
                        data = {"items": [], "total_max": None,
                                "rows": [{"fullname": p["fullname"], "idnumber": p["idnumber"], "grades": [], "total": None} for p in people]}
                    else:
                        data = self.api.grades(cid)
                        people = {p["id"]: p for p in self.api.participants(cid)}
                        data["rows"] = [r for r in data["rows"] if not people or r["userid"] in people]
                        for r in data["rows"]:
                            if not r["idnumber"] and r["userid"] in people:
                                r["idnumber"] = people[r["userid"]]["idnumber"]
                except MobileAPIError as e:
                    self._l("info", f"القراءة السريعة لم تُجب ({e})؛ أقرأ من صفحة التقديرات")
            if data is None:
                data = self._browser().grades_from_page(cid)
            self._l("ok", f"{len(data['rows'])} متدربًا" + ("" if names_only else f"، {len(data['items'])} نشاطًا مقيّمًا"))
            sheets.append({"title": f"{c['section']} {c['subject']}"[:31], "course": c["fullname"], **data})
        stamp = date.today().isoformat()
        label = "أسماء" if names_only else "درجات"
        fname = f"{label} - {sheets[0]['course'] if len(sheets) == 1 else 'عدة شعب'} - {stamp}.xlsx"
        fname = re.sub(r"[^\w\s\-.()]", " ", fname).replace("  ", " ")
        path = out_dir / fname
        write_workbook(str(path), sheets)
        self._l("ok", f"حُفظ الملف: {path}")
        return {"path": str(path), "sheets": len(sheets), "rows": sum(len(s["rows"]) for s in sheets)}


def _dt(s):
    """'2026-12-11T14:30' → [day, month, year, hour, minute]"""
    if not s:
        return None
    d = datetime.fromisoformat(s)
    return [d.day, d.month, d.year, d.hour, d.minute]


# ====================================================================== demo
class DemoEngine(Engine):
    """وضع العرض: يحاكي المنصة دون اتصال، لتجربة الواجهة."""

    def __init__(self, cfg, base_dir):
        cfg = {**cfg, "output_dir": str(base_dir / "output")}
        super().__init__(cfg, base_dir)

    def _browser(self):
        self.state["browser"] = True
        return None

    def _sleep(self, a=0.4, b=0.9):
        time.sleep(random.uniform(a, b))

    def job_connect(self):
        self._l("step", "التحقق من جلسة الدخول")
        self._sleep()
        self.state["browser"] = True
        self.state["session"] = True
        self._l("ok", "تم تسجيل الدخول (وضع العرض)")
        self._l("step", "تفعيل القراءة السريعة للدرجات (واجهة داخلية في المنصة، لا علاقة لها بجوالك)")
        self._sleep()
        self.state["token"] = True
        self.state["user"] = "مدرب تجريبي"
        return self.job_courses()

    def job_courses(self):
        raw = [("أساسيات ريادة الأعمال", "10553"), ("أساسيات ريادة الأعمال", "10554"), ("أساسيات ريادة الأعمال", "61157"),
               ("محاسبة الزكاة والدخل", "11293"), ("محاسبة تكاليف", "11266"), ("محاسبة تكاليف", "11283"),
               ("محاسبة تكاليف", "60313"), ("محاسبة تكاليف", "60330"), ("محاسبة تكاليف", "69188")]
        self.courses = [{"id": 1000 + i, "fullname": f"{s}(نظري صباحي منتظم)-{n}", "subject": s, "mode": "نظري صباحي منتظم",
                         "section": n, "shortname": n} for i, (s, n) in enumerate(raw)]
        self._l("ok", f"عدد الشعب: {len(self.courses)}")
        return self.courses

    def job_quiz(self, courseid, section, settings, questions):
        build_xml(questions, default_mark=float(settings.get("mark", 1)))
        steps = [f"١ من ٦ — إنشاء سجل الاختبار «{settings['name']}» (مخفي)", f"٢ من ٦ — استيراد {len(questions)} سؤالًا إلى بنك الأسئلة",
                 "٣ من ٦ — إضافة الأسئلة إلى الاختبار", f"٤ من ٦ — ضبط الدرجة النهائية على {settings['max_grade']}",
                 "٥ من ٦ — تفعيل خلط ترتيب الأسئلة", "٦ من ٦ — التحقق من الإعدادات كما حفظتها المنصة"]
        for s in steps:
            self._l("step", s)
            self._sleep()
        self._l("ok", "اكتمل الاختبار، وهو مخفي عن المتدربين حتى تضغط «إظهار للمتدربين»")
        o, c = settings["open"].replace("T", " "), settings["close"].replace("T", " ")
        return {"cmid": 999, "questions": len(questions), "maxgrade": f"{float(settings['max_grade']):.2f}",
                "sumgrades": f"{sum(q.get('mark') or settings.get('mark', 1) for q in questions):.2f}",
                "shuffle_questions": bool(settings.get("shuffle_questions")), "name": settings["name"], "open": o, "close": c,
                "minutes": int(settings.get("minutes") or 0), "attempts": str(settings.get("attempts", 1)),
                "gradepass": settings.get("gradepass") or "0.00", "shuffle_answers": bool(settings.get("shuffle_answers")),
                "seb": bool(settings.get("seb")), "visible": "0", "url": "#"}

    def job_visibility(self, cmid, visible):
        self._sleep()
        self._l("ok", "أصبح النشاط ظاهرًا للمتدربين" if visible else "أصبح النشاط مخفيًّا")
        return {"cmid": cmid, "visible": visible}

    def job_assignment(self, courseid, section, settings, files):
        self._l("step", f"إنشاء الواجب «{settings['name']}»")
        self._sleep()
        if files:
            self._l("info", "رُفعت المرفقات: " + "، ".join(n for n, _ in files))
        self._l("step", "التحقق من الإعدادات كما حفظتها المنصة")
        self._sleep()
        return {"cmid": 998, "name": settings["name"], "open": settings.get("open"), "due": settings.get("due"),
                "cutoff": settings.get("cutoff"), "max_grade": settings.get("max_grade"), "gradepass": settings.get("gradepass"),
                "file": settings.get("allow_file"), "text": settings.get("allow_text"), "visible": "1" if settings.get("visible") else "0", "url": "#"}

    def job_resource(self, courseid, section, settings, files):
        out = []
        for fname, _ in files:
            self._l("step", f"رفع الملف «{fname}»")
            self._sleep()
            out.append({"cmid": 997, "name": settings.get("name") if len(files) == 1 and settings.get("name") else fname.rsplit(".", 1)[0],
                        "file": fname, "visible": bool(settings.get("visible")), "url": "#"})
            self._l("ok", "رُفع الملف")
        return {"items": out}

    def job_teams(self, courseid, section, settings):
        self._l("step", f"إنشاء فصل افتراضي «{settings['name']}» في Teams")
        self._sleep(1, 1.5)
        return {"cmid": 996, "name": settings["name"], "visible": bool(settings.get("visible")), "url": "#",
                "link": settings.get("url") or "https://teams.microsoft.com/l/meetup-join/19%3ameeting_DEMO%40thread.v2/0"}

    def job_sections(self, courseid: int):
        self._sleep(0.2, 0.4)
        data = [("الصفحة الرئيسية", ["forum", "msteams"], ["الإعلانات"]), ("للتواصل", ["forum"], ["حلقة نقاش"]),
                ("الفصول الافتراضية", ["msteams"], ["محاضرة التكاليف الساعة 10:30"]), ("توصيف المقرر", ["resource"], ["توصيف المقرر"]),
                ("ملف المقرر", ["resource"], ["ملف المقرر"]), ("الحقيبة التدريبية", ["resource"], ["الحقيبة التدريبية"]),
                ("الواجبات", ["quiz", "quiz"], ["الواجب الأول", "الواجب الثاني"]), ("الاختبارات", ["quiz"], ["الاختبار النهائي"]),
                ("أسئلة مراجعة للاختبار الأول", ["quiz"], ["مراجعة عامة"]), ("المصادر الإثرائية", [], [])]
        return [{"num": i, "name": n, "mods": m, "items": it} for i, (n, m, it) in enumerate(data)]

    def job_grades(self, courseids, names_only=False):
        first = ["عبدالله", "محمد", "فيصل", "سعود", "تركي", "خالد", "نايف", "ماجد", "بندر", "سلطان", "راشد", "يزيد"]
        last = ["العتيبي", "القحطاني", "الشهري", "الغامدي", "الزهراني", "الدوسري", "الحربي", "المطيري"]
        out_dir = Path(self.cfg.get("output_dir") or (self.base_dir / "output"))
        out_dir.mkdir(parents=True, exist_ok=True)
        sheets = []
        by_id = {c["id"]: c for c in self.courses}
        rnd = random.Random(7)
        for cid in courseids:
            c = by_id[cid]
            self._l("step", f"قراءة {'أسماء' if names_only else 'درجات'} {c['subject']} — شعبة {c['section']}")
            self._sleep()
            items = [] if names_only else [{"name": "الواجب الأول", "max": 10}, {"name": "الواجب الثاني", "max": 10},
                                           {"name": "اختبار قصير 1", "max": 10}, {"name": "الاختبار النهائي", "max": 50}]
            rows = []
            for k in range(rnd.randint(18, 28)):
                g = [round(rnd.uniform(0.5, 1) * it["max"], 1) for it in items]
                rows.append({"fullname": f"{rnd.choice(first)} {rnd.choice(first)} {rnd.choice(last)}",
                             "idnumber": f"44{rnd.randint(1000000, 9999999)}", "grades": g,
                             "total": round(sum(g), 1) if g else None})
            rows.sort(key=lambda r: r["fullname"])
            sheets.append({"title": f"{c['section']} {c['subject']}"[:31], "course": c["fullname"], "items": items,
                           "total_max": None if names_only else 80, "rows": rows})
            self._l("ok", f"{len(rows)} متدربًا")
        path = out_dir / f"{'أسماء' if names_only else 'درجات'} - عرض تجريبي - {date.today().isoformat()}.xlsx"
        write_workbook(str(path), sheets)
        self._l("ok", f"حُفظ الملف: {path}")
        return {"path": str(path), "sheets": len(sheets), "rows": sum(len(s["rows"]) for s in sheets)}
