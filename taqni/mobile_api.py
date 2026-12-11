"""القراءة عبر خدمة تطبيق الجوال في منصة تقني (Moodle Web Services).

الحصول على الرمز (token) يتم بالطريقة نفسها التي يستعملها تطبيق Moodle للجوال:
بعد أن يسجّل المدرب الدخول في المتصفح، نطلب
    /admin/tool/mobile/launch.php?service=moodle_mobile_app&passport=...&urlscheme=moodlemobile
فتعيد المنصة توجيهًا إلى  moodlemobile://token=<base64>  نستخرج منه الرمز.
الرمز يبقى في الذاكرة فقط ولا يُحفظ على القرص.
"""
from __future__ import annotations

import base64
import random
import re

import requests


class MobileAPIError(Exception):
    pass


class MobileAPI:
    def __init__(self, site: str):
        self.site = site.rstrip("/")
        self.token: str | None = None
        self.userid: int | None = None
        self.fullname: str | None = None

    # ------------------------------------------------------------ token
    def launch_url(self) -> str:
        passport = f"{random.random() * 1000:.6f}"
        return (f"{self.site}/admin/tool/mobile/launch.php?service=moodle_mobile_app"
                f"&passport={passport}&urlscheme=moodlemobile")

    @staticmethod
    def token_from_redirect(text: str) -> str | None:
        m = re.search(r"moodlemobile://token=([A-Za-z0-9+/=_-]+)", text or "")
        if not m:
            return None
        raw = m.group(1)
        raw += "=" * (-len(raw) % 4)
        try:
            decoded = base64.b64decode(raw).decode("utf-8", "ignore")
        except Exception:
            return None
        parts = decoded.split(":::")
        return parts[1] if len(parts) >= 2 and parts[1] else None

    def set_token(self, token: str):
        self.token = token
        info = self.call("core_webservice_get_site_info")
        self.userid = info.get("userid")
        self.fullname = info.get("fullname")

    # ------------------------------------------------------------ calls
    def call(self, fn: str, **params):
        if not self.token:
            raise MobileAPIError("لا يوجد رمز اتصال بعد")
        data = {"wstoken": self.token, "wsfunction": fn, "moodlewsrestformat": "json"}
        data.update(_flatten(params))
        r = requests.post(f"{self.site}/webservice/rest/server.php", data=data, timeout=60)
        r.raise_for_status()
        j = r.json()
        if isinstance(j, dict) and j.get("exception"):
            raise MobileAPIError(f"{fn}: {j.get('message') or j.get('errorcode')}")
        return j

    def courses(self) -> list[dict]:
        res = self.call("core_enrol_get_users_courses", userid=self.userid)
        return [{"id": c["id"], "fullname": c.get("fullname", ""), "shortname": c.get("shortname", ""),
                 "category": c.get("category")} for c in res]

    def participants(self, courseid: int) -> list[dict]:
        users = self.call("core_enrol_get_enrolled_users", courseid=courseid,
                          options=[{"name": "userfields", "value": "id,fullname,idnumber,username,email,roles"}])
        out = []
        for u in users:
            roles = [r.get("shortname") for r in u.get("roles", [])]
            if roles and "student" not in roles:
                continue
            out.append({"id": u["id"], "fullname": u.get("fullname", ""),
                        "idnumber": u.get("idnumber") or u.get("username") or "", "email": u.get("email", "")})
        out.sort(key=lambda x: x["fullname"])
        return out

    def grades(self, courseid: int) -> dict:
        """يعيد {items:[{name,max}], total_max, rows:[{userid, fullname, idnumber, grades[], total}]}"""
        res = self.call("gradereport_user_get_grade_items", courseid=courseid, userid=0)
        usergrades = res.get("usergrades", [])
        items_order: list[tuple[int, str, float | None]] = []
        total_max = None
        rows = []
        for ug in usergrades:
            for gi in ug.get("gradeitems", []):
                if gi.get("itemtype") in ("mod", "manual"):
                    key = (gi["id"], gi.get("itemname") or "", gi.get("grademax"))
                    if key not in items_order:
                        items_order.append(key)
                elif gi.get("itemtype") == "course":
                    total_max = gi.get("grademax")
        for ug in usergrades:
            by_id = {gi["id"]: gi for gi in ug.get("gradeitems", [])}
            grades = []
            for iid, _, _ in items_order:
                g = by_id.get(iid, {}).get("graderaw")
                grades.append(round(g, 2) if isinstance(g, (int, float)) else None)
            total = next((gi.get("graderaw") for gi in ug.get("gradeitems", []) if gi.get("itemtype") == "course"), None)
            rows.append({"userid": ug.get("userid"), "fullname": ug.get("userfullname", ""),
                         "idnumber": ug.get("useridnumber") or "", "grades": grades,
                         "total": round(total, 2) if isinstance(total, (int, float)) else None})
        rows.sort(key=lambda x: x["fullname"])
        return {"items": [{"id": i, "name": n, "max": m} for i, n, m in items_order],
                "total_max": total_max, "rows": rows}


def _flatten(params: dict, prefix: str = "") -> dict:
    out = {}
    for k, v in params.items():
        key = f"{prefix}[{k}]" if prefix else k
        if isinstance(v, dict):
            out.update(_flatten(v, key))
        elif isinstance(v, list):
            for i, item in enumerate(v):
                if isinstance(item, dict):
                    out.update(_flatten(item, f"{key}[{i}]"))
                else:
                    out[f"{key}[{i}]"] = item
        elif v is not None:
            out[key] = v
    return out
