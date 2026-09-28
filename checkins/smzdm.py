"""什么值得买每日签到 — 仅标准库。

需要 Secret:
  SMZDM_COOKIE   浏览器 Cookie（至少含 sess=）
                 多账号：一行一个，或 SMZDM_COOKIE_2、_3…

网页签到接口会弹验证码，这里走 App：
  POST https://user-api.smzdm.com/robot/token
  POST https://user-api.smzdm.com/checkin
"""
from __future__ import annotations

import hashlib
import json
import re
import time

from .http_util import get_text, post_form

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
INFO = "https://zhiyou.smzdm.com/user/info/jsonp_get_current"
ROBOT = "https://user-api.smzdm.com/robot/token"
CHECKIN = "https://user-api.smzdm.com/checkin"
SIGN_KEY = "apr1$AwP!wRRT$gJ/q.X24poeBInlUJC"
APP_SK = "ierkM0OZZbsuBKLoAgQ6OJneLMXBQXmzX+LXkNTuKch8Ui2jGlahuFyWIzBiDq/L"
APP_VER = "10.4.1"
APP_UA = "smzdm_android_V10.4.1 rv:841 (22021211RC;Android12;zh)smzdmapp"


def _cookie_map(cookie: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in cookie.split(";"):
        item = item.strip()
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        out[key.strip()] = value.strip()
    return out


def _headers(cookie: str) -> dict[str, str]:
    return {
        "Cookie": cookie,
        "User-Agent": UA,
        "Accept": "*/*",
        "Referer": "https://www.smzdm.com/",
        "Origin": "https://www.smzdm.com",
    }


def _loads(text: str) -> dict:
    text = text.strip()
    matched = re.search(r"^[^(]*\((.*)\)\s*;?\s*$", text, re.S)
    if matched:
        text = matched.group(1)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _get(url: str, cookie: str) -> dict:
    stamp = int(time.time() * 1000)
    status, text = get_text(f"{url}?_={stamp}", headers=_headers(cookie), timeout=20)
    return _loads(text)


def _app_sign(form: dict[str, str]) -> str:
    parts = []
    for key, value in sorted(form.items()):
        if key == "sign":
            continue
        text = str(value).replace(" ", "")
        if text:
            parts.append(f"{key}={text}")
    payload = "&".join(parts) + f"&key={SIGN_KEY}"
    return hashlib.md5(payload.encode()).hexdigest().upper()


def _app_headers(cookie: str) -> dict[str, str]:
    return {
        "Cookie": cookie,
        "User-Agent": APP_UA,
        "Accept": "*/*",
    }


def _app_post(url: str, form: dict[str, str], cookie: str) -> dict:
    body = {k: v for k, v in form.items() if v != ""}
    body["sign"] = _app_sign(body)
    status, text = post_form(url, body, headers=_app_headers(cookie), timeout=20)
    return _loads(text)


def _run_one(cookie: str) -> list[dict]:
    keys = _cookie_map(cookie)
    if not keys.get("sess"):
        return [{"ok": False, "msg": "什么值得买: Cookie 缺少 sess，请重新抓取 SMZDM_COOKIE"}]

    info = _get(INFO, cookie)
    if info.get("error_code") not in (0, "0", None) and not info.get("nickname"):
        return [{"ok": False, "msg": "什么值得买: Cookie 失效，请重新登录"}]
    if not info.get("nickname") and not info.get("smzdm_id"):
        return [{"ok": False, "msg": "什么值得买: Cookie 未登录或已过期，请重新登录"}]
    who = str(info.get("nickname") or info.get("smzdm_id") or "什么值得买")
    checkin = info.get("checkin") if isinstance(info.get("checkin"), dict) else {}
    if checkin.get("has_checkin"):
        days = checkin.get("daily_checkin_num") or checkin.get("checkin_num")
        extra = f"，连签 {days} 天" if days not in (None, "") else ""
        return [{"ok": True, "msg": f"什么值得买: {who} 今日已签到{extra}"}]

    ts = str(int(time.time() * 1000))
    robot = _app_post(ROBOT, {"f": "android", "v": APP_VER, "weixin": "1", "time": ts}, cookie)
    token = ""
    if isinstance(robot.get("data"), dict):
        token = str(robot["data"].get("token") or "")
    if not token:
        token = keys.get("sess", "")
    ts = str(int(time.time() * 1000))
    data = _app_post(
        CHECKIN,
        {
            "f": "android",
            "v": APP_VER,
            "sk": APP_SK,
            "weixin": "1",
            "time": ts,
            "token": token,
        },
        cookie,
    )
    msg = str(data.get("error_msg") or data.get("msg") or "")
    inner = data.get("data") if isinstance(data.get("data"), dict) else {}
    days = inner.get("daily_num") or inner.get("checkin_num")
    add_point = inner.get("cpoints") or inner.get("add_point")
    parts = []
    if add_point not in (None, "", "0"):
        parts.append(f"+{add_point}积分")
    if days not in (None, ""):
        parts.append(f"连签{days}天")
    extra = "，" + " ".join(parts) if parts else ""
    if data.get("error_code") in (0, "0") or "成功" in msg or "已签" in msg:
        return [{"ok": True, "msg": f"什么值得买: {who} 签到成功{extra}"}]
    if "登录" in msg or "cookie" in msg.lower():
        return [{"ok": False, "msg": f"什么值得买: {who} Cookie 失效，请重新登录"}]
    return [{"ok": False, "msg": f"什么值得买: {who} {msg or '签到失败'}"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["SMZDM_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 SMZDM_COOKIE"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        results.extend(tag(_run_one(cookie), index, len(cookies)))
    return results
