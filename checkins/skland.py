"""森空岛 (Skland) 每日签到 — 仅标准库。明日方舟 + 终末地。

需要 Secret:
  SKLAND_TOKEN   超鹰角账号 token（登录接口 type=0）
                 多账号：一行一个，或 SKLAND_TOKEN_2、_3…
可选:
  SKLAND_UIDS           逗号/分号/空格分隔的明日方舟游戏 UID，只签名单里的。
                        多账号时这是所有账号共用的过滤名单；不填则每个 token
                        签自己绑定列表里的全部 UID
  SKLAND_ENDFIELD_UIDS  逗号/分号/空格分隔的终末地 roleId，只签名单里的；
                        不填则全部绑定角色都签

接口参考: Yanstory/skland-checkin-ghaction / skyland-auto-sign
终末地接口参考: AEtherside/skland-daily-attendance (skland-kit)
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
ENDFIELD_SIGN_URL = "https://zonai.skland.com/api/v1/game/endfield/attendance"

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


def _cred_headers(
    cred: str, token: str, path: str, body: dict | None, method: str = "post",
    extra_headers: dict | None = None,
) -> dict[str, str]:
    headers = {"cred": cred, "User-Agent": UA, "Accept-Encoding": "gzip", "Connection": "close"}
    if extra_headers:
        headers.update(extra_headers)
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
        # 上游用 json.dumps 默认空格格式做签名；无请求体时签空串
        headers.update(_sign_header(token, p, json.dumps(body) if body is not None else ""))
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


def get_binding_apps(cred_resp: dict) -> dict[str, list[dict]]:
    """返回 appCode -> bindingList，如 arknights / endfield。"""
    headers = _cred_headers(cred_resp["cred"], cred_resp["token"], BINDING_URL, None, method="get")
    status, raw, _ = request(BINDING_URL, method="GET", headers=headers)
    data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
    if not isinstance(data, dict):
        return {}
    apps: dict[str, list[dict]] = {}
    for item in data.get("data", {}).get("list", []) or []:
        app_code = item.get("appCode")
        if app_code:
            apps[app_code] = item.get("bindingList") or []
    return apps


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


def _endfield_role_headers(cred_resp: dict, role_key: str, method: str) -> dict[str, str]:
    # 终末地接口用 sk-game-role 头定位角色，POST 无请求体，签名串里 body 为空串
    extra = {"sk-game-role": role_key}
    if method == "post":
        extra["Referer"] = "https://game.skland.com/"
        extra["Origin"] = "https://game.skland.com/"
    return _cred_headers(
        cred_resp["cred"], cred_resp["token"], ENDFIELD_SIGN_URL, None,
        method=method, extra_headers=extra,
    )


def _endfield_awards(data: dict) -> str:
    info = data.get("resourceInfoMap") or {}
    names = []
    for award in data.get("awardIds") or []:
        res = info.get(award.get("id")) or {}
        names.append(f"{res.get('name', '?')}x{res.get('count') or 1}")
    return ", ".join(names)


def sign_endfield_one(cred_resp: dict, player: dict, role: dict) -> dict:
    game_id = str(player.get("gameId") or 3)
    role_id = str(role.get("roleId", ""))
    server_id = str(role.get("serverId", ""))
    role_key = f"{game_id}_{role_id}_{server_id}"
    nickname = role.get("nickname") or role.get("nickName") or role_id
    server = role.get("serverName") or player.get("channelName") or ""

    # 先查状态，hasToday 为真说明今天已签
    try:
        headers = _endfield_role_headers(cred_resp, role_key, method="get")
        status, raw, _ = request(ENDFIELD_SIGN_URL, method="GET", headers=headers)
        st = json.loads(raw.decode("utf-8", errors="replace") or "{}")
        if st.get("code") == 0 and (st.get("data") or {}).get("hasToday"):
            return {"ok": True, "msg": f"[{server}] 终末地 {nickname} 今日已签到"}
    except Exception:
        pass  # 状态查询失败不阻断，直接尝试签到

    headers = _endfield_role_headers(cred_resp, role_key, method="post")
    status, raw, _ = request(
        ENDFIELD_SIGN_URL,
        method="POST",
        data=b"",
        headers={**headers, "Content-Type": "application/json"},
    )
    data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
    code = data.get("code")
    msg = data.get("message") or ""
    if code == 0:
        detail = _endfield_awards(data.get("data") or {})
        return {"ok": True, "msg": f"[{server}] 终末地 {nickname} 签到成功 {detail}"}
    if "重复" in msg or "已签" in msg or "already" in msg.lower():
        return {"ok": True, "msg": f"[{server}] 终末地 {nickname} 今日已签到"}
    return {"ok": False, "msg": f"[{server}] 终末地 {nickname} 失败: {code} {msg or str(data)[:160]}"}


def _run_token(token: str) -> list[dict]:
    try:
        cred = get_cred(token)
    except Exception as e:
        return [{"ok": False, "msg": f"获取 cred 失败: {e}"}]

    apps = get_binding_apps(cred)
    if not apps:
        return [{"ok": False, "msg": "绑定列表为空，请先在森空岛绑定角色"}]

    results: list[dict] = []

    # 明日方舟：一个绑定即一个角色，SKLAND_UIDS 按 uid 过滤
    ak_all = apps.get("arknights") or []
    want = os.environ.get("SKLAND_UIDS", "").strip()
    if want:
        wanted = set(re.split(r"[;,\s]+", want)) - {""}
        ak_targets = [b for b in ak_all if b.get("uid") in wanted]
        if ak_all and not ak_targets:
            results.append({"ok": False, "msg": "SKLAND_UIDS 没有匹配到明日方舟角色"})
    else:
        ak_targets = ak_all
    for b in ak_targets:
        uid = b.get("uid", "")
        game_id = b.get("channelMasterId") or "0"
        server = b.get("channelName") or ""
        try:
            results.append(sign_one(cred, uid, game_id, server))
        except Exception as e:
            results.append({"ok": False, "msg": f"UID:{uid} 异常: {e}"})
        time.sleep(2)

    # 终末地：一个绑定可含多个角色，默认全部签；SKLAND_ENDFIELD_UIDS 按 roleId 过滤
    ef_all = [(p, r) for p in (apps.get("endfield") or []) for r in (p.get("roles") or [])]
    want_ef = os.environ.get("SKLAND_ENDFIELD_UIDS", "").strip()
    if want_ef:
        wanted_ef = set(re.split(r"[;,\s]+", want_ef)) - {""}
        ef_targets = [(p, r) for p, r in ef_all if str(r.get("roleId", "")) in wanted_ef]
        if ef_all and not ef_targets:
            results.append({"ok": False, "msg": "SKLAND_ENDFIELD_UIDS 没有匹配到终末地角色"})
    else:
        ef_targets = ef_all
    for player, role in ef_targets:
        try:
            results.append(sign_endfield_one(cred, player, role))
        except Exception as e:
            name = role.get("nickname") or role.get("roleId", "?")
            results.append({"ok": False, "msg": f"终末地 {name} 异常: {e}"})
        time.sleep(2)

    if not results:
        return [{"ok": False, "msg": "未找到明日方舟/终末地绑定角色，请先在森空岛绑定"}]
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
