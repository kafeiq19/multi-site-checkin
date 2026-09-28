"""哔咔漫画每日打卡 — 仅标准库。

需要 Secret:
  PICA_AUTH   邮箱和密码，一行一个账号：
              email,password
              或 JSON {"email":"...","password":"..."}
              多账号：多行，或 PICA_AUTH_2、_3…
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid

from .http_util import get_text, post_json

API = "https://picaapi.picacomic.com"
API_KEY = "C69BAF41DA5ABD1FFEDC6D2FEA56B"
API_SECRET = r"~d}$Q7$eIni=V)9\RK/P.RM4;9[7|@/CA}b~OW!3?EV`:<>M7pddUBL5n|0/*Cn"


def _headers(path: str, method: str, token: str = "") -> dict[str, str]:
    ts = str(int(time.time()))
    nonce = uuid.uuid4().hex
    raw = (path + ts + nonce + method + API_KEY).lower()
    signature = hmac.new(API_SECRET.encode(), raw.encode(), hashlib.sha256).hexdigest()
    headers = {
        "api-key": API_KEY,
        "accept": "application/vnd.picacomic.com.v1+json",
        "app-channel": "2",
        "app-version": "2.2.1.2.3.3",
        "app-uuid": "defaultUuid",
        "app-platform": "android",
        "app-build-version": "44",
        "User-Agent": "okhttp/3.8.1",
        "image-quality": "original",
        "time": ts,
        "nonce": nonce,
        "signature": signature,
        "Content-Type": "application/json; charset=UTF-8",
    }
    if token:
        headers["authorization"] = token
    return headers


def _parse_account(raw: str) -> tuple[str, str]:
    text = raw.strip()
    if text.startswith("{"):
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            obj = {}
        if isinstance(obj, dict):
            email = str(obj.get("email") or obj.get("user") or obj.get("username") or "")
            password = str(obj.get("password") or obj.get("passwd") or obj.get("pass") or "")
            return email.strip(), password
    if "," in text:
        email, password = text.split(",", 1)
        return email.strip(), password.strip()
    parts = text.split()
    if len(parts) >= 2:
        return parts[0], parts[1]
    return text, ""


def _login(email: str, password: str) -> tuple[str, str]:
    status, data = post_json(
        f"{API}/auth/sign-in",
        {"email": email, "password": password},
        headers=_headers("auth/sign-in", "POST"),
        timeout=30,
    )
    if not isinstance(data, dict):
        return "", f"登录失败 HTTP {status}"
    token = ""
    inner = data.get("data")
    if isinstance(inner, dict):
        token = str(inner.get("token") or "")
    if token:
        return token, ""
    msg = str(data.get("message") or data.get("error") or f"HTTP {status}")
    return "", f"登录失败 {msg}"


def _profile(token: str) -> dict:
    status, text = get_text(
        f"{API}/users/profile",
        headers=_headers("users/profile", "GET", token),
        timeout=30,
    )
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    inner = data.get("data") if isinstance(data, dict) else {}
    user = inner.get("user") if isinstance(inner, dict) else {}
    return user if isinstance(user, dict) else {}


def _punch(token: str) -> dict:
    status, data = post_json(
        f"{API}/users/punch-in",
        {},
        headers=_headers("users/punch-in", "POST", token),
        timeout=30,
    )
    return data if isinstance(data, dict) else {"_http": status}


def _run_one(raw: str) -> list[dict]:
    email, password = _parse_account(raw)
    if not email or not password:
        return [{"ok": False, "msg": "哔咔: PICA_AUTH 需要 email,password"}]
    token, err = _login(email, password)
    if not token:
        return [{"ok": False, "msg": f"哔咔: {email} {err}"}]
    user = _profile(token)
    name = str(user.get("name") or email)
    if user.get("isPunched") is True:
        return [{"ok": True, "msg": f"哔咔: {name} 今日已打卡"}]
    punched = _punch(token)
    inner = punched.get("data") if isinstance(punched.get("data"), dict) else {}
    res = inner.get("res") if isinstance(inner.get("res"), dict) else {}
    status = str(res.get("status") or "")
    last = str(res.get("punchInLastDay") or "")
    extra = f"，最近 {last}" if last else ""
    if status == "ok" or punched.get("code") in (200, "200"):
        if status and status != "ok":
            return [{"ok": True, "msg": f"哔咔: {name} 今日已打卡{extra}"}]
        return [{"ok": True, "msg": f"哔咔: {name} 打卡成功{extra}"}]
    msg = str(punched.get("message") or punched.get("error") or "打卡失败")
    return [{"ok": False, "msg": f"哔咔: {name} {msg}"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    accounts = credential_values(["PICA_AUTH"])
    if not accounts:
        return [{"ok": False, "msg": "未设置 PICA_AUTH"}]
    results: list[dict] = []
    for index, raw in enumerate(accounts, 1):
        results.extend(tag(_run_one(raw), index, len(accounts)))
    return results
