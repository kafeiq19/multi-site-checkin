"""天使动漫 (tsdm39) 每日签到 — Discuz dsu_paulsign，仅标准库。

需要 Secret:
  TSDM_COOKIE   浏览器 Cookie（含 saltkey / auth / 等登录态）

可选:
  TSDM_BASE     默认 https://www.tsdm39.com
"""
from __future__ import annotations

import os
import re
import urllib.parse

from .http_util import get_text, post_form

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)


def _run_one(cookie: str) -> list[dict]:
    base = os.environ.get("TSDM_BASE", "https://www.tsdm39.com").rstrip("/")
    headers = {
        "Cookie": cookie,
        "User-Agent": UA,
        "Referer": f"{base}/forum.php",
        "Accept": "text/html,application/xhtml+xml",
    }

    # 1) 打开签到页拿 formhash
    status, html = get_text(f"{base}/plugin.php?id=dsu_paulsign:sign", headers=headers)
    if status != 200:
        return [{"ok": False, "msg": f"TSDM: 签到页 HTTP {status}"}]
    if "member.php?mod=logging" in html and "formhash" not in html:
        return [{"ok": False, "msg": "TSDM: Cookie 失效，请重新登录后抓取"}]

    m = re.search(r'name="formhash" value="([0-9a-f]+)"', html)
    if not m:
        m = re.search(r'formhash=([0-9a-f]+)', html)
    if not m:
        return [{"ok": False, "msg": "TSDM: 未找到 formhash，可能未登录或页面改版"}]
    formhash = m.group(1)

    # 已签到？
    if "今天已经签到" in html or "您今日已经签到" in html or "已经签到" in html:
        return [{"ok": True, "msg": "TSDM: 今日已签到"}]

    # 2) 提交签到
    form = {
        "formhash": formhash,
        "qdxq": os.environ.get("TSDM_QDXQ", "kx"),  # 心情：kx 开心
        "qdmode": os.environ.get("TSDM_QDMODE", "3"),
        "todaysay": "",
        "submit": "true",
    }
    status, html = post_form(
        f"{base}/plugin.php?id=dsu_paulsign:sign&operation=qiandao&infloat=1&sign_as=1&inajax=1",
        form,
        headers={**headers, "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                 "X-Requested-With": "XMLHttpRequest"},
        decode="utf-8",
    )
    text = html if isinstance(html, str) else str(html)
    if "签到成功" in text or "恭喜" in text or "success" in text.lower():
        return [{"ok": True, "msg": "TSDM: 签到成功"}]
    if "已经签到" in text or "今日已签" in text:
        return [{"ok": True, "msg": "TSDM: 今日已签到"}]
    # 清掉 CDATA
    text = re.sub(r"<[^>]+>", "", text)
    return [{"ok": False, "msg": f"TSDM: {text[:160] or '未知结果'}"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["TSDM_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 TSDM_COOKIE"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        results.extend(tag(_run_one(cookie), index, len(cookies)))
    return results
