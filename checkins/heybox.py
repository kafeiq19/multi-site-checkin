"""小黑盒每日签到 — 仅标准库。

需要 Secret:
  HEYBOX_COOKIE   App 抓包 Cookie（pkey=...;x_xhh_tokenid=...）
                  多账号：一行一个，或 HEYBOX_COOKIE_2、_3…

走 App 端 GET /task/sign_v3/sign。hkey 由公开第三方服务生成
（非本仓库维护；见 README 风险说明）。网页 Cookie 不可用。
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from urllib.parse import unquote, urlencode

from .http_util import get_text

UA = (
    "Mozilla/5.0 AppleWebKit/537.36 (KHTML like Gecko) "
    "Chrome/41.0.2272.118 Safari/537.36 ApiMaxJia/1.0"
)
API = "https://api.xiaoheihe.cn"
PATH_SIGN = "/task/sign_v3/sign"
PATH_TASK_LIST = "/task/list_v2/"
HKEY_SERVER = "http://47.120.39.109:9900/hkey"
# 与开源 App 签到脚本一致；改版本可能不发奖励
SIGN_VERSION = "1.3.332"
SIGN_BUILD = "871"
NONCE = "tb6e1k7WqQCIHToyzWzI8Ogq9d0EIgpb"
# 任务列表接口要用新版本参数（旧版本参数拉不到）
TASK_VERSION = "1.3.347"
TASK_BUILD = "916"
NONCE_TASKLIST = "tb6e1k7WqQCIHToyzWzI8Ogq9d0EIgpb"
# 上游实现用的是「XiaoMi 13私人定制版」，设备串要和它一致
DEVICE_INFO = "XiaoMi%2013%E7%A7%81%E4%BA%BA%E8%AE%A2%E5%88%B6%E7%89%88"
IMEI = "4187fb55b1be198a"
APP_QUERY = "&dw=428&channel=heybox_xiaomi&x_app=heybox"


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


def _app_cookie(cookie: str) -> str:
    parts = []
    for key in ("pkey", "x_xhh_tokenid"):
        value = _pick(cookie, key)
        if value:
            parts.append(f"{key}={value}")
    return ";".join(parts)


def _headers(cookie: str) -> dict[str, str]:
    return {
        "Cookie": _app_cookie(cookie),
        "User-Agent": UA,
        "Referer": "http://api.maxjia.com/",
        "Accept": "*/*",
    }


def _fetch_hkey(heybox_id: str, task_type: int = 1) -> tuple[str, str]:
    body = json.dumps({"heyboxId": heybox_id, "type": task_type, "taskName": "null"}).encode()
    req = urllib.request.Request(
        HKEY_SERVER,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "checkin"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace") or "{}")
    hkey = str(data.get("hkey") or "")
    stamp = str(data.get("timestamp") or int(time.time()))
    if not hkey:
        raise RuntimeError("hkey 服务未返回 hkey")
    return hkey, stamp


def _common_query(version: str, build: str) -> str:
    return (
        f"&os_type=Android&x_os_type=Android&x_client_type=mobile"
        f"&os_version=9&version={version}&build={build}&_time="
    )


def _sign_url(hid: str, hkey: str, stamp: str) -> str:
    return (
        f"{API}{PATH_SIGN}?heybox_id={hid}"
        f"&imei={IMEI}&device_info={DEVICE_INFO}"
        f"&nonce={NONCE}&hkey={hkey}"
        f"{_common_query(SIGN_VERSION, SIGN_BUILD)}{stamp}{APP_QUERY}"
    )


def _task_list_url(hid: str, hkey: str, stamp: str) -> str:
    return (
        f"{API}{PATH_TASK_LIST}?heybox_id={hid}"
        f"&imei={IMEI}&device_info={DEVICE_INFO}"
        f"&nonce={NONCE_TASKLIST}&hkey={hkey}"
        f"{_common_query(TASK_VERSION, TASK_BUILD)}{stamp}{APP_QUERY}"
    )


def _coin_line(cookie: str, hid: str) -> str:
    """读任务列表拿盒币/等级。纯展示用：失败就不显示，不影响签到结论。"""
    if not hid:
        return ""
    try:
        hkey, stamp = _fetch_hkey(hid, 2)
        status, text = get_text(_task_list_url(hid, hkey, stamp), headers=_headers(cookie), timeout=20)
        if status != 200:
            return ""
        data = _loads(text)
        user = (data.get("result") or {}).get("user") if isinstance(data.get("result"), dict) else None
        info = (user or {}).get("level_info") if isinstance(user, dict) else None
        if not isinstance(info, dict):
            return ""
        bits = []
        coin = info.get("coin")
        if isinstance(coin, (int, float)):
            bits.append(f"盒币 {int(coin)}（≈{coin / 1000:.2f} ￥）")
        level = info.get("level")
        if isinstance(level, (int, float)):
            bits.append(f"等级 {int(level)}")
        return ("，" + "，".join(bits)) if bits else ""
    except Exception:
        return ""


def _loads(text: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _run_one(cookie: str) -> list[dict]:
    pkey = _pick(cookie, "pkey")
    token = _pick(cookie, "x_xhh_tokenid")
    if not pkey or not token:
        return [
            {
                "ok": False,
                "msg": "小黑盒: Cookie 需同时含 pkey 与 x_xhh_tokenid（请从 App 抓包）",
            }
        ]

    hid = _pick(cookie, "heybox_id") or _heybox_id(pkey)
    who = hid or "小黑盒"

    data: dict = {}
    status = 0
    text = ""
    last_err = ""
    for attempt in range(3):
        try:
            hkey, stamp = _fetch_hkey(hid, 1)
            status, text = get_text(_sign_url(hid, hkey, stamp), headers=_headers(cookie), timeout=20)
        except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as exc:
            last_err = exc.__class__.__name__
            time.sleep(1 + attempt)
            continue
        data = _loads(text)
        st = str(data.get("status") or "")
        msg = str(data.get("msg") or "")
        if st in ("ok", "relogin") or data:
            break
        last_err = msg or st or f"HTTP {status}"
        time.sleep(1 + attempt)

    st = str(data.get("status") or "")
    msg = str(data.get("msg") or "")
    result = data.get("result") if isinstance(data.get("result"), dict) else {}
    state = str(result.get("state") or "")
    if last_err and st not in ("ok", "relogin") and not result:
        return [{"ok": False, "msg": f"小黑盒: {who} 签到失败 {last_err}"}]

    coin = _coin_line(cookie, hid)
    if st == "ok" or state in ("ignore", "finish"):
        if state == "ignore":
            return [{"ok": True, "msg": f"小黑盒: {who} 今日已签到{coin}"}]
        return [{"ok": True, "msg": f"小黑盒: {who} 签到完成{coin}"}]
    if st == "relogin" or "重新登录" in msg:
        return [
            {
                "ok": False,
                "msg": f"小黑盒: {who} Cookie 已失效，请在 App 重新登录后抓包更新 HEYBOX_COOKIE",
            }
        ]
    return [{"ok": False, "msg": f"小黑盒: {who} 签到失败 {msg or st or f'HTTP {status}'}"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["HEYBOX_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 HEYBOX_COOKIE"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        results.extend(tag(_run_one(cookie), index, len(cookies)))
    return results
