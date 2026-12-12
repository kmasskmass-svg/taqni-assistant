"""قراءة أسئلة الاختبار من ملف Word أو من نص ملصوق.

الصيغ المدعومة لكل سؤال:
    1- نص السؤال
    أ- خيار   ب- خيار   ج- خيار   د- خيار      (في سطر واحد أو أسطر متعددة)

طرق تحديد الإجابة الصحيحة (أيٌّ منها):
    * أن يكون الخيار الصحيح بخط عريض أو مظلَّلًا أو مسطَّرًا أو ملوَّنًا في ملف Word
    * علامة ✓ أو ✔ أو * أو ← أو (صحيح) بجانب الخيار الصحيح
    * مفتاح إجابة في آخر الملف:  مفتاح الإجابة: 1د 2ب 3أ ...
    * نجمة قبل حرف الخيار الصحيح:  *ب- ...
    * سؤال صح/خطأ: خياران  أ- صح  ب- خطأ  مع نجمة قبل الصحيح، أو  ← صح  في آخر العبارة
    * سؤال مقالي: نص السؤال ثم الإجابة النموذجية بين قوسين في آخره

درجة السؤال (اختياري): (درجتان) أو (2 درجة) أو [2] في سطر السؤال.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
LETTERS = ["أ", "ب", "ج", "د", "هـ", "و"]
LETTER_ALIASES = {"ا": "أ", "إ": "أ", "آ": "أ", "أ": "أ", "ب": "ب", "ج": "ج", "د": "د", "ه": "هـ", "هـ": "هـ", "و": "و",
                  "a": "أ", "b": "ب", "c": "ج", "d": "د", "e": "هـ", "A": "أ", "B": "ب", "C": "ج", "D": "د", "E": "هـ"}

Q_START = re.compile(r"^\s*(?:س\s*)?(\d{1,3})\s*[-–—ـ.)\]:/]\s*(.*)$")
OPT_SPLIT = re.compile(r"(?:^|\s)(\*?)\s*(هـ|[أابجدهوabcdeABCDE])\s*[-–—ـ.)]\s*")
MARK_CHARS = re.compile(r"\s*(?:[✓✔☑*]|←\s*(?:الصحيحة|الصحيح|صحيحة|صحيح)?|\((?:صحيح|صحيحة|الإجابة)\))\s*$")
TF_TRUE = re.compile(r"(?:←|=>|:)?\s*\(?\s*(صح|صحيح|صحيحة|True|T)\s*\)?\s*[.]?\s*$")
TF_FALSE = re.compile(r"(?:←|=>|:)?\s*\(?\s*(خطأ|خاطئ|خاطئة|False|F)\s*\)?\s*[.]?\s*$")
KEY_LINE = re.compile(r"^\s*(مفتاح\s*(?:ال)?إجاب[ةه]|الإجابات\s*الصحيحة|answer\s*key)", re.I)
KEY_PAIR = re.compile(r"(\d{1,3})\s*[-–:=]?\s*(هـ|[أابجدهوabcdeABCDE]|صح|خطأ)")
MARK_PATTERNS = [
    (re.compile(r"\((\d+(?:\.\d+)?)\s*(?:درجة|درجات|د)\)"), None),
    (re.compile(r"\((درجة|درجة واحدة)\)"), 1.0),
    (re.compile(r"\((درجتان|درجتين)\)"), 2.0),
    (re.compile(r"\[(\d+(?:\.\d+)?)\]"), None),
]
TYPE_HINT = re.compile(r"\((?:اختيار من متعدد|اختر|صح\s*/\s*خطأ|صح أو خطأ)[^)]*\)")


@dataclass
class Question:
    number: int
    text: str
    kind: str = "multichoice"          # multichoice | truefalse | essay
    options: list[str] = field(default_factory=list)
    correct: int | None = None          # index in options; for truefalse 0=صح 1=خطأ
    mark: float | None = None
    answer: str | None = None           # الإجابة النموذجية للسؤال المقالي
    warnings: list[str] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


@dataclass
class Segment:
    """جزء من نص فقرة مع معلومة: هل هو مميَّز (عريض/مظلل/مسطر/ملون)."""
    text: str
    marked: bool = False


def _norm(s: str) -> str:
    return re.sub(r"[ \t ‏‎]+", " ", s.translate(AR_DIGITS)).strip()


def _extract_mark(text: str) -> tuple[str, float | None]:
    for pat, fixed in MARK_PATTERNS:
        m = pat.search(text)
        if m:
            val = fixed if fixed is not None else float(m.group(1))
            return (text[:m.start()] + text[m.end():]).strip(), val
    # قوس فيه نوع السؤال ودرجته معًا: (اختيار من متعدد – درجتان)
    for m in re.finditer(r"\(([^)]*)\)", text):
        inner = m.group(1)
        if len(inner) > 30:
            continue
        val = None
        n = re.search(r"(\d+(?:\.\d+)?)\s*(?:درجة|درجات)", inner)
        if n:
            val = float(n.group(1))
        elif re.search(r"درجتان|درجتين", inner):
            val = 2.0
        elif re.search(r"(?:^|[\s–-])درجة(?:\s*واحدة)?\s*$", inner):
            val = 1.0
        if val is not None:
            return (text[:m.start()] + text[m.end():]).strip(), val
    return text, None


# ---------------------------------------------------------------- Word reading
def paragraphs_from_docx(path: str) -> list[list[Segment]]:
    import docx
    from docx.shared import RGBColor  # noqa: F401

    d = docx.Document(path)
    out: list[list[Segment]] = []

    def run_marked(run) -> bool:
        f = run.font
        if run.bold or f.bold:
            return True
        if f.highlight_color is not None:
            return True
        if run.underline:
            return True
        try:
            c = f.color.rgb if f.color is not None and f.color.type is not None else None
            if c is not None and str(c) not in ("000000", "auto"):
                return True
        except Exception:
            pass
        # تظليل الخلفية (shading)
        rpr = run._element.rPr
        if rpr is not None and rpr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}shd") is not None:
            return True
        return False

    def add_par(p):
        segs = [Segment(r.text, run_marked(r)) for r in p.runs if r.text]
        # فقرة كلها عريضة (عنوان أو سؤال) لا تعني إجابة: نعلّمها غير مميزة
        if segs and all(s.marked for s in segs if s.text.strip()):
            segs = [Segment(s.text, False) for s in segs]
        if segs:
            out.append(segs)

    for block in d.element.body.iterchildren():
        tag = block.tag.rsplit("}", 1)[-1]
        if tag == "p":
            add_par(docx.text.paragraph.Paragraph(block, d))
        elif tag == "tbl":
            t = docx.table.Table(block, d)
            for row in t.rows:
                for cell in row.cells:
                    for p in cell.paragraphs:
                        add_par(p)
    return out


def paragraphs_from_text(text: str) -> list[list[Segment]]:
    return [[Segment(line)] for line in text.splitlines() if line.strip()]


# ---------------------------------------------------------------- parsing
def _split_options(segments: list[Segment]) -> list[tuple[str, str, bool]]:
    """يقسم سطر الخيارات إلى (حرف، نص، مميَّز؟)."""
    full = ""
    marks: list[bool] = []
    for s in segments:
        t = s.text.translate(AR_DIGITS)
        full += t
        marks.extend([s.marked] * len(t))
    res = []
    matches = list(OPT_SPLIT.finditer(full))
    for i, m in enumerate(matches):
        start, end = m.end(), matches[i + 1].start() if i + 1 < len(matches) else len(full)
        raw = full[start:end]
        marked_chars = [marks[k] for k in range(start, end) if not full[k].isspace()]
        is_marked = bool(m.group(1)) or (bool(marked_chars) and sum(marked_chars) / len(marked_chars) > 0.6)
        res.append((LETTER_ALIASES.get(m.group(2), m.group(2)), raw, is_marked))
    return res


def parse(paragraphs: list[list[Segment]]) -> dict:
    questions: list[Question] = []
    key: dict[int, str] = {}
    in_key = False
    preamble: list[str] = []

    for segs in paragraphs:
        line = _norm("".join(s.text for s in segs))
        if not line:
            continue
        if KEY_LINE.search(line):
            in_key = True
        if in_key:
            for n, v in KEY_PAIR.findall(line):
                key[int(n)] = LETTER_ALIASES.get(v, v)
            continue

        qm = Q_START.match(line)
        opts = _split_options(segs)
        starts_with_option = bool(opts) and OPT_SPLIT.match(" " + line) is not None and OPT_SPLIT.match(" " + line).start() == 0

        if qm and not starts_with_option:
            text, mark = _extract_mark(qm.group(2))
            text = TYPE_HINT.sub("", text).strip()
            q = Question(number=int(qm.group(1)), text=text, mark=mark)
            # خيارات في سطر السؤال نفسه؟
            inline = _split_options(segs)
            if len(inline) >= 2:
                first = OPT_SPLIT.search(text)
                if first:
                    q.text = text[: first.start()].strip()
                for letter, raw, marked in inline:
                    _add_option(q, raw, marked)
            questions.append(q)
            continue

        if questions and len(opts) >= 1 and starts_with_option:
            for letter, raw, marked in opts:
                _add_option(questions[-1], raw, marked)
            continue

        if questions and not questions[-1].options:
            # تكملة نص السؤال
            questions[-1].text = (questions[-1].text + " " + line).strip()
        elif not questions:
            preamble.append(line)

    # تحديد النوع والإجابة
    for q in questions:
        if not q.options:
            m_true, m_false = TF_TRUE.search(q.text), TF_FALSE.search(q.text)
            m_essay = re.search(r"\(([^()]+)\)\s*[.؟?]?\s*$", q.text)
            if m_true or m_false:
                q.kind = "truefalse"
                q.options = ["صح", "خطأ"]
                if m_true:
                    q.correct, q.text = 0, q.text[: m_true.start()].rstrip(" ←:.")
                else:
                    q.correct, q.text = 1, q.text[: m_false.start()].rstrip(" ←:.")
            else:
                # مقالي: السؤال ثم الإجابة النموذجية بين قوسين
                q.kind = "essay"
                if m_essay:
                    q.answer = m_essay.group(1).strip()
                    q.text = q.text[: m_essay.start()].rstrip()
                else:
                    q.warnings.append("سؤال مقالي بلا إجابة نموذجية بين قوسين")
        elif len(q.options) == 2 and set(o.strip(" .،") for o in q.options) <= {"صح", "خطأ", "صحيح", "خاطئ"}:
            q.kind = "truefalse"
            q.correct = None if q.correct is None else (0 if q.options[q.correct].strip().startswith("صح") else 1)
            q.options = ["صح", "خطأ"]
        if q.number in key:
            v = key[q.number]
            if q.kind == "truefalse":
                q.correct = 0 if v == "صح" else 1 if v == "خطأ" else q.correct
            elif v in LETTERS and LETTERS.index(v) < len(q.options):
                q.correct = LETTERS.index(v)
        if q.kind == "multichoice" and len(q.options) < 2:
            q.warnings.append("عدد الخيارات أقل من اثنين")
        if q.correct is None and q.kind != "essay":
            q.warnings.append("لم تُحدَّد الإجابة الصحيحة")
        q.text = q.text.strip()

    nums = [q.number for q in questions]
    issues = []
    if nums and nums != list(range(nums[0], nums[0] + len(nums))):
        issues.append("ترقيم الأسئلة غير متسلسل؛ راجع أن كل سؤال قُرئ صحيحًا.")
    return {"questions": [q.to_dict() for q in questions], "issues": issues, "preamble": preamble[:3]}


def _add_option(q: Question, raw: str, marked: bool):
    text = raw.strip()
    has_sign = bool(MARK_CHARS.search(text))
    if has_sign:
        text = MARK_CHARS.sub("", text).strip()
    q.options.append(text)
    if (has_sign or marked) and q.correct is None:
        q.correct = len(q.options) - 1
    elif (has_sign or marked) and q.correct is not None:
        q.warnings.append("أكثر من خيار مميَّز؛ اعتُمد الأول")


def parse_docx(path: str) -> dict:
    return parse(paragraphs_from_docx(path))


def parse_text(text: str) -> dict:
    return parse(paragraphs_from_text(text))
