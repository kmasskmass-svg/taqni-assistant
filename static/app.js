"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const AR = n => String(n).replace(/\d/g, d => "٠١٢٣٤٥٦٧٨٩"[d]);
const LET = ["أ", "ب", "ج", "د", "هـ", "و"];
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));

const S = { state: {}, course: null, questions: [], lastEv: 0, sections: {} };

/* ---------------------------------------------------------------- api */
async function api(path, body, isForm) {
  const opt = body === undefined ? {} : isForm ? {method: "POST", body} :
    {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `خطأ ${r.status}`);
  return j;
}
async function runJob(path, body, isForm) {
  const {job} = await api(path, body, isForm);
  for (;;) {
    await new Promise(r => setTimeout(r, 600));
    const j = await api(`/api/job/${job}`);
    if (j.status === "done") return j.result;
    if (j.status === "error") throw new Error(j.error);
  }
}
function toast(msg, err) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast" + (err ? " err" : ""); t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => t.hidden = true, err ? 7000 : 3500);
}

/* ---------------------------------------------------------------- state + log */
async function refreshState() {
  const s = await api("/api/state");
  S.state = s;
  for (const k of ["browser", "session", "token"]) {
    const li = $(`.lights li[data-k="${k}"]`);
    li.classList.toggle("on", !!s[k]);
    li.classList.toggle("wait", !s[k] && s.busy === "connect");
  }
  $("#who").textContent = s.user ? `متصل باسم: ${s.user}` : "";
  $("#btnConnect").disabled = !!s.busy;
  $("#btnConnect").textContent = s.session ? "تحديث المقررات" : "اتصال بالمنصة";
  $("#busy").hidden = !s.busy;
  $("#demoTag").hidden = !s.demo;
  $("#outDir").textContent = s.output_dir ? `يُحفظ في: ${s.output_dir}` : "";
  if (s.courses?.length && JSON.stringify(s.courses) !== JSON.stringify(S.courses)) { S.courses = s.courses; renderCourses(); }
  updateButtons();
}
async function pollLog() {
  try {
    const evs = await api(`/api/events?after=${S.lastEv}`);
    if (evs.length) {
      $("#logEmpty").hidden = true;
      const ol = $("#log");
      for (const e of evs) {
        S.lastEv = e.seq;
        const li = document.createElement("li");
        li.className = `ev ${e.level}`;
        li.innerHTML = `<time>${AR(e.t)}</time>${esc(e.msg)}`;
        ol.appendChild(li);
      }
      ol.lastElementChild?.scrollIntoView({block: "nearest"});
      refreshState();
    }
  } catch {}
  setTimeout(pollLog, 700);
}

/* ---------------------------------------------------------------- courses */
function groupCourses() {
  const g = new Map();
  for (const c of S.courses || []) {
    const k = c.subject + "|" + c.mode;
    if (!g.has(k)) g.set(k, {subject: c.subject, mode: c.mode, list: []});
    g.get(k).list.push(c);
  }
  return [...g.values()];
}
function renderCourses() {
  const box = $("#courseList");
  box.innerHTML = groupCourses().map(g => `
    <div class="subj">
      <div class="subj-name">${esc(g.subject)}${g.mode ? `<br><span class="subj-mode">${esc(g.mode)}</span>` : ""}</div>
      <div class="secs">${g.list.map(c => `<button class="sec${S.course?.id === c.id ? " sel" : ""}" data-id="${c.id}" title="${esc(c.fullname)}">${AR(c.section)}</button>`).join("")}</div>
    </div>`).join("");
  $$(".sec", box).forEach(b => b.onclick = () => selectCourse(+b.dataset.id));
  $("#gradePick").innerHTML = groupCourses().map(g => `
    <div><div class="pick-subj">${esc(g.subject)}</div><div class="pick-secs">${g.list.map(c =>
      `<label><input type="checkbox" value="${c.id}" ${S.course?.id === c.id ? "checked" : ""}>${AR(c.section)}</label>`).join("")}</div></div>`).join("");
  $$("#gradePick input").forEach(i => i.onchange = updateButtons);
}
async function selectCourse(id) {
  S.created = false;
  S.course = S.courses.find(c => c.id === id);
  $$(".sec").forEach(b => b.classList.toggle("sel", +b.dataset.id === id));
  $("#courseKicker").textContent = `شعبة ${AR(S.course.section)}${S.course.mode ? " — " + S.course.mode : ""}`;
  $("#courseTitle").textContent = S.course.subject;
  $("#confirmText").textContent = `تأكدت أن هذه الأسئلة من مادة «${S.course.subject}» للشعبة ${AR(S.course.section)}.`;
  $("#qConfirm").checked = false;
  $$("#gradePick input").forEach(i => i.checked = +i.value === id);
  for (const sel of [$("#qSection"), $("#aSection")]) sel.innerHTML = `<option value="">جارٍ تحميل الأقسام…</option>`;
  $("#act").hidden = true; S.sec = null;
  $("#secHint").textContent = "جارٍ عرض أقسام الشعبة…"; $("#secGrid").innerHTML = "";
  try {
    const secs = S.sections[id] || (S.sections[id] = await runJob("/api/sections", {courseid: id}));
    S.secs = secs; renderSections();
    const opt = (prefs) => {
      const pick = (prefs.map(re => secs.find(s => re.test(s.name.trim()))).find(Boolean) || secs[0] || {}).num;
      return secs.map(s => `<option value="${s.num}" ${s.num === pick ? "selected" : ""}>${esc(s.name)}</option>`).join("");
    };
    $("#qSection").innerHTML = opt([/^الاختبارات$/, /^الاختبار/, /اختبار/]);
    $("#aSection").innerHTML = opt([/^الواجبات$/, /^الواجب/, /واجب/]);
  } catch (e) { toast(e.message, true); }
  updateButtons(); renderChecks();
}

/* ---------------------------------------------------------------- sections */
const KIND = {quiz: "اختبار", homework: "واجب", teams: "فصل افتراضي", file: "ملفات"};
const MODN = {quiz: "اختبار", resource: "ملف", msteams: "Teams", forum: "منتدى", assign: "واجب", page: "صفحة", url: "رابط", folder: "مجلد"};
function kindOf(sec) {
  const n = sec.name;
  if (/افتراضي|تيمز|teams|محاضر/i.test(n) || (sec.mods.length && sec.mods.every(m => m === "msteams"))) return "teams";
  if (/واجب/.test(n)) return "homework";
  if (/اختبار|مراجعة/.test(n)) return "quiz";
  return "file";
}
function renderSections() {
  const secs = S.secs || [];
  $("#secHint").textContent = secs.length ? `${AR(secs.length)} قسمًا. اختر القسم الذي تريد الرفع إليه.` : "لم تُقرأ أقسام لهذه الشعبة.";
  $("#btnSecReload").hidden = !secs.length;
  $("#secGrid").innerHTML = secs.map(sec => {
    const k = kindOf(sec), cnt = sec.mods.length;
    const types = [...new Set(sec.mods)].map(m => MODN[m] || m).join("، ");
    return `<button class="secard${S.sec?.num === sec.num ? " sel" : ""}" data-n="${sec.num}">
      <span class="sk ${k}">${KIND[k]}</span>
      <span class="sn">${esc(sec.name)}</span>
      <span class="si">${cnt ? `${cnt === 1 ? "نشاط واحد" : cnt === 2 ? "نشاطان" : AR(cnt) + (cnt < 11 ? " أنشطة" : " نشاطًا")} (${esc(types)})${sec.items?.length ? ": " + sec.items.slice(0, 2).map(esc).join("، ") : ""}` : "فارغ"}</span>
    </button>`;
  }).join("");
  $$(".secard").forEach(b => b.onclick = () => openSection(+b.dataset.n));
}
function openSection(num) {
  S.sec = S.secs.find(x => x.num === num);
  $$(".secard").forEach(b => b.classList.toggle("sel", +b.dataset.n === num));
  $("#act").hidden = false;
  $("#actTitle").textContent = S.sec.name;
  $("#qSection").value = String(num); $("#aSection").value = String(num);
  $("#actKind").value = kindOf(S.sec);
  showKind($("#actKind").value);
  $("#act").scrollIntoView({behavior: "smooth", block: "start"});
}
function showKind(k) {
  const map = {quiz: "actQuiz", homework: "actQuiz", assign: "actAssign", teams: "actTeams", file: "actFile"};
  $$(".sub").forEach(x => x.hidden = x.id !== map[k]);
  const hw = k === "homework";
  $("#qNameLbl").textContent = hw ? "اسم الواجب" : "اسم الاختبار";
  $("#qName").placeholder = hw ? "الواجب الثالث - الوحدة الثانية" : "اختبار قصير - الوحدة الثانية";
  $("#toAssign").hidden = !hw;
  S.created = false;
  updateButtons(); renderChecks();
}
async function reloadSections() {
  if (!S.course) return;
  delete S.sections[S.course.id];
  const keep = S.sec?.num;
  try { S.secs = S.sections[S.course.id] = await runJob("/api/sections", {courseid: S.course.id}); renderSections(); if (keep != null) $$(".secard").forEach(b => b.classList.toggle("sel", +b.dataset.n === keep)); }
  catch (e) { toast(e.message, true); }
}

/* ---------------------------------------------------------------- teams + files */
async function createTeams() {
  const mode = $("input[name=tmode]:checked").value;
  const settings = {name: $("#tName").value.trim(), intro: $("#tIntro").value, visible: $("#tVisible").checked, url: mode === "link" ? $("#tUrl").value.trim() : ""};
  if (settings.visible && !confirm("سيظهر الفصل الافتراضي للمتدربين فور إنشائه. هل تريد المتابعة؟")) return;
  if (mode === "new") toast("انتقل إلى نافذة المتصفح وأنشئ الاجتماع من أداة Teams في أعلى النموذج");
  $("#btnTeams").disabled = true;
  try {
    const r = await runJob("/api/teams", {courseid: S.course.id, section: S.sec.num, settings});
    const box = $("#teamsResult"); box.hidden = false;
    box.innerHTML = `<h4>أُنشئ «${esc(r.name)}»${r.visible ? "" : " (مخفي)"}</h4>
      <div class="linkbox"><input readonly value="${esc(r.link || "")}" aria-label="رابط الاجتماع"><button class="btn btn-primary small" id="cpLink">نسخ الرابط</button></div>
      <div class="actions">${r.visible ? "" : `<button class="btn btn-ok" id="showT">إظهار للمتدربين</button>`}<a class="link" href="${esc(r.url)}" target="_blank" rel="noopener">فتحه في المنصة</a></div>`;
    $("#cpLink").onclick = async () => { try { await navigator.clipboard.writeText(r.link); toast("نُسخ الرابط"); } catch { box.querySelector(".linkbox input").select(); toast("حدّد الرابط وانسخه بـ Ctrl+C"); } };
    const b = $("#showT"); if (b) b.onclick = () => showActivity(r.cmid, b, "الفصل الافتراضي");
    reloadSections();
  } catch (e) { toast(e.message, true); }
  updateButtons();
}
async function uploadFiles() {
  const files = [...$("#fInput").files];
  const settings = {name: $("#fName").value.trim(), intro: $("#fIntro").value, visible: $("#fVisible").checked};
  if (settings.visible && !confirm(`ستظهر ${files.length > 1 ? "الملفات" : "الملف"} للمتدربين فور الرفع. هل تريد المتابعة؟`)) return;
  const fd = new FormData();
  fd.append("data", JSON.stringify({courseid: S.course.id, section: S.sec.num, settings}));
  for (const f of files) fd.append("files", f);
  $("#btnFile").disabled = true;
  try {
    const r = await runJob("/api/resource", fd, true);
    const box = $("#fileResult"); box.hidden = false;
    box.innerHTML = `<h4>رُفع ${AR(r.items.length)} ${r.items.length > 1 ? "ملفات" : "ملف"} إلى «${esc(S.sec.name)}»</h4><table class="vt">${r.items.map((it, i) =>
      `<tr><th>${esc(it.name)}</th><td>${it.visible ? "ظاهر" : `مخفي <button class="link-btn" data-i="${i}">إظهار</button>`} — <a class="link" href="${esc(it.url)}" target="_blank" rel="noopener">فتح</a></td></tr>`).join("")}</table>`;
    box.querySelectorAll("button[data-i]").forEach(b => b.onclick = () => showActivity(r.items[+b.dataset.i].cmid, b, "الملف"));
    $("#fInput").value = ""; $("#fList").textContent = "اسحب الملفات هنا أو اضغط لاختيارها";
    reloadSections();
  } catch (e) { toast(e.message, true); }
  updateButtons();
}
async function showActivity(cmid, btn, label) {
  if (!cmid) return toast("لم يُعرف رقم النشاط؛ أظهره من المنصة", true);
  if (!confirm(`سيظهر ${label} للمتدربين. هل تريد المتابعة؟`)) return;
  try { await runJob("/api/visibility", {cmid, visible: true}); btn.replaceWith(Object.assign(document.createElement("span"), {className: "hint", textContent: "أصبح ظاهرًا"})); }
  catch (e) { toast(e.message, true); }
}

/* ---------------------------------------------------------------- questions */
async function parseFile(file) {
  const fd = new FormData(); fd.append("file", file);
  $("#drop strong").textContent = `جارٍ قراءة «${file.name}»…`;
  try { showParsed(await api("/api/parse", fd, true), file.name); }
  catch (e) { toast(e.message, true); }
  finally { $("#drop strong").textContent = "اسحب ملف الأسئلة إلى هنا"; }
}
function showParsed(res, source) {
  S.questions = res.questions;
  S.created = false;
  if (!$("#qName").value && source) $("#qName").value = source.replace(/\.docx$/i, "").replace(/_/g, " ");
  const notes = [];
  if (!res.questions.length) notes.push(`<div class="note err">لم تُقرأ أي أسئلة. تأكد أن كل سؤال يبدأ برقم مثل «1-» والخيارات بحروف مثل «أ-». يمكنك تنزيل النموذج للاطلاع على الصيغة.</div>`);
  for (const i of res.issues || []) notes.push(`<div class="note warn">${esc(i)}</div>`);
  $("#parseIssues").innerHTML = notes.join("");
  renderQuestions();
}
function renderQuestions() {
  const qs = S.questions;
  $("#keybar").hidden = !qs.length;
  const missing = qs.filter(q => q.correct == null && q.kind !== "essay").length;
  const sum = totalMarks();
  $("#qSummary").textContent = qs.length ? `${AR(qs.length)} سؤالًا، مجموعها ${AR(fmt(sum))} درجة${missing ? `، و${AR(missing)} بلا إجابة` : ""}` : "";
  $("#qlist").innerHTML = qs.map((q, i) => `
    <li class="q${q.correct == null && q.kind !== "essay" ? " missing" : ""}" data-i="${i}">
      <div class="q-top">
        <span class="q-n">${AR(i + 1)}</span>
        <span class="q-text">${esc(q.text)}</span>
        <span class="q-kind">${q.kind === "truefalse" ? "صح أو خطأ" : q.kind === "essay" ? "مقالي" : "اختيار من متعدد"}</span>
        <input class="q-mark" type="number" min="0.25" step="0.25" value="${q.mark ?? ""}" placeholder="${fmt(markAll())}" aria-label="درجة السؤال ${i + 1}">
      </div>
      <ul class="opts">${q.options.map((o, j) => `<li><button class="opt${q.correct === j ? " right" : ""}" data-j="${j}"><b>${q.kind === "truefalse" ? "" : LET[j] + "-"}</b><span>${esc(o)}</span></button></li>`).join("")}</ul>
      ${q.kind === "essay" ? `<label class="essay-ans"><span>الإجابة النموذجية (تظهر لك عند التصحيح)</span><textarea class="q-ans" rows="2">${esc(q.answer || "")}</textarea></label>` : q.correct == null ? `<p class="q-warn">اضغط على الإجابة الصحيحة.</p>` : ""}
    </li>`).join("");
  $$(".q").forEach(li => {
    const i = +li.dataset.i;
    $$(".opt", li).forEach(b => b.onclick = () => { S.questions[i].correct = +b.dataset.j; S.questions[i].warnings = []; renderQuestions(); });
    const ans = $(".q-ans", li);
    if (ans) ans.oninput = () => { S.questions[i].answer = ans.value; };
    $(".q-mark", li).onchange = e => { const v = parseFloat(e.target.value); S.questions[i].mark = isNaN(v) ? null : v; renderQuestions(); };
  });
  updateButtons(); renderChecks();
}
const markAll = () => parseFloat($("#markAll").value) || 1;
const totalMarks = () => S.questions.reduce((a, q) => a + (q.mark ?? markAll()), 0);
const fmt = n => Number.isInteger(n) ? String(n) : n.toFixed(2).replace(/0+$/, "");

/* ---------------------------------------------------------------- checks */
function renderChecks() {
  const out = [];
  const qs = S.questions, max = parseFloat($("#qMax").value);
  if (!S.course) out.push(["bad", "اختر الشعبة من القائمة الجانبية."]);
  if (S.course && !S.sec) out.push(["bad", "اختر القسم الذي سيُرفع إليه."]);
  const qt = ($("input[name=qtype]:checked") || {}).value || "both";
  const ess = qs.filter(q => q.kind === "essay").length, obj = qs.length - ess;
  if (qt === "objective" && ess) out.push(["bad", `اخترت «اختيار من متعدد وصح وخطأ» وفي الأسئلة ${AR(ess)} مقالي. احذفها من الملف أو اختر «الاثنان».`]);
  if (qt === "essay" && obj) out.push(["bad", `اخترت «مقالي» وفي الأسئلة ${AR(obj)} من نوع الاختيار أو صح وخطأ. اختر «الاثنان» أو عدّل الملف.`]);
  if (!qs.length) out.push(["bad", "لم تُضف أسئلة بعد."]);
  const miss = qs.map((q, i) => q.correct == null && q.kind !== "essay" ? i + 1 : 0).filter(Boolean);
  if (miss.length) out.push(["bad", `أسئلة بلا إجابة صحيحة: ${miss.map(AR).join("، ")}.`]);
  else if (qs.length) out.push(["", `كل الأسئلة (${AR(qs.length)}) محددة الإجابة.`]);
  const essays = qs.filter(q => q.kind === "essay");
  if (essays.length) out.push(["warn", `${AR(essays.length)} ${essays.length > 2 ? "أسئلة مقالية" : "سؤال مقالي"}: تصحَّح يدويًّا في المنصة (Results ← Manual grading)، والإجابة النموذجية تظهر لك أثناء التصحيح.${essays.some(q => !q.answer) ? " بعضها بلا إجابة نموذجية." : ""}`]);
  if (qs.length && max) {
    const sum = totalMarks();
    if (Math.abs(sum - max) > 1e-9) out.push(["warn", `مجموع درجات الأسئلة ${AR(fmt(sum))} والدرجة النهائية ${AR(fmt(max))}: ستحوّل المنصة النتيجة تلقائيًّا، فيصير كل ${AR(fmt(markAll()))} درجة في السؤال = ${AR(fmt(markAll() * max / sum))} في النتيجة.`]);
    else out.push(["", `مجموع درجات الأسئلة يساوي الدرجة النهائية (${AR(fmt(max))}).`]);
  }
  const o = $("#qOpen").value, c = $("#qClose").value, m = +$("#qMinutes").value;
  if (!$("#qName").value.trim()) out.push(["bad", "اكتب اسم الاختبار."]);
  if (!o || !c) out.push(["bad", "حدّد موعد الفتح والإغلاق."]);
  else if (new Date(c) <= new Date(o)) out.push(["bad", "موعد الإغلاق قبل موعد الفتح."]);
  else {
    const span = (new Date(c) - new Date(o)) / 60000;
    if (m && m > span) out.push(["bad", `مدة الاختبار (${AR(m)} دقيقة) أطول من الفترة بين الفتح والإغلاق.`]);
    else if (m) {
      const last = new Date(new Date(c) - m * 60000);
      out.push(["warn", `من يبدأ بعد ${last.toLocaleString("ar-SA-u-nu-arab", {weekday: "long", hour: "numeric", minute: "2-digit"})} لن تكتمل مدته؛ ينتهي اختباره عند الإغلاق.`]);
    }
  }
  if ($("#qSEB").checked) out.push(["warn", "المتصفح الآمن مفعّل: يحتاج كل متدرب تثبيت Safe Exam Browser على جهازه، ولا يعمل على الجوال."]);
  $("#checks").innerHTML = out.map(([k, t]) => `<li class="${k}">${t}</li>`).join("");
  S.blocking = out.some(([k]) => k === "bad");
  updateButtons();
}

function updateButtons() {
  const busy = !!S.state.busy, ok = !!S.state.session && !!S.course;
  $("#btnQuiz").disabled = busy || !ok || S.blocking || !$("#qConfirm").checked || S.created;
  $("#btnQuiz").textContent = S.created ? "أُنشئ الاختبار — حمّل ملف أسئلة جديدًا لإنشاء غيره" : "إنشاء الاختبار مخفيًّا";
  $("#btnAssign").disabled = busy || !ok || !$("#aName").value.trim() || !$("#aDue").value;
  $("#btnGrades").disabled = busy || !S.state.session || !$$("#gradePick input:checked").length;
  const okSec = ok && !!S.sec;
  if ($("#btnTeams")) $("#btnTeams").disabled = busy || !okSec || !$("#tName").value.trim() || ($("input[name=tmode]:checked").value === "link" && !/^https:\/\/teams\.microsoft\.com\//.test($("#tUrl").value.trim()));
  if ($("#btnFile")) $("#btnFile").disabled = busy || !okSec || !$("#fInput").files.length;
  $("#btnAssign").disabled = $("#btnAssign").disabled || !S.sec;
  if (S.sec) $("#btnQuiz").textContent = S.created ? "أُنشئ — حمّل أسئلة جديدة لإنشاء غيره" : ($("#actKind").value === "homework" ? "إنشاء الواجب مخفيًّا" : "إنشاء الاختبار مخفيًّا");
}

/* ---------------------------------------------------------------- quiz submit */
async function createQuiz() {
  const settings = {
    name: $("#qName").value.trim(), open: $("#qOpen").value, close: $("#qClose").value,
    minutes: +$("#qMinutes").value, attempts: +$("#qAttempts").value, grademethod: $("#qGradeMethod").value,
    max_grade: parseFloat($("#qMax").value), gradepass: $("#qPass").value, mark: markAll(),
    shuffle_questions: $("#qShuffleQ").checked, shuffle_answers: $("#qShuffleA").checked, seb: $("#qSEB").checked,
  };
  $("#btnQuiz").disabled = true;
  try {
    const v = await runJob("/api/quiz", {courseid: S.course.id, section: +$("#qSection").value, settings, questions: S.questions});
    S.created = true;
    showQuizResult(v, settings);
    reloadSections();
    toast("اكتمل إنشاء الاختبار");
  } catch (e) { toast(e.message, true); }
  updateButtons();
}
function row(label, val, good) {
  const cls = good === undefined ? "" : good ? "ok" : "no";
  return `<tr><th>${label}</th><td class="${cls}">${val}</td></tr>`;
}
function showQuizResult(v, s) {
  const exp = S.questions.length;
  const box = $("#quizResult");
  box.hidden = false;
  box.innerHTML = `
    <h4>الاختبار كما حفظته المنصة</h4>
    <table class="vt">
      ${row("الاسم", esc(v.name))}
      ${row("الأسئلة", `${AR(v.questions)} من ${AR(exp)}`, +v.questions === exp)}
      ${row("الدرجة النهائية", AR(fmt(parseFloat(v.maxgrade))) + (v.sumgrades ? ` (مجموع الأسئلة ${AR(fmt(parseFloat(v.sumgrades)))})` : ""), Math.abs(parseFloat(v.maxgrade) - s.max_grade) < 1e-6)}
      ${row("يفتح", AR(v.open))}
      ${row("يغلق", AR(v.close))}
      ${row("المدة", v.minutes ? `${AR(v.minutes)} دقيقة` : "بلا حد")}
      ${row("المحاولات", v.attempts === "0" ? "غير محدود" : AR(v.attempts))}
      ${row("خلط الأسئلة", v.shuffle_questions ? "مفعّل" : "غير مفعّل", v.shuffle_questions === s.shuffle_questions)}
      ${row("خلط الخيارات", v.shuffle_answers ? "مفعّل" : "غير مفعّل", v.shuffle_answers === s.shuffle_answers)}
      ${row("المتصفح الآمن", v.seb ? "مطلوب" : "غير مطلوب", v.seb === s.seb)}
      ${row("الظهور للمتدربين", v.visible === "1" ? "ظاهر" : "مخفي")}
    </table>
    <div class="actions">
      <button class="btn btn-ok" id="btnShow">إظهار للمتدربين</button>
      <a class="link" href="${esc(v.url)}" target="_blank" rel="noopener">فتح الاختبار في المنصة</a>
    </div>`;
  $("#btnShow").onclick = async () => {
    if (!confirm("سيظهر الاختبار للمتدربين في صفحة المقرر. هل تريد المتابعة؟")) return;
    try { await runJob("/api/visibility", {cmid: v.cmid, visible: true}); $("#btnShow").replaceWith(Object.assign(document.createElement("span"), {className: "hint", textContent: "أصبح ظاهرًا للمتدربين."})); }
    catch (e) { toast(e.message, true); }
  };
  box.scrollIntoView({behavior: "smooth", block: "start"});
}

/* ---------------------------------------------------------------- assignment */
async function createAssign() {
  const settings = {
    name: $("#aName").value.trim(), intro: $("#aIntro").value, instructions: $("#aInstr").value,
    open: $("#aOpen").value, due: $("#aDue").value, cutoff: $("#aCutoff").value,
    max_grade: +$("#aMax").value, gradepass: $("#aPass").value, max_files: +$("#aFiles").value,
    max_attempts: +$("#aAttempts").value, allow_file: $("#aAllowFile").checked, allow_text: $("#aAllowText").checked,
    visible: $("#aVisible").checked,
  };
  if (settings.visible && !confirm("سيظهر الواجب للمتدربين فور إنشائه. هل تريد المتابعة؟")) return;
  const fd = new FormData();
  fd.append("data", JSON.stringify({courseid: S.course.id, section: +$("#aSection").value, settings}));
  for (const f of $("#aFilesInput").files) fd.append("files", f);
  $("#btnAssign").disabled = true;
  try {
    const v = await runJob("/api/assignment", fd, true);
    const box = $("#assignResult"); box.hidden = false;
    box.innerHTML = `<h4>الواجب كما حفظته المنصة</h4><table class="vt">
      ${row("العنوان", esc(v.name))}${row("يبدأ التسليم", AR(v.open || "—"))}${row("آخر موعد", AR(v.due || "—"))}
      ${row("الإغلاق النهائي", AR(v.cutoff || "—"))}${row("الدرجة القصوى", AR(v.max_grade ?? "—"))}
      ${row("تسليم ملف", v.file ? "نعم" : "لا")}${row("نص مباشر", v.text ? "نعم" : "لا")}
      ${row("الظهور للمتدربين", v.visible === "1" ? "ظاهر" : "مخفي")}</table>
      <div class="actions">${v.visible === "1" ? "" : `<button class="btn btn-ok" id="btnShowA">إظهار للمتدربين</button>`}
      <a class="link" href="${esc(v.url)}" target="_blank" rel="noopener">فتح الواجب في المنصة</a></div>`;
    const b = $("#btnShowA");
    if (b) b.onclick = async () => {
      if (!confirm("سيظهر الواجب للمتدربين. هل تريد المتابعة؟")) return;
      try { await runJob("/api/visibility", {cmid: v.cmid, visible: true}); b.replaceWith(Object.assign(document.createElement("span"), {className: "hint", textContent: "أصبح ظاهرًا للمتدربين."})); }
      catch (e) { toast(e.message, true); }
    };
    toast("اكتمل إنشاء الواجب");
  } catch (e) { toast(e.message, true); }
  updateButtons();
}

/* ---------------------------------------------------------------- grades */
async function exportGrades() {
  const ids = $$("#gradePick input:checked").map(i => +i.value);
  const names_only = $("input[name=gmode]:checked").value === "names";
  $("#btnGrades").disabled = true;
  try {
    const r = await runJob("/api/grades", {courseids: ids, names_only});
    const box = $("#gradesResult"); box.hidden = false;
    box.innerHTML = `<h4>جاهز: ${AR(r.rows)} متدربًا في ${AR(r.sheets)} ${r.sheets > 1 ? "أوراق" : "ورقة"}</h4>
      <p class="path">${esc(r.path)}</p>
      <div class="actions"><button class="btn btn-primary" id="btnReveal">إظهار في المجلد</button>
      <a class="link" href="/api/download?path=${encodeURIComponent(r.path)}">تنزيل نسخة</a></div>`;
    $("#btnReveal").onclick = () => api("/api/reveal", {path: r.path}).catch(e => toast(e.message, true));
    toast("حُفظ ملف Excel");
  } catch (e) { toast(e.message, true); }
  updateButtons();
}

/* ---------------------------------------------------------------- wiring */
function initDates() {
  const pad = n => String(n).padStart(2, "0");
  const local = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  const now = new Date(); now.setMinutes(Math.ceil(now.getMinutes() / 5) * 5, 0, 0);
  const close = new Date(now); close.setDate(close.getDate() + 1); close.setHours(23, 59);
  $("#qOpen").value = local(now); $("#qClose").value = local(close);
  $("#aOpen").value = local(now);
  const due = new Date(now); due.setDate(due.getDate() + 7); due.setHours(23, 59); $("#aDue").value = local(due);
}
function init() {
  initDates();
  $$(".tab").forEach(t => t.onclick = () => {
    $$(".tab").forEach(x => x.classList.toggle("active", x === t));
    $$(".panel").forEach(p => p.classList.toggle("active", p.id === "tab-" + t.dataset.tab));
  });
  $("#btnConnect").onclick = async () => {
    try { await runJob("/api/connect", {}); await refreshState(); }
    catch (e) { toast(e.message, true); }
  };
  $$(".source-switch .chip").forEach(c => c.onclick = () => {
    $$(".source-switch .chip").forEach(x => x.classList.toggle("active", x === c));
    $("#drop").hidden = c.dataset.src !== "file"; $("#paste").hidden = c.dataset.src !== "text";
  });
  const drop = $("#drop");
  $("#fileInput").onchange = e => e.target.files[0] && parseFile(e.target.files[0]);
  ["dragenter", "dragover"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", e => e.dataTransfer.files[0] && parseFile(e.dataTransfer.files[0]));
  $("#btnParseText").onclick = async () => {
    try { showParsed(await api("/api/parse", {text: $("#pasteText").value})); } catch (e) { toast(e.message, true); }
  };
  $("#markAll").oninput = renderQuestions;
  $("#qAttempts").onchange = () => { $("#gmWrap").hidden = $("#qAttempts").value === "1"; };
  for (const id of ["qName", "qOpen", "qClose", "qMinutes", "qMax", "qSEB"]) $("#" + id).addEventListener("input", renderChecks);
  $("#qConfirm").onchange = updateButtons;
  $("#btnQuiz").onclick = createQuiz;
  for (const id of ["aName", "aDue"]) $("#" + id).addEventListener("input", updateButtons);
  const ad = $("#aDrop");
  $("#aFilesInput").onchange = () => { $("#aFilesList").textContent = [...$("#aFilesInput").files].map(f => f.name).join("، ") || "اسحب الملفات هنا أو اضغط لاختيارها"; };
  ["dragenter", "dragover"].forEach(ev => ad.addEventListener(ev, e => { e.preventDefault(); ad.classList.add("over"); }));
  ["dragleave", "drop"].forEach(ev => ad.addEventListener(ev, e => { e.preventDefault(); ad.classList.remove("over"); }));
  ad.addEventListener("drop", e => { $("#aFilesInput").files = e.dataTransfer.files; $("#aFilesInput").onchange(); });
  $("#btnAssign").onclick = createAssign;
  $("#btnGrades").onclick = exportGrades;
  $("#haveTeacher").onclick = () => { $(".tab[data-tab=sections]").click(); toast("اختر قسم الاختبارات أو الواجبات ثم اسحب نسخة المدرب"); };
  $("#actKind").onchange = () => showKind($("#actKind").value);
  $("#toAssign").onclick = () => { $("#actKind").value = "assign"; showKind("assign"); };
  $("#btnSecReload").onclick = reloadSections;
  $$("input[name=qtype]").forEach(r => r.onchange = renderChecks);
  $$("input[name=tmode]").forEach(r => r.onchange = () => { const l = $("input[name=tmode]:checked").value === "link"; $("#tUrlWrap").hidden = !l; $("#tNewHint").hidden = l; updateButtons(); });
  for (const id of ["tName", "tUrl"]) $("#" + id).addEventListener("input", updateButtons);
  $("#btnTeams").onclick = createTeams;
  $("#btnFile").onclick = uploadFiles;
  const fd = $("#fDrop");
  $("#fInput").onchange = () => { $("#fList").textContent = [...$("#fInput").files].map(f => f.name).join("، ") || "اسحب الملفات هنا أو اضغط لاختيارها"; updateButtons(); };
  ["dragenter", "dragover"].forEach(ev => fd.addEventListener(ev, e => { e.preventDefault(); fd.classList.add("over"); }));
  ["dragleave", "drop"].forEach(ev => fd.addEventListener(ev, e => { e.preventDefault(); fd.classList.remove("over"); }));
  fd.addEventListener("drop", e => { $("#fInput").files = e.dataTransfer.files; $("#fInput").onchange(); });
  refreshState(); pollLog(); renderChecks();
  setInterval(refreshState, 4000);
}
init();
