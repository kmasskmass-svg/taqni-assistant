"""العمل على منصة تقني عبر متصفح حقيقي (Playwright).

كل الخطوات هنا مأخوذة من تجربة فعلية ناجحة على المنصة (11-12-2026):
إنشاء الاختبار من نموذج modedit، استيراد Moodle XML عبر منطقة المسودة،
إضافة الأسئلة من بنك الأسئلة، ضبط الدرجة الإجمالية والخلط، ثم التحقق.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Callable

from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

from .mobile_api import MobileAPI

Log = Callable[[str, str], None]  # (level, message)


class PlatformError(Exception):
    pass


class TaqniBrowser:
    def __init__(self, site: str, profile_dir: Path, log: Log, channel: str | None = None):
        self.site = site.rstrip("/")
        self.profile_dir = Path(profile_dir)
        self.log = log
        self.channel = channel
        self._pw = None
        self.ctx = None
        self.page = None

    # ================================================================ lifecycle
    def start(self):
        if self.ctx:
            return
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        last_err = None
        channels = [self.channel] if self.channel else ["msedge", "chrome", None]
        for ch in channels:
            try:
                kw = dict(user_data_dir=str(self.profile_dir), headless=False, locale="ar-SA",
                          viewport=None, args=["--start-maximized"], accept_downloads=True)
                if ch:
                    kw["channel"] = ch
                self.ctx = self._pw.chromium.launch_persistent_context(**kw)
                self.log("info", f"فُتح المتصفح ({ch or 'Chromium'})")
                break
            except Exception as e:  # المتصفح غير مثبت: جرّب التالي
                last_err = e
        if not self.ctx:
            # لا Edge ولا Chrome: ننزّل Chromium الخاص بالأداة مرة واحدة ثم نعيد المحاولة
            import subprocess
            import sys
            self.log("info", "لم يُعثر على Edge أو Chrome؛ أنزّل متصفحًا للأداة (مرة واحدة)…")
            subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=False)
            try:
                self.ctx = self._pw.chromium.launch_persistent_context(
                    user_data_dir=str(self.profile_dir), headless=False, locale="ar-SA", viewport=None,
                    args=["--start-maximized"], accept_downloads=True)
            except Exception as e:
                raise PlatformError(f"تعذّر فتح المتصفح: {e or last_err}")
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.page.set_default_timeout(45_000)

    def stop(self):
        try:
            if self.ctx:
                self.ctx.close()
        finally:
            if self._pw:
                self._pw.stop()
            self.ctx = self.page = self._pw = None

    def alive(self) -> bool:
        try:
            return bool(self.page) and not self.page.is_closed()
        except Exception:
            return False

    def _ensure_page(self):
        if not self.alive():
            self.stop()
            self.start()

    def _settle(self, timeout_ms: int = 20000):
        """ينتظر حتى تهدأ الصفحة. المنصة قد تحوّل تلقائيًّا إلى صفحة Microsoft ثم تعود (الدخول الموحد الصامت)."""
        deadline = time.time() + timeout_ms / 1000
        while time.time() < deadline:
            try:
                self.page.wait_for_load_state("networkidle", timeout=4000)
            except Exception:
                pass
            if "login.microsoftonline.com" not in self.page.url:
                return
            time.sleep(0.8)

    def _logged_in_here(self) -> bool:
        """هل الصفحة الحالية لمستخدم مسجّل؟ (Moodle يضع الصنف notloggedin لغير المسجّلين)"""
        if not self.page.url.startswith(self.site):
            return False
        try:
            # قالب المنصة (learn) يعرض الصفحات للزائر دون الصنف notloggedin، لكن بزر «تسجيل الدخول»
            return bool(self.js("""() => !!window.M && !document.body.classList.contains('notloggedin')
                && !document.querySelector('a[href*="/login/index.php"], .learn-navbar__btn--guest-login')"""))
        except Exception:
            return False

    def goto(self, path: str):
        self._ensure_page()
        url = path if path.startswith("http") else f"{self.site}/{path.lstrip('/')}"
        try:
            self.page.goto(url, wait_until="domcontentloaded")
        except Exception as e:
            if "interrupted by another navigation" not in str(e):
                raise
        self._settle()
        self._check_session()

    def _check_session(self):
        u = self.page.url
        if ("login.microsoftonline.com" in u or "/login/index.php" in u or "/auth/saml2/" in u
                or not self._logged_in_here()):
            raise PlatformError("جلسة الدخول غير قائمة. اضغط «اتصال بالمنصة» وسجّل الدخول في نافذة المتصفح.")

    def js(self, code: str, arg=None):
        return self.page.evaluate(code, arg)

    # ================================================================ login
    def is_logged_in(self) -> bool:
        self._ensure_page()
        try:
            self.page.goto(f"{self.site}/my/courses.php", wait_until="domcontentloaded")
        except Exception as e:
            if "interrupted by another navigation" not in str(e):
                raise
        self._settle()
        return self._logged_in_here()

    def login(self, timeout_s: int = 300):
        if self.is_logged_in():
            self.log("ok", "الجلسة قائمة، لا حاجة لتسجيل الدخول")
            return
        try:
            self.page.goto(f"{self.site}/auth/saml2/login.php", wait_until="domcontentloaded")
        except Exception as e:
            if "interrupted by another navigation" not in str(e):
                raise
        self.page.bring_to_front()
        self.log("wait", "سجّل الدخول بنفسك في نافذة المتصفح التي فُتحت (البريد ثم كلمة المرور ثم الرمز)")
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            time.sleep(1.5)
            try:
                if self.page.url.startswith(self.site) and "/auth/saml2/" not in self.page.url:
                    self._settle(8000)
                    if self._logged_in_here():
                        self.log("ok", "تم تسجيل الدخول")
                        return
            except Exception:
                pass
        raise PlatformError("لم يكتمل تسجيل الدخول خلال المهلة. اضغط «اتصال بالمنصة» للمحاولة مرة أخرى.")

    def mobile_token(self, api: MobileAPI) -> bool:
        """يحصل على رمز خدمة الجوال من الجلسة الحالية. يعيد True عند النجاح."""
        url = api.launch_url()
        for _ in range(6):
            resp = self.ctx.request.get(url, max_redirects=0, fail_on_status_code=False)
            loc = resp.headers.get("location", "")
            body = ""
            try:
                body = resp.text()
            except Exception:
                pass
            token = api.token_from_redirect(loc) or api.token_from_redirect(body)
            if token:
                api.set_token(token)
                return True
            if loc and loc.startswith("http"):
                url = loc
                continue
            self.log("info", f"القراءة السريعة: ردّت المنصة بالحالة {resp.status}")
            break
        return False

    # ================================================================ courses
    def courses(self) -> list[dict]:
        """قائمة المقررات من جلسة المتصفح (بديل إن تعذّرت خدمة الجوال)."""
        self.goto("my/courses.php")
        res = self.js("""async () => {
            const r = await fetch(M.cfg.wwwroot + '/lib/ajax/service.php?sesskey=' + M.cfg.sesskey, {
              method: 'POST', headers: {'Content-Type': 'application/json'},
              body: JSON.stringify([{index: 0, methodname: 'core_course_get_enrolled_courses_by_timeline_classification',
                     args: {offset: 0, limit: 0, classification: 'all', sort: 'fullname'}}])});
            const j = await r.json();
            if (j[0].error) throw new Error(j[0].exception.message);
            return j[0].data.courses.map(c => ({id: c.id, fullname: c.fullname, shortname: c.shortname, category: c.coursecategory}));
        }""")
        if not res:
            raise PlatformError("لم تُرجع المنصة أي مقرر. تأكد أن نافذة المتصفح على صفحة «My courses» وأنك مسجّل الدخول، ثم اضغط «تحديث المقررات».")
        return res

    def sections(self, courseid: int) -> list[dict]:
        self.goto(f"course/view.php?id={courseid}")
        return self.js("""() => [...document.querySelectorAll('li.section[id^="section-"], li[data-for="section"][id^="section-"]')]
            .map(s => ({num: Number(s.dataset.number ?? s.id.replace('section-', '')),
                        name: (s.querySelector('.sectionname, h3') || {}).textContent?.trim() || ('القسم ' + s.id.replace('section-','')),
                        mods: [...s.querySelectorAll('li.activity')].map(li => (li.className.match(/modtype_(\\w+)/) || [])[1]).filter(Boolean),
                        items: [...s.querySelectorAll('li.activity')].map(li => { const e = (li.querySelector('.instancename') || li.querySelector('.activityname'))?.cloneNode(true); if (!e) return ''; e.querySelectorAll('.accesshide').forEach(x => x.remove()); return e.textContent.trim(); }).filter(Boolean).slice(0, 6)}))
            .filter((v, i, a) => a.findIndex(x => x.num === v.num) === i)""")

    # ================================================================ quiz
    def create_quiz(self, courseid: int, section: int, o: dict) -> int:
        self.goto(f"course/modedit.php?add=quiz&course={courseid}&section={section}&return=0")
        o2 = dict(o)
        problems = self.js("""(o) => {
          const f = document.querySelector('form.mform');
          const pickEl = (e) => { if (!e || e.tagName) return e;  /* RadioNodeList: حقل مخفي + خانة اختيار بالاسم نفسه */
            const list = [...e]; return list.find(x => x.type === 'checkbox') || list.find(x => x.type !== 'hidden') || list.at(-1); };
          const set = (n, v) => { const raw = f.elements[n]; if (!raw) return n;
            if (!raw.tagName && [...raw].some(x => x.type === 'radio')) { [...raw].forEach(x => { if (x.value === String(v)) { x.checked = true; x.dispatchEvent(new Event('change', {bubbles: true})); } }); return null; }
            const e = pickEl(raw);
            if (e.type === 'checkbox') e.checked = !!v; else e.value = String(v);
            e.dispatchEvent(new Event('change', {bubbles: true})); return null; };
          const dt = (p, d) => ['day','month','year','hour','minute'].map((k, i) => set(`${p}[${k}]`, d[i])).filter(Boolean);
          const miss = [];
          const add = (x) => { if (x) miss.push(...[].concat(x)); };
          add(set('name', o.name));
          if (o.intro) { const ta = f.elements['introeditor[text]']; if (ta) { ta.value = '<p dir="rtl">' + o.intro + '</p>';
              if (window.tinymce && tinymce.get(ta.id)) tinymce.get(ta.id).setContent(ta.value); const ed = document.getElementById(ta.id + 'editable'); if (ed) ed.innerHTML = ta.value; } }
          add(set('timeopen[enabled]', true)); add(dt('timeopen', o.open));
          add(set('timeclose[enabled]', true)); add(dt('timeclose', o.close));
          if (o.minutes) { add(set('timelimit[enabled]', true)); add(set('timelimit[number]', o.minutes)); add(set('timelimit[timeunit]', 60)); }
          add(set('attempts', o.attempts));
          if (o.attempts !== 1 && o.grademethod) add(set('grademethod', o.grademethod));
          add(set('gradepass', o.gradepass ?? ''));
          add(set('shuffleanswers', o.shuffle_answers ? 1 : 0));
          add(set('seb_requiresafeexambrowser', o.seb ? 1 : 0));
          if (o.seb) add(set('seb_showsebdownloadlink', 1));
          add(set('visible', 0));
          return miss;
        }""", o2)
        if problems:
            self.log("warn", "حقول لم تُوجد في النموذج: " + "، ".join(problems))
        self.page.click("#id_submitbutton")
        self.page.wait_for_load_state("domcontentloaded")
        m = re.search(r"[?&](?:id|cmid)=(\d+)", self.page.url)
        if not m or "modedit.php" in self.page.url:
            err = self.js("() => [...document.querySelectorAll('.invalid-feedback, .error')].map(e=>e.textContent.trim()).filter(Boolean).join(' | ')")
            raise PlatformError(f"لم يُحفظ الاختبار. {err}")
        return int(m.group(1))

    def import_xml(self, cmid: int, xml: str, quiz_name: str) -> tuple[int, str]:
        """يرفع ملف الأسئلة ويستوردها؛ يعيد (عدد الأسئلة، قيمة الصنف)."""
        self.goto(f"question/bank/importquestions/import.php?cmid={cmid}")
        info = self.js("""async ({xml, quizName}) => {
          const f = document.querySelector('form.mform');
          const html = document.documentElement.innerHTML;
          const repo = (html.match(/"id":"?(\\d+)"?,"name":"[^"]*","type":"upload"/) || [])[1];
          const ctx = (html.match(/"contextid":(\\d+)/) || html.match(/"context":\\{"id":(\\d+)/) || [])[1];
          const itemid = f.elements['newfile'].value;
          const fd = new FormData();
          fd.append('repo_upload_file', new Blob([xml], {type: 'text/xml'}), 'questions.xml');
          fd.append('sesskey', M.cfg.sesskey); fd.append('repo_id', repo); fd.append('itemid', itemid);
          fd.append('savepath', '/'); fd.append('title', 'questions.xml'); fd.append('author', '');
          if (ctx) fd.append('ctx_id', ctx);
          const r = await fetch(M.cfg.wwwroot + '/repository/repository_ajax.php?action=upload', {method: 'POST', body: fd});
          const up = await r.json();
          f.querySelector('input[name=format][value=xml]').click();
          const sel = f.elements['category'];
          const opts = [...sel.options];
          const pick = opts.find(o => o.text.includes(quizName.slice(0, 25)) && /Default for|الافتراضي/.test(o.text))
                    || opts.find(o => o.text.includes(quizName.slice(0, 25)));
          if (pick) sel.value = pick.value;
          return {upload: up.error || up.file || JSON.stringify(up).slice(0, 200), category: pick ? pick.text : null, value: pick ? pick.value : null};
        }""", {"xml": xml, "quizName": quiz_name})
        if not info.get("category"):
            raise PlatformError("لم يُعثر على صنف أسئلة الاختبار في صفحة الاستيراد.")
        if info.get("upload") != "questions.xml":
            raise PlatformError(f"فشل رفع ملف الأسئلة: {info.get('upload')}")
        self.log("info", f"رُفع ملف الأسئلة، والصنف: {info['category']}")
        self.page.click("#id_submitbutton")
        self.page.wait_for_load_state("domcontentloaded")
        text = self.page.inner_text("body")
        m = re.search(r"(?:Importing|استيراد)\s+(\d+)", text)
        if not m:
            raise PlatformError("لم تؤكد المنصة استيراد الأسئلة: " + text[:300])
        return int(m.group(1)), info["value"]

    def _slots(self, cmid: int) -> int:
        self.goto(f"mod/quiz/edit.php?cmid={cmid}")
        return self.page.locator("li.slot").count()

    def add_bank_questions(self, cmid: int, quiz_name: str, category: str | None = None) -> int:
        """يضيف كل أسئلة صنف الاختبار إلى الاختبار.
        الطريقة الأولى: نفس الطلب الذي ترسله نافذة «from question bank» (add=1 مع أرقام الأسئلة).
        الطريقة الثانية (احتياط): النقر في نافذة الحوار نفسها."""
        before = self._slots(cmid)
        if category:
            res = self.js("""async ({cmid, cat}) => {
              const g = async u => new DOMParser().parseFromString(await (await fetch(M.cfg.wwwroot + u)).text(), 'text/html');
              const d = await g(`/question/edit.php?cmid=${cmid}&cat=${encodeURIComponent(cat)}&qperpage=1000`);
              const ids = [...new Set([...d.querySelectorAll('input[type=checkbox]')].map(i => i.name).filter(n => /^q\\d+$/.test(n)))];
              if (!ids.length) return {ids: 0};
              const fd = new URLSearchParams({cmid, sesskey: M.cfg.sesskey, add: '1', addonpage: '0'});
              ids.forEach(n => fd.append(n, '1'));
              const r = await fetch(M.cfg.wwwroot + '/mod/quiz/edit.php?cmid=' + cmid, {method: 'POST', body: fd});
              return {ids: ids.length, status: r.status};
            }""", {"cmid": cmid, "cat": category})
            slots = self._slots(cmid)
            self.log("info", f"وُجد {res.get('ids', 0)} سؤالًا في صنف الاختبار، وأصبح في الاختبار {slots}")
            if slots > before:
                return slots
            self.log("warn", "لم تنجح الإضافة المباشرة؛ أجرّب عبر نافذة بنك الأسئلة")
        return self._add_via_modal(cmid, quiz_name)

    def _add_via_modal(self, cmid: int, quiz_name: str) -> int:
        p = self.page
        self.goto(f"mod/quiz/edit.php?cmid={cmid}")
        p.get_by_role("button", name=re.compile(r"^\s*(Add|إضافة|أضف)\s*$")).first.click()
        p.get_by_text(re.compile(r"from question bank|من بنك الأسئلة")).first.click()
        modal = p.locator(".modal.show")
        modal.wait_for()
        p.wait_for_load_state("networkidle")
        key = quiz_name.strip()[:12]
        box = modal.get_by_placeholder(re.compile(r"Type or select|اكتب أو اختر"))
        box.click()
        box.fill(key)
        opt = modal.get_by_role("option", name=re.compile(re.escape(key)))
        opt.first.wait_for(timeout=15000)
        opt.first.click()
        modal.get_by_role("button", name=re.compile(r"Apply filters|تطبيق")).click()
        p.wait_for_load_state("networkidle")
        head = p.locator(".modal.show #qbheadercheckbox")
        head.wait_for(timeout=30000)
        head.check()
        p.locator(".modal.show").get_by_role("button", name=re.compile(r"Add selected questions|أضف الأسئلة|إضافة الأسئلة")).last.click()
        p.wait_for_load_state("domcontentloaded")
        p.wait_for_timeout(1500)
        return self._slots(cmid)

    def set_max_grade(self, cmid: int, value: float):
        """يضبط «The total score of the quiz»: بطلب مباشر كالذي يرسله زر Save، ثم بالكتابة في الحقل احتياطًا."""
        p = self.page
        self.goto(f"mod/quiz/edit.php?cmid={cmid}")
        self.js("""async ({cmid, v}) => {
          const fd = new URLSearchParams({sesskey: M.cfg.sesskey, cmid, maxgrade: v, savechanges: 'Save'});
          await fetch(M.cfg.wwwroot + '/mod/quiz/edit.php', {method: 'POST', body: fd});
        }""", {"cmid": cmid, "v": f"{value:g}"})
        self.goto(f"mod/quiz/edit.php?cmid={cmid}")
        try:
            now = float(p.locator("#inputmaxgrade").input_value())
        except Exception:
            now = None
        if now is not None and abs(now - value) < 1e-6:
            return
        self.log("info", "أعيد ضبط الدرجة النهائية بالكتابة في الحقل")
        box = p.locator("#inputmaxgrade")
        box.click(click_count=3)
        box.press("Control+A")
        box.press_sequentially(f"{value:g}", delay=60)
        p.locator("form.quizsavegradesform [name=savechanges]").click()
        p.wait_for_load_state("domcontentloaded")

    def set_shuffle_questions(self, cmid: int, on: bool = True):
        p = self.page
        self.goto(f"mod/quiz/edit.php?cmid={cmid}")
        boxes = p.locator(".instanceshufflequestions input[type=checkbox]")
        for i in range(boxes.count()):
            b = boxes.nth(i)
            if b.is_checked() != on:
                b.click()
                p.wait_for_timeout(1200)

    def verify_quiz(self, cmid: int) -> dict:
        self.goto(f"mod/quiz/edit.php?cmid={cmid}")
        return self.js("""async (cmid) => {
          const g = async u => new DOMParser().parseFromString(await (await fetch(M.cfg.wwwroot + u)).text(), 'text/html');
          const e = document;
          const s = await g('/course/modedit.php?update=' + cmid);
          const f = s.querySelector('form.mform');
          const v = n => { let x = f.elements[n]; if (x && !x.tagName) x = [...x].find(y => y.type === 'checkbox') || [...x].find(y => y.type !== 'hidden') || [...x].at(-1); return x ? (x.type === 'checkbox' ? x.checked : x.value) : null; };
          const dt = p => `${v(p+'[year]')}-${String(v(p+'[month]')).padStart(2,'0')}-${String(v(p+'[day]')).padStart(2,'0')} ${String(v(p+'[hour]')).padStart(2,'0')}:${String(v(p+'[minute]')).padStart(2,'0')}`;
          return {
            questions: e.querySelectorAll('li.slot').length,
            maxgrade: e.querySelector('#inputmaxgrade')?.value,
            sumgrades: e.querySelector('.mod_quiz_summarks')?.textContent?.replace(/[^0-9.]/g, ''),
            shuffle_questions: [...e.querySelectorAll('.instanceshufflequestions input')].every(i => i.checked),
            name: v('name'), open: dt('timeopen'), close: dt('timeclose'),
            minutes: v('timelimit[enabled]') ? Number(v('timelimit[number]')) * Number(v('timelimit[timeunit]')) / 60 : null,
            attempts: v('attempts'), gradepass: v('gradepass'), shuffle_answers: v('shuffleanswers') === '1',
            seb: v('seb_requiresafeexambrowser') !== '0', visible: v('visible'),
            url: M.cfg.wwwroot + '/mod/quiz/view.php?id=' + cmid
          };
        }""", cmid)

    def set_visible(self, cmid: int, visible: bool):
        self.goto(f"course/modedit.php?update={cmid}")
        self.js("(v) => { const e = document.querySelector('form.mform').elements['visible']; e.value = v; }", "1" if visible else "0")
        self.page.click("#id_submitbutton2")
        self.page.wait_for_load_state("domcontentloaded")

    # ================================================================ assignment (لم يُجرَّب بعد على المنصة)
    def create_assignment(self, courseid: int, section: int, o: dict, files: list[tuple[str, bytes]]) -> int:
        self.goto(f"course/modedit.php?add=assign&course={courseid}&section={section}&return=0")
        uploaded = []
        if files:
            for name, data in files:
                res = self.js("""async ({name, b64}) => {
                  const f = document.querySelector('form.mform');
                  const html = document.documentElement.innerHTML;
                  const repo = (html.match(/"id":"?(\\d+)"?,"name":"[^"]*","type":"upload"/) || [])[1];
                  const itemid = f.elements['introattachments'].value;
                  const bin = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
                  const fd = new FormData();
                  fd.append('repo_upload_file', new Blob([bin]), name);
                  fd.append('sesskey', M.cfg.sesskey); fd.append('repo_id', repo); fd.append('itemid', itemid);
                  fd.append('savepath', '/'); fd.append('title', name); fd.append('author', '');
                  const r = await fetch(M.cfg.wwwroot + '/repository/repository_ajax.php?action=upload', {method: 'POST', body: fd});
                  return await r.json();
                }""", {"name": name, "b64": __import__("base64").b64encode(data).decode()})
                if res.get("error"):
                    raise PlatformError(f"فشل رفع المرفق {name}: {res['error']}")
                uploaded.append(res.get("file", name))
            self.log("info", "رُفعت المرفقات: " + "، ".join(uploaded))
        problems = self.js("""(o) => {
          const f = document.querySelector('form.mform');
          const miss = [];
          const pickEl = (e) => { if (!e || e.tagName) return e;  /* RadioNodeList: حقل مخفي + خانة اختيار بالاسم نفسه */
            const list = [...e]; return list.find(x => x.type === 'checkbox') || list.find(x => x.type !== 'hidden') || list.at(-1); };
          const set = (n, v) => { const raw = f.elements[n]; if (!raw) { miss.push(n); return; }
            if (!raw.tagName && [...raw].some(x => x.type === 'radio')) { [...raw].forEach(x => { if (x.value === String(v)) { x.checked = true; x.dispatchEvent(new Event('change', {bubbles: true})); } }); return; }
            const e = pickEl(raw);
            if (e.type === 'checkbox') e.checked = !!v; else e.value = String(v);
            e.dispatchEvent(new Event('change', {bubbles: true})); };
          const editor = (n, html) => { const ta = pickEl(f.elements[n]); if (!ta) { miss.push(n); return; }
            ta.value = html; if (window.tinymce && tinymce.get(ta.id)) tinymce.get(ta.id).setContent(html); const ed = document.getElementById(ta.id + 'editable'); if (ed) ed.innerHTML = html; };
          const dt = (p, d) => { set(p + '[enabled]', !!d); if (d) ['day','month','year','hour','minute'].forEach((k, i) => set(`${p}[${k}]`, d[i])); };
          set('name', o.name);
          editor('introeditor[text]', '<p dir="rtl">' + (o.intro || '') + '</p>');
          set('showdescription', 1);
          if (f.elements['activityeditor[text]']) editor('activityeditor[text]', '<p dir="rtl">' + (o.instructions || '') + '</p>');
          dt('allowsubmissionsfromdate', o.open); dt('duedate', o.due); dt('cutoffdate', o.cutoff); dt('gradingduedate', null);
          set('assignsubmission_file_enabled', o.allow_file); set('assignsubmission_onlinetext_enabled', o.allow_text);
          if (o.allow_file) set('assignsubmission_file_maxfiles', o.max_files || 1);
          set('attemptreopenmethod', o.max_attempts > 1 ? 'manual' : 'none');
          if (o.max_attempts > 1) set('maxattempts', o.max_attempts);
          set('grade[modgrade_type]', 'point'); set('grade[modgrade_point]', o.max_grade);
          set('gradepass', o.gradepass ?? '');
          set('visible', o.visible ? 1 : 0);
          return miss;
        }""", o)
        if problems:
            self.log("warn", "حقول لم تُوجد في نموذج الواجب: " + "، ".join(problems))
        self.page.click("#id_submitbutton")
        self.page.wait_for_load_state("domcontentloaded")
        m = re.search(r"[?&](?:id|cmid)=(\d+)", self.page.url)
        if not m or "modedit.php" in self.page.url:
            err = self.js("() => [...document.querySelectorAll('.invalid-feedback, .error')].map(e=>e.textContent.trim()).filter(Boolean).join(' | ')")
            raise PlatformError(f"لم يُحفظ الواجب. {err}")
        return int(m.group(1))

    def verify_assignment(self, cmid: int) -> dict:
        self.goto(f"course/modedit.php?update={cmid}")
        return self.js("""(cmid) => {
          const f = document.querySelector('form.mform');
          const v = n => { let x = f.elements[n]; if (x && !x.tagName) x = [...x].find(y => y.type === 'checkbox') || [...x].find(y => y.type !== 'hidden') || [...x].at(-1); return x ? (x.type === 'checkbox' ? x.checked : x.value) : null; };
          const dt = p => v(p+'[enabled]') ? `${v(p+'[year]')}-${String(v(p+'[month]')).padStart(2,'0')}-${String(v(p+'[day]')).padStart(2,'0')} ${String(v(p+'[hour]')).padStart(2,'0')}:${String(v(p+'[minute]')).padStart(2,'0')}` : null;
          return {name: v('name'), open: dt('allowsubmissionsfromdate'), due: dt('duedate'), cutoff: dt('cutoffdate'),
                  max_grade: v('grade[modgrade_point]'), gradepass: v('gradepass'),
                  file: v('assignsubmission_file_enabled'), text: v('assignsubmission_onlinetext_enabled'),
                  visible: v('visible'), url: M.cfg.wwwroot + '/mod/assign/view.php?id=' + cmid};
        }""", cmid)

    # ================================================================ ملف (resource)
    def _upload_draft(self, field: str, name: str, data: bytes) -> str:
        res = self.js("""async ({field, name, b64}) => {
          const f = document.querySelector('form.mform');
          const html = document.documentElement.innerHTML;
          const repo = (html.match(/"id":"?(\\d+)"?,"name":"[^"]*","type":"upload"/) || [])[1];
          let el = f.elements[field]; if (el && !el.tagName) el = [...el][0];
          const bin = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
          const fd = new FormData();
          fd.append('repo_upload_file', new Blob([bin]), name);
          fd.append('sesskey', M.cfg.sesskey); fd.append('repo_id', repo); fd.append('itemid', el.value);
          fd.append('savepath', '/'); fd.append('title', name); fd.append('author', '');
          const r = await fetch(M.cfg.wwwroot + '/repository/repository_ajax.php?action=upload', {method: 'POST', body: fd});
          return await r.json();
        }""", {"field": field, "name": name, "b64": __import__("base64").b64encode(data).decode()})
        if res.get("error"):
            raise PlatformError(f"فشل رفع الملف {name}: {res['error']}")
        return res.get("file", name)

    def _fill(self, values: dict) -> list:
        return self.js("""(o) => {
          const f = document.querySelector('form.mform'); const miss = [];
          for (const [n, v] of Object.entries(o)) {
            let e = f.elements[n]; if (!e) { miss.push(n); continue; }
            if (!e.tagName) e = [...e].find(x => x.type === 'checkbox') || [...e].find(x => x.type !== 'hidden') || [...e].at(-1);
            if (n.endsWith('[text]')) { e.value = v; if (window.tinymce && tinymce.get(e.id)) tinymce.get(e.id).setContent(v); const ed = document.getElementById(e.id + 'editable'); if (ed) ed.innerHTML = v; continue; }
            if (e.type === 'checkbox') e.checked = !!v; else e.value = String(v);
            e.dispatchEvent(new Event('change', {bubbles: true}));
          }
          return miss;
        }""", values)

    def _save_form(self, what: str) -> int:
        self.page.click("#id_submitbutton2")
        self.page.wait_for_load_state("domcontentloaded")
        if "modedit.php" in self.page.url:
            err = self.js("() => [...document.querySelectorAll('.invalid-feedback, .error')].map(e=>e.textContent.trim()).filter(Boolean).join(' | ')")
            raise PlatformError(f"لم يُحفظ {what}. {err}")
        return 0

    def _new_cmid(self, courseid: int, modname: str, name: str) -> int | None:
        return self.js("""async ({courseid, modname, name}) => {
          const d = new DOMParser().parseFromString(await (await fetch(M.cfg.wwwroot + '/course/view.php?id=' + courseid)).text(), 'text/html');
          const hits = [...d.querySelectorAll('li.activity.modtype_' + modname)].filter(li => (li.querySelector('.instancename, .activityname') || {}).textContent?.includes(name));
          const ids = hits.map(li => Number((li.id.match(/module-(\\d+)/) || [])[1])).filter(Boolean);
          return ids.length ? Math.max(...ids) : null;
        }""", {"courseid": courseid, "modname": modname, "name": name})

    def create_resource(self, courseid: int, section: int, name: str, intro: str, fname: str, data: bytes, visible: bool) -> dict:
        self.goto(f"course/modedit.php?add=resource&course={courseid}&section={section}&return=0")
        self._upload_draft("files", fname, data)
        miss = self._fill({"name": name, "introeditor[text]": f'<p dir="rtl">{intro}</p>' if intro else "",
                           "visible": 1 if visible else 0})
        if miss:
            self.log("warn", "حقول لم تُوجد في نموذج الملف: " + "، ".join(miss))
        self._save_form("الملف")
        cmid = self._new_cmid(courseid, "resource", name)
        return {"cmid": cmid, "name": name, "file": fname, "visible": visible,
                "url": f"{self.site}/mod/resource/view.php?id={cmid}" if cmid else f"{self.site}/course/view.php?id={courseid}"}

    # ================================================================ فصل افتراضي (Teams)
    def create_teams(self, courseid: int, section: int, name: str, intro: str, url: str | None, visible: bool,
                     wait_s: int = 600) -> dict:
        self.goto(f"course/modedit.php?add=msteams&course={courseid}&section={section}&return=0")
        miss = self._fill({"name": name, "introeditor[text]": f'<p dir="rtl">{intro}</p>' if intro else "",
                           "visible": 1 if visible else 0, **({"externalurl": url} if url else {})})
        if miss:
            self.log("warn", "حقول لم تُوجد في نموذج Teams: " + "، ".join(miss))
        if not url:
            # إنشاء الاجتماع يتم في أداة Teams المضمّنة أعلى النموذج، بحساب المدرب نفسه
            self.page.bring_to_front()
            self.js("() => { const f = document.getElementById('meetingapp'); if (f) { f.classList.remove('hidden'); f.scrollIntoView({block: 'center'}); } }")
            self.log("wait", "في نافذة المتصفح: أنشئ الاجتماع من أداة Teams أعلى النموذج (العنوان والتاريخ والوقت). الأداة تنتظر حتى يظهر رابط الاجتماع ثم تحفظ")
            deadline = time.time() + wait_s
            while time.time() < deadline:
                v = self.js("() => (document.querySelector('[name=externalurl]') || {}).value || ''")
                if v.startswith("http"):
                    url = v
                    break
                time.sleep(2)
            if not url:
                raise PlatformError("لم يُنشأ رابط الاجتماع خلال المهلة. أعد المحاولة، أو الصق رابط اجتماع جاهزًا.")
            self.log("ok", "ظهر رابط الاجتماع")
        self._save_form("الفصل الافتراضي")
        cmid = self._new_cmid(courseid, "msteams", name)
        link = url
        if cmid:
            got = self.js("""async (cmid) => {
              const d = new DOMParser().parseFromString(await (await fetch(M.cfg.wwwroot + '/mod/msteams/view.php?id=' + cmid)).text(), 'text/html');
              return (d.querySelector('.urlworkaround a, a[href*="teams.microsoft.com"]') || {}).href || null;
            }""", cmid)
            link = got or url
        return {"cmid": cmid, "name": name, "link": link, "visible": visible,
                "url": f"{self.site}/mod/msteams/view.php?id={cmid}" if cmid else f"{self.site}/course/view.php?id={courseid}"}

    # ================================================================ grades fallback (قراءة جدول التقديرات)
    def grades_from_page(self, courseid: int) -> dict:
        self.goto(f"grade/report/grader/index.php?id={courseid}")
        data = self.js("""() => {
          const t = document.querySelector('table#user-grades');
          if (!t) return null;
          const heads = [...t.querySelectorAll('tr.heading th.item, tr.heading th[data-itemid], thead th.item')]
              .map(th => ({id: th.dataset.itemid || th.id, name: th.textContent.replace(/\\s+/g, ' ').trim()}));
          const rows = [...t.querySelectorAll('tr.userrow')].map(tr => ({
              fullname: (tr.querySelector('th.user .username, th.user a, th') || {}).textContent?.trim(),
              cells: [...tr.querySelectorAll('td.grade, td.cell[data-itemid]')].map(td => td.textContent.replace(/\\s+/g, ' ').trim())}));
          return {heads, rows};
        }""")
        if not data or not data.get("rows"):
            raise PlatformError("تعذّرت قراءة جدول التقديرات من الصفحة.")
        heads = data["heads"]
        items = [{"name": h["name"], "max": None} for h in heads]

        def num(s):
            try:
                return float(s.replace(",", "."))
            except Exception:
                return s or None
        rows = []
        for r in data["rows"]:
            vals = [num(c) for c in r["cells"]][: len(items)]
            rows.append({"fullname": r["fullname"], "idnumber": "", "grades": vals, "total": None})
        return {"items": items, "total_max": None, "rows": rows}


def save_json(path: Path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
