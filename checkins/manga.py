"""哔哩哔哩漫画每日签到 — 仅标准库。

需要 Secret:
  MANGA_COOKIE   浏览器 Cookie（至少含 SESSDATA=）
                 多账号：一行一个，或 MANGA_COOKIE_2、_3…

接口:
  POST https://manga.bilibili.com/twirp/activity.v1.Activity/ClockIn
  POST https://manga.bilibili.com/twirp/activity.v1.Activity/GetClockInInfo
"""
from __future__ import annotations

import json

from .http_util import get_text, post_form

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
CLOCK_IN = "https://manga.bilibili.com/twirp/activity.v1.Activity/ClockIn"
CLOCK_INFO = "https://manga.bilibili.com/twirp/activity.v1.Activity/GetClockInInfo"
NAV = "https://api.bilibili.com/x/web-interface/nav"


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
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://manga.bilibili.com",
        "Referer": "https://manga.bilibili.com/",
    }


def _loads(text: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _username(cookie: str) -> str:
    status, text = get_text(NAV, headers=_headers(cookie), timeout=20)
    data = _loads(text).get("data")
    if not isinstance(data, dict):
        return ""
    if data.get("isLogin") is False:
        return ""
    return str(data.get("uname") or data.get("mid") or "")


def _clock_info(cookie: str) -> dict:
    status, text = post_form(CLOCK_INFO, {}, headers=_headers(cookie), timeout=20)
    return _loads(text)


def _run_one(cookie: str) -> list[dict]:
    if "SESSDATA=" not in cookie and "SESSDATA" not in _cookie_map(cookie):
        return [{"ok": False, "msg": "哔哩漫画: Cookie 缺少 SESSDATA，请重新抓取 MANGA_COOKIE"}]
    who = _username(cookie) or "哔哩漫画"
    if who == "哔哩漫画":
        info = _clock_info(cookie)
        if info.get("code") not in (0, "0"):
            return [{"ok": False, "msg": "哔哩漫画: Cookie 未登录或已过期，请重新登录"}]

    status, text = post_form(
        CLOCK_IN,
        {"platform": "android"},
        headers=_headers(cookie),
        timeout=20,
    )
    data = _loads(text)
    code = data.get("code")
    msg = str(data.get("msg") or "")
    info = _clock_info(cookie)
    info_data = info.get("data") if isinstance(info.get("data"), dict) else {}
    days = info_data.get("day_count")
    days_s = f"，累计 {days} 天" if days not in (None, "") else ""

    if code in (0, "0"):
        return [{"ok": True, "msg": f"哔哩漫画: {who} 签到成功{days_s}"}]
    if "duplicate" in msg or code in ("invalid_argument", 1, "1"):
        return [{"ok": True, "msg": f"哔哩漫画: {who} 今日已签到{days_s}"}]
    if "登录" in msg or code in (-101, "-101", 401, "401"):
        return [{"ok": False, "msg": f"哔哩漫画: {who} Cookie 失效，请重新登录"}]
    detail = msg or json.dumps(data, ensure_ascii=False)[:160] or f"HTTP {status}"
    return [{"ok": False, "msg": f"哔哩漫画: {who} 签到失败 {detail}"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["MANGA_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 MANGA_COOKIE"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        results.extend(tag(_run_one(cookie), index, len(cookies)))
    return results
