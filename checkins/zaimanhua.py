"""再漫画 (zaimanhua.com) 每日签到/领任务奖励 — 仅标准库。

需要 Secret:
  ZAIMANHUA_COOKIE   浏览器 Cookie（含 token= 或 lginfo= / addinfo=）
                     多账号：一行一个，或 ZAIMANHUA_COOKIE_2、_3…

逻辑：
  1. 从 Cookie 解析 token
  2. POST /lpi/v1/task/sign_in   ← 真正的每日签到
  3. GET  /lpi/v1/task/list
  4. 领取 status=2 的任务奖励（含「到此一游」签到任务 id=8）
"""
from __future__ import annotations

import json
from urllib.parse import unquote

from .http_util import get_text, post_json

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
CHECKIN_TASK_ID = 8  # 「到此一游」
NOT_LOGIN_ERRNO = 99  # 站点用 errno 99 + 「请先登录」表示 token 过期/无效
COOKIE_HINT = "Cookie 已过期或无效（站点返回「请先登录」），请重新抓取 ZAIMANHUA_COOKIE"


def _extract_token(cookie: str) -> str:
    for item in cookie.split(";"):
        item = item.strip()
        if item.startswith("token="):
            return item[6:]
    for item in cookie.split(";"):
        item = item.strip()
        if item.startswith("lginfo="):
            try:
                parsed = json.loads(unquote(item[7:]))
                if isinstance(parsed, dict) and parsed.get("token"):
                    return str(parsed["token"])
            except json.JSONDecodeError:
                pass
        if item.startswith("addinfo="):
            parts = item[8:].split("|")
            if len(parts) >= 4:
                return parts[3]
    return ""


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "User-Agent": UA,
        "Referer": "https://i.zaimanhua.com/",
        "Accept": "application/json, text/plain, */*",
    }


def _list_tasks(token: str) -> tuple[list[dict], int | None, str]:
    """返回 (任务列表, errno, errmsg)。errno 非 0 时列表为空。"""
    status, data = get_text("https://i.zaimanhua.com/lpi/v1/task/list", headers=_headers(token))
    try:
        payload = json.loads(data)
    except json.JSONDecodeError:
        return [], None, f"返回非 JSON (HTTP {status})"
    if not isinstance(payload, dict):
        return [], None, f"返回格式异常 (HTTP {status})"
    errno = payload.get("errno")
    if errno != 0:
        return [], errno if isinstance(errno, int) else None, str(payload.get("errmsg") or "")
    task_data = (payload.get("data") or {}).get("task") or {}
    tasks = (task_data.get("dayTask") or []) + (task_data.get("newUserTask") or [])
    return [t for t in tasks if isinstance(t, dict)], 0, ""


def _sign_in(token: str) -> tuple[bool, str]:
    """调用真正的每日签到接口。"""
    headers = {**_headers(token), "Content-Type": "application/json"}
    try:
        status, data = post_json(
            "https://i.zaimanhua.com/lpi/v1/task/sign_in",
            {},
            headers=headers,
        )
    except Exception as e:
        return False, f"签到请求异常: {e}"
    if not isinstance(data, dict):
        return False, f"签到返回非 JSON (HTTP {status})"
    errmsg = str(data.get("errmsg") or data.get("message") or "")
    if data.get("errno") == NOT_LOGIN_ERRNO:
        return False, COOKIE_HINT
    if data.get("errno") == 0 or data.get("code") == 0:
        return True, "签到成功"
    if any(s in errmsg for s in ("已签到", "已经签到", "重复签到", "今日已签")):
        return True, "今日已签到"
    return False, errmsg or f"签到失败 errno={data.get('errno')} HTTP {status}"


def _claim(token: str, task_id) -> tuple[bool, str]:
    headers = {**_headers(token), "Content-Type": "application/json"}
    for path in ("task/receive", "task/claim", "task/get_reward"):
        for key in ("id", "taskId", "task_id"):
            try:
                status, data = post_json(
                    f"https://i.zaimanhua.com/lpi/v1/{path}",
                    {key: task_id},
                    headers=headers,
                )
            except Exception as e:
                continue
            if not isinstance(data, dict):
                continue
            if data.get("errno") == 0 or data.get("code") == 0:
                return True, f"领奖成功 ({path})"
            errmsg = str(data.get("errmsg") or data.get("message") or "")
            if "已领取" in errmsg or "已完成" in errmsg:
                return True, errmsg
    return False, "领取失败"


def run() -> list[dict]:
    from .accounts import credential_values

    cookies = credential_values(["ZAIMANHUA_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 ZAIMANHUA_COOKIE"}]

    results = []
    for idx, c in enumerate(cookies, 1):
        token = _extract_token(c)
        if not token:
            results.append({"ok": False, "msg": f"再漫画#{idx}: Cookie 中未找到 token"})
            continue

        # 0) 先看登录态（顺带拿任务列表）：token 过期时说清楚，别只报"任务列表为空"
        tasks, errno, errmsg = _list_tasks(token)
        if errno == NOT_LOGIN_ERRNO:
            results.append({"ok": False, "msg": f"再漫画#{idx}: {COOKIE_HINT}"})
            continue
        if errno not in (0, None):
            results.append({
                "ok": False,
                "msg": f"再漫画#{idx}: 读任务列表失败 errno={errno} {errmsg}".strip(),
            })
            continue
        if errno is None:
            results.append({"ok": False, "msg": f"再漫画#{idx}: 读任务列表失败 {errmsg}".strip()})
            continue

        # 1) 真正签到
        sign_ok, sign_msg = _sign_in(token)
        if sign_msg == COOKIE_HINT:
            results.append({"ok": False, "msg": f"再漫画#{idx}: {COOKIE_HINT}"})
            continue

        # 2) 签到后重新拉任务列表，再领 status=2 的奖励
        tasks, _, _ = _list_tasks(token)
        claimed = []
        if not tasks:
            claimed.append("任务列表为空")
        for t in tasks:
            tid = t.get("id") or t.get("taskId")
            name = t.get("title") or t.get("name") or t.get("taskName") or str(tid)
            st = t.get("status")
            if st == 2:
                ok, msg = _claim(token, tid)
                claimed.append(f"{name}:{'OK' if ok else msg}")
            elif st == 3:
                claimed.append(f"{name}:已领")
            elif tid == CHECKIN_TASK_ID:
                claimed.append(f"{name}:未完成(status={st})")

        parts = [f"签到:{sign_msg}"]
        if claimed:
            parts.append("奖励:" + "; ".join(claimed))
        results.append({
            "ok": sign_ok,
            "msg": f"再漫画#{idx}: " + " | ".join(parts),
        })
    return results
