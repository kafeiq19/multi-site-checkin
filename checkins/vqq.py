"""腾讯视频每日签到 — 仅标准库。

需要 Secret:
  VQQ_COOKIE   浏览器 Cookie（含 v_vuserid 或 vqq_vuserid）
               多账号一行一个，或 VQQ_COOKIE_2、_3…
"""
from __future__ import annotations

import json
import urllib.error

from .http_util import get_text

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
CHECKIN_URLS = (
    "https://vip.video.qq.com/rpc/trpc.new_task_system.task_system.TaskSystem/CheckIn?rpc_data=%7B%7D",
    "https://vip.video.qq.com/fcgi-bin/comm_cgi?name=hierarchical_task_system&cmd=2",
)


def _loads(text: str) -> dict:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _run_one(cookie: str) -> list[dict]:
    if "v_vuserid" not in cookie and "vqq_vuserid" not in cookie:
        return [{"ok": False, "msg": "腾讯视频 Cookie 缺少 v_vuserid"}]
    headers = {
        "Cookie": cookie,
        "Referer": "https://v.qq.com/",
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
    }
    last = ""
    for url in CHECKIN_URLS:
        try:
            status, text = get_text(url, headers=headers, timeout=15)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = f"请求失败 {exc.__class__.__name__}"
            continue
        data = _loads(text)
        ret = str(data.get("ret", data.get("code", "")))
        msg = str(data.get("msg") or data.get("message") or data.get("err_msg") or "")
        blob = msg + text
        if "已签" in blob or "重复" in blob or ret in ("-2023", "-2003", "1000"):
            return [{"ok": True, "msg": "腾讯视频: 今日已签到"}]
        if ret in ("0", "200") or "成功" in blob or "check_in_score" in text:
            score = data.get("check_in_score") or data.get("score") or ""
            extra = f" +{score}" if score not in ("", None, 0) else ""
            return [{"ok": True, "msg": f"腾讯视频: 签到成功{extra}"}]
        last = f"HTTP {status} {ret} {msg or text[:80]}"
    return [{"ok": False, "msg": f"腾讯视频: {last or '未确认签到结果'}"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["VQQ_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 VQQ_COOKIE"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        results.extend(tag(_run_one(cookie), index, len(cookies)))
    return results
