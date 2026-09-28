"""小黑盒每日签到 — 仅标准库。

需要 Secret:
  HEYBOX_COOKIE   浏览器 Cookie（至少含 pkey=）
                  多账号：一行一个，或 HEYBOX_COOKIE_2、_3…

走网页端签名：GET /task/sign_v3/sign
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
from urllib.parse import unquote, urlencode

from .http_util import get_text

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
API = "https://api.xiaoheihe.cn"
WEB_VERSION = "999.0.4"
ALPHABET = "AB45STUVWZEFGJ6CH01D237IXYPQRKLMN89"
PATH_SIGN = "/task/sign_v3/sign"
PATH_STATE = "/task/sign_v3/get_sign_state"
PATH_SIGN_OLD = "/task/sign/"


def _cookie_map(cookie: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in cookie.split(";"):
        item = item.strip()
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        out[key.strip()] = value.strip()
    return out


def _pick(cookie: str, key: str) -> str:
    return _cookie_map(cookie).get(key, "")


def _md5(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def _heybox_id(pkey: str) -> str:
    encoded = unquote(pkey)
    compact = encoded.rstrip("_") or encoded
    padded = compact + "=" * ((4 - len(compact) % 4) % 4)
    raw = padded.replace("-", "+").replace("_", "/")
    try:
        plain = base64.b64decode(raw).decode("utf-8", "replace")
    except Exception:
        return ""
    matched = re.search(r"_(\d{5,})", plain)
    return matched.group(1) if matched else ""


def _mul2(value: int) -> int:
    value &= 255
    if value & 128:
        return ((value << 1) ^ 27) & 255
    return (value << 1) & 255


def _mix_x(value: int) -> int:
    return _mul2(value) ^ value


def _mix_k(value: int) -> int:
    return _mix_x(_mul2(value))


def _mix_c(value: int) -> int:
    return _mix_k(_mix_x(_mul2(value)))


def _mix_s(value: int) -> int:
    return _mix_c(value) ^ _mix_k(value) ^ _mix_x(value)


def _mix_array(values: list[int]) -> list[int]:
    a, b, c, d = values
    return [
        _mix_s(a) ^ _mix_c(b) ^ _mix_k(c) ^ _mix_x(d),
        _mix_x(a) ^ _mix_s(b) ^ _mix_c(c) ^ _mix_k(d),
        _mix_k(a) ^ _mix_x(b) ^ _mix_s(c) ^ _mix_c(d),
        _mix_c(a) ^ _mix_k(b) ^ _mix_x(c) ^ _mix_s(d),
    ]


def _remap(text: str, alphabet: str) -> str:
    return "".join(alphabet[ord(ch) % len(alphabet)] for ch in text)


def _interleave(parts: list[str]) -> str:
    out = []
    longest = max(len(part) for part in parts)
    for index in range(longest):
        for part in parts:
            if index < len(part):
                out.append(part[index])
    return "".join(out)


def _normalize_path(path: str) -> str:
    return "/" + "/".join(p for p in path.split("/") if p) + "/"


def _web_hkey(path: str, time_sec: int, nonce: str) -> str:
    time_part = _remap(str(time_sec), ALPHABET[:-2])
    path_part = _remap(_normalize_path(path), ALPHABET)
    nonce_part = _remap(nonce, ALPHABET)
    mixed = _interleave([time_part, path_part, nonce_part])[:20]
    digest = _md5(mixed)
    codes = [ord(ch) for ch in digest[-6:]]
    codes[:4] = _mix_array(codes[:4])
    mixed_sum = sum(codes) % 100
    suffix = f"{mixed_sum:02d}"
    return _remap(digest[:5], ALPHABET[:-4]) + suffix


def _web_nonce() -> str:
    raw = f"{time.time_ns()}{os.urandom(8).hex()}"
    return _md5(raw).upper()


def _old_hkey(path: str, time_sec: int) -> str:
    clean = path.rstrip("/")
    first = _md5(f"{clean}/bfhdkud_time={time_sec}")
    first = first.replace("a", "app").replace("0", "app")
    return _md5(first)[:10]


def _headers(cookie: str) -> dict[str, str]:
    return {
        "Cookie": cookie,
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://www.xiaoheihe.cn",
        "Referer": "https://www.xiaoheihe.cn/",
        "X-Requested-With": "XMLHttpRequest",
    }


def _loads(text: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _get(path: str, cookie: str, extra: dict[str, str] | None = None, *, old: bool = False) -> tuple[int, dict]:
    now = int(time.time())
    nonce = _web_nonce()
    query = {
        "app": "heybox",
        "os_type": "web",
        "x_app": "heybox_website",
        "x_client_type": "web",
        "x_os_type": "Windows",
        "client_type": "web",
        "web_version": "3.0",
        "heybox_id": _heybox_id(_pick(cookie, "pkey")),
        "version": WEB_VERSION,
        "hkey": _old_hkey(path, now) if old else _web_hkey(path, now + 1, nonce),
        "_time": str(now),
        "nonce": nonce,
    }
    if extra:
        query.update({k: v for k, v in extra.items() if v})
    url = f"{API}{path}?{urlencode(query)}"
    status, text = get_text(url, headers=_headers(cookie), timeout=20)
    return status, _loads(text)


def _summarize(result: dict, fallback: str) -> str:
    parts = []
    coin = result.get("sign_in_coin")
    exp = result.get("sign_in_exp")
    streak = result.get("sign_in_streak")
    if coin not in (None, "", 0, "0"):
        parts.append(f"+{coin}H币")
    if exp not in (None, "", 0, "0"):
        parts.append(f"+{exp}经验")
    if streak not in (None, ""):
        parts.append(f"连签{streak}天")
    return " ".join(parts) if parts else fallback


def _sign_task(list_payload: dict) -> dict:
    result = list_payload.get("result") if isinstance(list_payload.get("result"), dict) else {}
    for group in result.get("task_list") or []:
        if not isinstance(group, dict):
            continue
        for task in group.get("tasks") or []:
            if isinstance(task, dict) and task.get("type") == "sign":
                return task
    return {}


def _username(list_payload: dict, fallback: str) -> str:
    result = list_payload.get("result") if isinstance(list_payload.get("result"), dict) else {}
    user = result.get("user") if isinstance(result.get("user"), dict) else {}
    return str(user.get("username") or fallback)


def _run_one(cookie: str) -> list[dict]:
    if not _pick(cookie, "pkey"):
        return [{"ok": False, "msg": "小黑盒: Cookie 缺少 pkey，请重新抓取 HEYBOX_COOKIE"}]
    hid = _heybox_id(_pick(cookie, "pkey"))
    who = hid or "小黑盒"

    status, listed = _get("/task/list_v2/", cookie)
    st = str(listed.get("status") or "")
    msg = str(listed.get("msg") or "")
    if st in ("login", "relogin") or "登录" in msg:
        return [{"ok": False, "msg": f"小黑盒: {who} Cookie 失效，请重新登录"}]
    if st != "ok":
        return [{"ok": False, "msg": f"小黑盒: {who} 读任务失败 {msg or f'HTTP {status}'}"}]

    who = _username(listed, who)
    task = _sign_task(listed)
    streak = task.get("sign_in_streak")
    streak_s = f"，连签 {streak} 天" if streak not in (None, "") else ""
    if str(task.get("state") or "") == "finish":
        return [{"ok": True, "msg": f"小黑盒: {who} 今日已签到{streak_s}"}]

    status, signed = _get(PATH_SIGN, cookie)
    result = signed.get("result") if isinstance(signed.get("result"), dict) else {}
    state = str(result.get("state") or "")
    st = str(signed.get("status") or "")
    msg = str(signed.get("msg") or signed.get("message") or "")
    if state == "ignore" or st == "ok" or "已签" in msg:
        extra = _summarize(result, "签到成功")
        return [{"ok": True, "msg": f"小黑盒: {who} {extra}"}]

    status, listed = _get("/task/list_v2/", cookie)
    task = _sign_task(listed)
    if str(task.get("state") or "") == "finish":
        streak = task.get("sign_in_streak")
        streak_s = f"，连签 {streak} 天" if streak not in (None, "") else ""
        return [{"ok": True, "msg": f"小黑盒: {who} 签到成功{streak_s}"}]
    detail = msg or "网页端无法完成签到"
    return [{"ok": False, "msg": f"小黑盒: {who} 签到失败 {detail}"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["HEYBOX_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 HEYBOX_COOKIE"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        results.extend(tag(_run_one(cookie), index, len(cookies)))
    return results
