"""小黑盒每日签到 — 仅标准库。

需要 Secret:
  HEYBOX_COOKIE   App 抓包 Cookie
                  最小：pkey=...;x_xhh_tokenid=...
                  可选补充：imei=...;device_info=...;os_version=...;dw=...;channel=...
                  （抓包 URL 里通常都带，补上更贴近真实设备）
                  多账号：一行一个，或 HEYBOX_COOKIE_2、_3…

接口:
  GET  {HKEY}/hkey?mode=request&path=...   取 hkey / _rnd / version / build（含当前 App 版本）
  GET  /task/sign_v3/sign                  签到
  GET  /task/sign_v3/get_sign_state        签到状态，含 sign_in_coin / sign_in_exp / sign_in_streak
  GET  /task/list_v2/                      任务列表，含盒币余额

关键点（踩过的坑，别改回去）:
  - version/build 必须用签名服务返回的当前版本，写死旧版本服务端不会发奖励。
  - 业务请求要带 `_rnd`（签名服务给的），缺了同样只记签到不发奖。
  - 签完要读 get_sign_state 才知道到底拿了多少 H 币。
  - 签名服务可换：HEYBOX_HKEY_API 覆盖；不可用时回退旧服务（只签到、无奖励）。
"""
from __future__ import annotations

import base64
import json
import os
import random
import re
import string
import time
import urllib.error
import urllib.parse
import urllib.request

from .http_util import get_text

UA = (
    "Mozilla/5.0 AppleWebKit/537.36 (KHTML like Gecko) "
    "Chrome/41.0.2272.118 Safari/537.36 ApiMaxJia/1.0"
)
API = "https://api.xiaoheihe.cn"
PATH_SIGN = "/task/sign_v3/sign"
PATH_SIGN_STATE = "/task/sign_v3/get_sign_state"
PATH_TASK_LIST = "/task/list_v2/"

HKEY_API = os.environ.get("HEYBOX_HKEY_API", "https://hkey.qcciii.com/hkey").strip()
LEGACY_HKEY = "http://47.120.39.109:9900/hkey"

DEFAULT_IMEI = "4187fb55b1be198a"
DEFAULT_DEVICE_INFO = "XiaoMi 13私人定制版"
DEFAULT_OS_VERSION = "9"
DEFAULT_DW = "428"
DEFAULT_CHANNEL = "heybox_xiaomi"
# 旧签名服务不带 version/build，回退时用的兜底值
LEGACY_VERSION = "1.3.332"
LEGACY_BUILD = "871"
NONCE_CHARS = string.ascii_letters + string.digits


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
    encoded = urllib.parse.unquote(pkey)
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


def _device(cookie: str) -> dict[str, str]:
    """设备字段优先用 Cookie 里抓到的真实值，缺了才用默认值。"""
    return {
        "imei": _pick(cookie, "imei") or DEFAULT_IMEI,
        "device_info": _pick(cookie, "device_info") or DEFAULT_DEVICE_INFO,
        "os_version": _pick(cookie, "os_version") or DEFAULT_OS_VERSION,
        "dw": _pick(cookie, "dw") or DEFAULT_DW,
        "channel": _pick(cookie, "channel") or DEFAULT_CHANNEL,
    }


def _headers(cookie: str) -> dict[str, str]:
    return {
        "Cookie": _app_cookie(cookie),
        "User-Agent": UA,
        "Referer": "http://api.maxjia.com/",
        "Accept": "application/json",
    }


def _loads(text: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _fetch_signature(path: str, hid: str, dev: dict[str, str]) -> dict:
    """向签名服务要 hkey/_rnd/version/build。返回空 dict 表示失败。"""
    query = urllib.parse.urlencode({
        "mode": "request",
        "path": path,
        "time": str(int(time.time())),
        "imei": dev["imei"],
        "heybox_id": hid,
        "os_version": dev["os_version"],
    })
    try:
        status, text = get_text(
            f"{HKEY_API}?{query}",
            headers={"User-Agent": UA, "Accept": "application/json"},
            timeout=15,
        )
    except (urllib.error.URLError, TimeoutError, OSError):
        return {}
    if status != 200:
        return {}
    result = _loads(text).get("result")
    if not isinstance(result, dict) or not result.get("hkey"):
        return {}
    return result


def _legacy_signature(hid: str) -> dict:
    """旧签名服务（只有 hkey + timestamp），拿不到新服务的兜底。"""
    body = json.dumps({"heyboxId": hid, "type": 1, "taskName": "null"}).encode()
    req = urllib.request.Request(
        LEGACY_HKEY,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "checkin"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = _loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return {}
    hkey = str(data.get("hkey") or "")
    if not hkey:
        return {}
    return {
        "hkey": hkey,
        "time": str(data.get("timestamp") or int(time.time())),
        "version": LEGACY_VERSION,
        "build": LEGACY_BUILD,
        "_rnd": "",
    }


def _nonce() -> str:
    return "".join(random.choice(NONCE_CHARS) for _ in range(32))


def _signed_url(path: str, hid: str, dev: dict[str, str], sig: dict) -> str:
    params = {
        "heybox_id": hid,
        "imei": dev["imei"],
        "device_info": dev["device_info"],
        "nonce": _nonce(),
        "hkey": sig["hkey"],
        "os_type": "Android",
        "x_os_type": "Android",
        "x_client_type": "mobile",
        "os_version": dev["os_version"],
        "version": sig.get("version") or LEGACY_VERSION,
        "build": sig.get("build") or LEGACY_BUILD,
        "_time": str(sig.get("time") or int(time.time())),
        "dw": dev["dw"],
        "channel": dev["channel"],
        "x_app": "heybox",
    }
    if sig.get("_rnd"):
        params["_rnd"] = sig["_rnd"]
    # quote_via=quote：空格编码成 %20，与官方客户端一致（默认会变成 +）
    return f"{API}{path}?{urllib.parse.urlencode(params, quote_via=urllib.parse.quote)}"


def _call(cookie: str, path: str, hid: str, dev: dict[str, str], sig: dict) -> dict:
    status, text = get_text(_signed_url(path, hid, dev, sig), headers=_headers(cookie), timeout=20)
    if status != 200:
        return {"_status": status}
    return _loads(text)


def _state_text(data: dict) -> str:
    """get_sign_state 里今天的签到收益。"""
    result = data.get("result")
    if not isinstance(result, dict):
        return ""
    bits: list[str] = []
    coin = result.get("sign_in_coin")
    if isinstance(coin, (int, float)) and coin:
        bits.append(f"+{int(coin)}H币")
    exp = result.get("sign_in_exp")
    if isinstance(exp, (int, float)) and exp:
        bits.append(f"+{int(exp)}经验")
    streak = result.get("sign_in_streak")
    if isinstance(streak, (int, float)) and streak:
        bits.append(f"连签 {int(streak)} 天")
    return ("，" + "，".join(bits)) if bits else ""


def _coin_text(cookie: str, hid: str, dev: dict[str, str]) -> str:
    """盒币余额（纯展示，失败就省略）。"""
    try:
        sig = _fetch_signature(PATH_TASK_LIST, hid, dev)
        if not sig:
            return ""
        data = _call(cookie, PATH_TASK_LIST, hid, dev, sig)
        result = data.get("result")
        user = result.get("user") if isinstance(result, dict) else None
        info = (user or {}).get("level_info") if isinstance(user, dict) else None
        if not isinstance(info, dict):
            return ""
        coin = info.get("coin")
        if not isinstance(coin, (int, float)):
            return ""
        return f"，当前盒币 {int(coin)}（≈{coin / 1000:.2f} ￥）"
    except Exception:
        return ""


def _run_one(cookie: str) -> list[dict]:
    pkey = _pick(cookie, "pkey")
    token = _pick(cookie, "x_xhh_tokenid")
    if not pkey or not token:
        return [{
            "ok": False,
            "msg": "小黑盒: Cookie 需同时含 pkey 与 x_xhh_tokenid（请从 App 抓包）",
        }]

    hid = _pick(cookie, "heybox_id") or _heybox_id(pkey)
    if not hid:
        return [{"ok": False, "msg": "小黑盒: 解析不到 heybox_id，请在 Cookie 里补 `heybox_id=数字`"}]
    dev = _device(cookie)
    who = hid

    sig = _fetch_signature(PATH_SIGN, hid, dev)
    if not sig:
        sig = _legacy_signature(hid)
        if not sig:
            return [{"ok": False, "msg": "小黑盒: 签名服务不可用，稍后再试或换 HEYBOX_HKEY_API"}]

    data: dict = {}
    for attempt in range(3):
        data = _call(cookie, PATH_SIGN, hid, dev, sig)
        status_text = str(data.get("status") or "")
        if status_text in ("ok", "relogin"):
            break
        if data.get("_status"):
            time.sleep(1 + attempt)
            continue
        break

    status_text = str(data.get("status") or "")
    msg = str(data.get("msg") or "")
    result = data.get("result") if isinstance(data.get("result"), dict) else {}
    state = str(result.get("state") or "")

    if status_text == "relogin" or "重新登录" in msg:
        return [{"ok": False, "msg": "小黑盒: Cookie 已失效，请在 App 重新登录后抓包更新 HEYBOX_COOKIE"}]
    if state == "ignore" or "已经签到" in msg or "已签到" in msg:
        return [{"ok": True, "msg": f"小黑盒: {who} 今日已签到{_coin_text(cookie, hid, dev)}"}]
    if status_text != "ok" and not state:
        detail = msg or str(data.get("_status") or "无返回")
        return [{"ok": False, "msg": f"小黑盒: {who} 签到失败 {detail}"}]

    # 签到成功后再读一次状态，才知道今天到底发了多少 H 币
    time.sleep(0.8)
    state_sig = _fetch_signature(PATH_SIGN_STATE, hid, dev)
    reward = ""
    if state_sig:
        reward = _state_text(_call(cookie, PATH_SIGN_STATE, hid, dev, state_sig))
    return [{"ok": True, "msg": f"小黑盒: {who} 签到完成{reward}{_coin_text(cookie, hid, dev)}"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["HEYBOX_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 HEYBOX_COOKIE"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        try:
            results.extend(tag(_run_one(cookie), index, len(cookies)))
        except Exception as exc:  # 单个账号异常不影响其它账号
            results.extend(tag([{"ok": False, "msg": f"小黑盒: 异常 {exc}"}], index, len(cookies)))
    return results


def _probe() -> int:
    """本地排查：只打签名服务，验证版本与 _rnd（不需要 Cookie）。"""
    hid = os.environ.get("HEYBOX_ID") or "20400942"
    dev = {"imei": DEFAULT_IMEI, "device_info": DEFAULT_DEVICE_INFO,
           "os_version": DEFAULT_OS_VERSION, "dw": DEFAULT_DW, "channel": DEFAULT_CHANNEL}
    for path in (PATH_SIGN, PATH_TASK_LIST):
        sig = _fetch_signature(path, hid, dev)
        print(f"{path}: {json.dumps(sig, ensure_ascii=False) if sig else '签名服务无返回'}")
        if sig:
            print("  ->", _signed_url(path, hid, dev, sig)[:220])
    return 0


if __name__ == "__main__":
    raise SystemExit(_probe())
