"""بناء ملف أسئلة Moodle XML (الصيغة التي نجح استيرادها في منصة تقني)."""
from __future__ import annotations

from html import escape


def _p(text: str) -> str:
    return f'<![CDATA[<p dir="rtl" style="text-align:right">{escape(text)}</p>]]>'


def build_xml(questions: list[dict], default_mark: float = 1.0, shuffle_answers: bool = True) -> str:
    out = ['<?xml version="1.0" encoding="UTF-8"?>', "<quiz>"]
    for i, q in enumerate(questions, 1):
        mark = q.get("mark") or default_mark
        name = f"س{i:02d} - {q['text'][:60]}"
        if q.get("kind") == "essay":
            out.append(
                f'<question type="essay"><name><text>{escape(name)}</text></name>'
                f'<questiontext format="html"><text>{_p(q["text"])}</text></questiontext>'
                f'<generalfeedback format="html"><text></text></generalfeedback>'
                f"<defaultgrade>{mark:g}</defaultgrade><penalty>0</penalty><hidden>0</hidden>"
                "<responseformat>editor</responseformat><responserequired>1</responserequired>"
                "<responsefieldlines>8</responsefieldlines><attachments>0</attachments><attachmentsrequired>0</attachmentsrequired>"
                f'<graderinfo format="html"><text>{_p(q.get("answer") or "")}</text></graderinfo>'
                '<responsetemplate format="html"><text></text></responsetemplate>'
                "</question>"
            )
            continue
        if q.get("correct") is None:
            raise ValueError(f"السؤال {i} بلا إجابة صحيحة")
        if q.get("kind") == "truefalse":
            true_frac, false_frac = (100, 0) if q["correct"] == 0 else (0, 100)
            out.append(
                f'<question type="truefalse"><name><text>{escape(name)}</text></name>'
                f'<questiontext format="html"><text>{_p(q["text"])}</text></questiontext>'
                f'<generalfeedback format="html"><text></text></generalfeedback>'
                f"<defaultgrade>{mark:g}</defaultgrade><penalty>1</penalty><hidden>0</hidden>"
                f'<answer fraction="{true_frac}" format="moodle_auto_format"><text>true</text><feedback format="html"><text></text></feedback></answer>'
                f'<answer fraction="{false_frac}" format="moodle_auto_format"><text>false</text><feedback format="html"><text></text></feedback></answer>'
                "</question>"
            )
            continue
        parts = [
            f'<question type="multichoice"><name><text>{escape(name)}</text></name>',
            f'<questiontext format="html"><text>{_p(q["text"])}</text></questiontext>',
            '<generalfeedback format="html"><text></text></generalfeedback>',
            f"<defaultgrade>{mark:g}</defaultgrade><penalty>0</penalty><hidden>0</hidden>",
            f"<single>true</single><shuffleanswers>{'true' if shuffle_answers else 'false'}</shuffleanswers>",
            "<answernumbering>abc</answernumbering>",
        ]
        for j, opt in enumerate(q["options"]):
            frac = 100 if j == q["correct"] else 0
            parts.append(
                f'<answer fraction="{frac}" format="html"><text>{_p(opt)}</text>'
                '<feedback format="html"><text></text></feedback></answer>'
            )
        parts.append("</question>")
        out.append("".join(parts))
    out.append("</quiz>")
    return "\n".join(out)
