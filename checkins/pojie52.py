"""吾爱破解 (52pojie.cn) 每日签到 — HTTP 用标准库。

需要 Secret:
  POJIE_COOKIE   浏览器 Cookie（需含 htVC_2132_saltkey 与 htVC_2132_auth）

首页图标即可判断今日是否已签（wbs.png = 已签，qds.png = 未签）。
任务申请页有 WAF，纯 HTTP 会停在验证页；未签到时若本机有 Playwright + Chrome，
会打开有界面的浏览器完成申请。
"""
from __future__ import annotations

import re

from .http_util import request

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
HOME = "https://www.52pojie.cn/"
APPLY = "https://www.52pojie.cn/home.php?mod=task&do=apply&id=2&referer=%2F"


def _decode_page(raw: bytes | str, headers: dict[str, str]) -> str:
    if isinstance(raw, str):
        return raw
    ctype = headers.get("Content-Type") or headers.get("content-type") or ""
    m = re.search(r"charset=([\w-]+)", ctype, re.I)
    candidates = []
    if m:
        candidates.append(m.group(1))
    candidates.extend(["utf-8", "gbk", "gb2312"])
    seen: set[str] = set()
    for enc in candidates:
        key = enc.lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", errors="replace")


def _login_cookie(header: str) -> str:
    """Drop WAF cookies. A stale wzws_sid makes the task page show a captcha."""
    kept: list[str] = []
    for part in header.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name = part.split("=", 1)[0].strip()
        if name.startswith("htV") or name.startswith("htC"):
            kept.append(f"{name}={part.split('=', 1)[1].strip()}")
    return "; ".join(kept)


def _browser_headers(cookie: str) -> dict[str, str]:
    return {
        "Cookie": cookie,
        "User-Agent": UA,
        "Referer": HOME,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }


def _message_from(text: str) -> str:
    m = re.search(r'id="messagetext"[^>]*>\s*<p>(.*?)</p>', text, re.S)
    if not m:
        return ""
    return re.sub(r"<[^>]+>", "", m.group(1)).strip()


def _classify(text: str) -> dict | None:
    if "需要先登录" in text:
        return {"ok": False, "msg": "Cookie 失效，请重新抓取 POJIE_COOKIE"}
    if "wbs.png" in text or "暂无新任务" in text:
        return {"ok": True, "msg": "52破解: 今日已签到"}
    msg = _message_from(text)
    if "恭喜" in msg:
        return {"ok": True, "msg": "52破解: 签到成功"}
    if any(s in msg for s in ("已申请过此任务", "不是进行中的任务", "任务已完成", "已经完成")):
        return {"ok": True, "msg": "52破解: 今日已签到"}
    if "qds.png" in text:
        return None
    return None


def _apply_with_browser(cookie: str) -> dict:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {
            "ok": False,
            "msg": "52破解: 今日未签到，任务页有验证码。本机安装 playwright 后可自动申请",
        }

    cookies = []
    for part in cookie.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        cookies.append({
            "name": name.strip(),
            "value": value.strip(),
            "domain": ".52pojie.cn",
            "path": "/",
        })

    with sync_playwright() as p:
        browser = p.chromium.launch(
            channel="chrome",
            headless=False,
            args=["--disable-blink-features=AutomationControlled"],
        )
        ctx = browser.new_context(viewport={"width": 1280, "height": 860})
        ctx.add_cookies(cookies)
        page = ctx.new_page()
        page.goto(APPLY, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)
        title = page.title()
        text = page.inner_text("body")
        browser.close()

    if "访问验证" in title or "请完成安全验证" in text:
        return {"ok": False, "msg": "52破解: 浏览器仍停在安全验证，请在本机手动打开一次任务页"}
    hit = _classify(text)
    if hit:
        return hit
    brief = re.sub(r"\s+", " ", text)[:80]
    return {"ok": False, "msg": f"52破解: 未识别签到结果 {brief}"}


def _run_one(raw: str) -> list[dict]:
    cookie = _login_cookie(raw)
    if "saltkey" not in cookie or "auth" not in cookie:
        return [{"ok": False, "msg": "POJIE_COOKIE 缺少 saltkey 或 auth"}]

    status, html, hdrs = request(HOME, headers=_browser_headers(cookie))
    text = _decode_page(html, hdrs)
    if status != 200:
        return [{"ok": False, "msg": f"52破解: 首页 HTTP {status}"}]
    if "wzwsquestion" in text or "请完成安全验证" in text:
        return [{"ok": False, "msg": "52破解: 首页被 WAF 拦住"}]
    if "退出" not in text:
        return [{"ok": False, "msg": "Cookie 失效，请重新抓取 POJIE_COOKIE"}]

    hit = _classify(text)
    if hit:
        return [hit]
    if "qds.png" in text:
        return [_apply_with_browser(cookie)]
    return [{"ok": False, "msg": "52破解: 已登录但没找到签到图标"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    raws = credential_values(["POJIE_COOKIE", "POJIE"])
    if not raws:
        return [{"ok": False, "msg": "未设置 POJIE_COOKIE"}]
    results: list[dict] = []
    for index, raw in enumerate(raws, 1):
        results.extend(tag(_run_one(raw), index, len(raws)))
    return results
