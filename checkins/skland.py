"""森空岛 (Skland) 每日签到 — 仅标准库。

需要 Secret:
  SKLAND_TOKEN   超鹰角账号 token（登录接口 type=0）
                 多账号：一行一个，或 SKLAND_TOKEN_2、_3…
可选:
  SKLAND_UIDS    逗号/分号/空格分隔的游戏 UID。多账号时这是所有账号共用的过滤名单；
                 不填则每个 token 签自己绑定列表里的全部 arknights UID

接口参考: Yanstory/skland-checkin-ghaction / skyland-auto-sign
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
import urllib.parse
from collections import defaultdict

from .http_util import post_form, post_json, request

APP_CODE = "4ca99fa6b56cc2ba"
UA = "Skland/1.0.1 (com.hypergryph.skland; build:100001014; Android 31; ) Okhttp/4.11.0"

GRANT_URL = "https://as.hypergryph.com/user/oauth2/v2/grant"
CRED_URL = "https://zonai.skland.com/api/v1/user/auth/generate_cred_by_code"
BINDING_URL = "https://zonai.skland.com/api/v1/game/player/binding"
SIGN_URL = "https://zonai.skland.com/api/v1/game/attendance"

HEADER_FOR_SIGN = {"platform": "1", "timestamp": "", "dId": "de9759a5afaa634f", "vName": "1.0.1"}


def _sign_header(token: str, path: str, body_or_query: str) -> dict[str, str]:
    timestamp = str(int(time.time()) - 2)
    header_ca = dict(HEADER_FOR_SIGN)
    header_ca["timestamp"] = timestamp
    header_ca_str = json.dumps(header_ca, separators=(",", ":"))
    raw = path + body_or_query + timestamp + header_ca_str
    hex_s = hmac.new(token.encode(), raw.encode(), hashlib.sha256).hexdigest()
    sign = hashlib.md5(hex_s.encode()).hexdigest()
    out = dict(header_ca)
    out["sign"] = sign
    return out


def _cred_headers(cred: str, token: str, path: str, body: dict | None, method: str = "post") -> dict[str, str]:
    headers = {"cred": cred, "User-Agent": UA, "Accept-Encoding": "gzip", "Connection": "close"}
    if method == "get":
        p = path
        query = ""
        if p.startswith("http"):
            u = urllib.parse.urlparse(p)
            p, query = u.path, u.query
        headers.update(_sign_header(token, p, query))
    else:
        p = path
        if p.startswith("http"):
            p = urllib.parse.urlparse(p).path
        # 上游用 json.dumps 默认空格格式做签名
        headers.update(_sign_header(token, p, json.dumps(body or {})))
    return headers


def get_cred(token: str) -> dict:
    headers = {"User-Agent": UA, "Accept-Encoding": "gzip", "Connection": "close",
               "Content-Type": "application/json"}
    # grant：先 JSON，失败再 form
    body = {"appCode": APP_CODE, "token": token, "type": 0}
    status, data = post_json(GRANT_URL, body, headers=headers)
    if status != 200 or not isinstance(data, dict) or not (data.get("data") or {}).get("code"):
        status, data = post_form(GRANT_URL, body, headers={**headers, "Content-Type": "application/x-www-form-urlencoded"})
    if status != 200 or not isinstance(data, dict) or not (data.get("data") or {}).get("code"):
        raise RuntimeError(f"grant_code 失败 HTTP={status} body={str(data)[:220]}")
    code = data["data"]["code"]
    status, data = post_json(CRED_URL, {"code": code, "kind": 1}, headers=headers)
    if status != 200 or not isinstance(data, dict) or not data.get("data"):
        status, data = post_form(CRED_URL, {"code": code, "kind": 1},
                                 headers={**headers, "Content-Type": "application/x-www-form-urlencoded"})
    if status != 200 or not isinstance(data, dict) or not data.get("data"):
        raise RuntimeError(f"cred 失败 HTTP={status} body={str(data)[:220]}")
    return data["data"]


def get_bindings(cred_resp: dict) -> list[dict]:
    headers = _cred_headers(cred_resp["cred"], cred_resp["token"], BINDING_URL, None, method="get")
    status, raw, _ = request(BINDING_URL, method="GET", headers=headers)
    data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
    if not isinstance(data, dict):
        return []
    for item in data.get("data", {}).get("list", []) or []:
        if item.get("appCode") == "arknights":
            return item.get("bindingList") or []
    return []


def sign_one(cred_resp: dict, uid: str, game_id: str, server: str) -> dict:
    body = {"uid": uid, "gameId": game_id}
    headers = _cred_headers(cred_resp["cred"], cred_resp["token"], SIGN_URL, body, method="post")
    # 实测：签名用 json.dumps，请求体也要 JSON（form 会 401 请求异常）
    payload = json.dumps(body).encode()
    status, raw, _ = request(
        SIGN_URL,
        method="POST",
        data=payload,
        headers={**headers, "Content-Type": "application/json"},
    )
    data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
    code = data.get("code")
    msg = data.get("message") or ""
    if code == 0:
        awards = data.get("data", {}).get("awards") or []
        detail = ", ".join(
            f"{a.get('resource', {}).get('name', '?')}x{a.get('count')}" for a in awards
        )
        return {"ok": True, "msg": f"[{server}] UID:{uid} 签到成功 {detail}"}
    if code in (10001,) and ("重复" in msg or "already" in msg.lower()):
        return {"ok": True, "msg": f"[{server}] UID:{uid} 今日已签到"}
    return {"ok": False, "msg": f"[{server}] UID:{uid} 失败: {code} {msg or str(data)[:160]}"}


def _run_token(token: str) -> list[dict]:
    try:
        cred = get_cred(token)
    except Exception as e:
        return [{"ok": False, "msg": f"获取 cred 失败: {e}"}]

    bindings = get_bindings(cred)
    if not bindings:
        return [{"ok": False, "msg": "未找到 arknights 绑定角色，请先在森空岛绑定"}]

    want = os.environ.get("SKLAND_UIDS", "").strip()
    if want:
        wanted = set(re.split(r"[;,\s]+", want)) - {""}
        targets = [b for b in bindings if b.get("uid") in wanted]
    else:
        targets = bindings
    if not targets:
        return [{"ok": False, "msg": "SKLAND_UIDS 没有匹配到这个账号的角色"}]

    results = []
    for b in targets:
        uid = b.get("uid", "")
        game_id = b.get("channelMasterId") or "0"
        server = b.get("channelName") or ""
        try:
            results.append(sign_one(cred, uid, game_id, server))
        except Exception as e:
            results.append({"ok": False, "msg": f"UID:{uid} 异常: {e}"})
        time.sleep(2)
    return results


def run() -> list[dict]:
    from .accounts import credential_values, tag

    tokens = credential_values(["SKLAND_TOKEN"])
    if not tokens:
        return [{"ok": False, "msg": "未设置 SKLAND_TOKEN"}]
    results: list[dict] = []
    for index, token in enumerate(tokens, 1):
        results.extend(tag(_run_token(token), index, len(tokens)))
        if index < len(tokens):
            time.sleep(1)
    return results
