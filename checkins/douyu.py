"""斗鱼每日签到/任务 — 仅标准库。

需要 Secret:
  DOUYU_COOKIE   浏览器 Cookie（至少含 acf_uid / acf_auth / acf_token 等登录态）

可选:
  DOUYU_ROOM     要做任务的房间号（默认 9999）

说明：网页任务中心接口已 404。当前用客户端签到
`POST https://apiv2.douyucdn.cn/h5nc/sign/sendSign`，
token 由 Cookie 里的 acf_uid、acf_biz、acf_stk、acf_ct、acf_ltkid 拼成。
"""
from __future__ import annotations

import json
import os
import re
import time

from .http_util import get_text, post_form

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)


def _headers(cookie: str, referer: str = "https://www.douyu.com/") -> dict[str, str]:
    return {
        "Cookie": cookie,
        "User-Agent": UA,
        "Referer": referer,
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://www.douyu.com",
    }


def _is_logged_in(cookie: str) -> bool:
    keys = ("acf_uid", "acf_auth", "acf_token", "acf_username")
    return any(k in cookie for k in keys)


def _try_json(text: str) -> dict:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {}


def _cookie_map(cookie: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in cookie.split(";"):
        item = item.strip()
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        out[key.strip()] = value.strip()
    return out


def _client_token(cookie: str) -> str:
    parts = _cookie_map(cookie)
    keys = ("acf_uid", "acf_biz", "acf_stk", "acf_ct", "acf_ltkid")
    if not all(parts.get(k) for k in keys):
        return ""
    return "_".join(parts[k] for k in keys)


def _client_sign(cookie: str) -> dict:
    token = _client_token(cookie)
    if not token:
        return {"ok": False, "msg": "斗鱼: Cookie 缺少签到所需的 acf 字段"}
    status, text = post_form(
        "https://apiv2.douyucdn.cn/h5nc/sign/sendSign",
        {"token": token},
        headers={
            "User-Agent": UA,
            "Referer": "https://www.douyu.com/",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    data = _try_json(text) if isinstance(text, str) else {}
    if not data:
        return {"ok": False, "msg": f"斗鱼签到: HTTP {status} 无有效返回"}
    payload = data.get("data")
    error = str(data.get("error", data.get("code", "")))
    if error == "0" and isinstance(payload, dict):
        days = payload.get("sign_cnt") or payload.get("sign_sum") or ""
        extra = f"，累计 {days} 天" if days != "" else ""
        return {"ok": True, "msg": f"斗鱼: 签到成功{extra}"}
    # 重复请求返回空列表，或 6305（当日已签后的重复提交）
    if error in ("0", "6305") and isinstance(payload, list):
        return {"ok": True, "msg": "斗鱼: 今日已签到"}
    msg = data.get("msg") or data.get("message") or error or "未知结果"
    if "已签" in str(msg):
        return {"ok": True, "msg": "斗鱼: 今日已签到"}
    return {"ok": False, "msg": f"斗鱼签到: {msg}"}


def _run_one(cookie: str) -> list[dict]:
    if not _is_logged_in(cookie):
        return [{"ok": False, "msg": "DOUYU_COOKIE 缺少 acf_* 登录字段，可能不完整"}]

    room = os.environ.get("DOUYU_ROOM", "9999").strip() or "9999"
    results = [_client_sign(cookie)]

    # 2) 尝试领取任务奖励（只读列表，status 可领则领）
    try:
        status, text = get_text(
            "https://www.douyu.com/japi/tasksys/user/getTaskList",
            headers=_headers(cookie),
        )
        data = _try_json(text) if isinstance(text, str) else {}
        tasks = (
            data.get("data", {}).get("list")
            or data.get("data", {}).get("taskList")
            or []
        )
        claimed = 0
        for t in tasks if isinstance(tasks, list) else []:
            if not isinstance(t, dict):
                continue
            st = t.get("status") or t.get("taskStatus") or 0
            tid = t.get("id") or t.get("taskId")
            if st in (2, 3, "2") and tid is not None:
                post_form(
                    "https://www.douyu.com/japi/tasksys/user/receiveAward",
                    {"taskId": str(tid), "rid": room},
                    headers=_headers(cookie),
                )
                claimed += 1
                time.sleep(0.3)
        if claimed:
            results.append({"ok": True, "msg": f"斗鱼任务: 领取 {claimed} 个奖励"})
        elif tasks:
            results.append({"ok": True, "msg": "斗鱼任务: 无可领奖励"})
    except Exception as e:
        results.append({"ok": False, "msg": f"斗鱼任务列表失败: {e}"})

    return results


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["DOUYU_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 DOUYU_COOKIE"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        results.extend(tag(_run_one(cookie), index, len(cookies)))
    return results
