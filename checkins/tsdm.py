"""天使动漫 (tsdm39) 每日签到 + 打工领天使币 — 仅标准库。

需要 Secret:
  TSDM_COOKIE   浏览器 Cookie（含 saltkey / auth / 等登录态）

可选:
  TSDM_BASE     默认 https://www.tsdm39.com

打工插件 np_cliworkdz：先打开页面，再点击满 6 次，然后领取。
站点约 6 小时才允许再领一次。本仓库每天跑一轮，所以一天领一次。
"""
from __future__ import annotations

import os
import re
import time

from .http_util import get_text, post_form

WORK_CLICKS = 6

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)


def _plain(text: str, limit: int = 80) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _click_count(text: str) -> int | None:
    """点击接口返回当前次数。很大的整数是站点给的时间戳，表示点太快。"""
    token = text.strip()
    if not token.isdigit():
        return None
    count = int(token)
    if count >= 1_000_000_000:
        return None
    return count


def _click_stop(text: str) -> dict | None:
    if "必须与上一次间隔" in text or "已经打工" in text:
        return {"ok": True, "msg": "TSDM打工: 还在冷却，本次未领"}
    if "请先登录" in text:
        return {"ok": False, "msg": "TSDM打工: Cookie 失效，请重新登录后抓取"}
    if text.strip().isdigit() and int(text.strip()) >= 1_000_000_000:
        return {"ok": False, "msg": "TSDM打工: 站点判定点击过快，本次未领取"}
    return None


def _notice(text: str) -> str:
    """Discuz 的结果在提示页的 messagetext 里，不能拿整页标题当结果。"""
    match = re.search(r'id="messagetext"[^>]*>\s*<p>(.*?)</p>', text, re.S)
    if match:
        return _plain(match.group(1), 120)
    match = re.search(r"<!\[CDATA\[(.*?)\]\]>", text, re.S)
    if match:
        return _plain(match.group(1), 120)
    if len(text) > 400 and "<html" in text.lower():
        return ""
    return _plain(text, 120)


def _claim_result(text: str) -> dict:
    notice = _notice(text)
    if "成功领取" in notice and "天使币" in notice:
        return {"ok": True, "msg": f"TSDM打工: {notice}"}
    if "作弊" in notice or "必须与上一次间隔" in notice:
        return {"ok": False, "msg": f"TSDM打工: {notice}"}
    if "请先登录" in notice:
        return {"ok": False, "msg": "TSDM打工: Cookie 失效，请重新登录后抓取"}
    if "服务器负荷" in notice:
        return {"ok": False, "msg": "TSDM打工: 服务器负荷较重，操作超时"}
    if not notice:
        return {"ok": False, "msg": "TSDM打工: 领取返回了页面，但没有提示内容"}
    return {"ok": False, "msg": f"TSDM打工: {notice}"}


def _work(base: str, headers: dict[str, str]) -> dict:
    work_url = f"{base}/plugin.php?id=np_cliworkdz:work"
    status, page = get_text(work_url, headers=headers)
    if status != 200:
        return {"ok": False, "msg": f"TSDM打工: 页面 HTTP {status}"}
    if "请先登录" in page:
        return {"ok": False, "msg": "TSDM打工: Cookie 失效，请重新登录后抓取"}

    post_headers = {
        **headers,
        "Referer": work_url,
        "X-Requested-With": "XMLHttpRequest",
    }
    clicks = 0
    last = ""
    for _ in range(WORK_CLICKS + 2):
        status, last = post_form(work_url, {"act": "clickad"}, headers=post_headers)
        stopped = _click_stop(last)
        if stopped:
            return stopped
        count = _click_count(last)
        if count is None:
            return {"ok": False, "msg": f"TSDM打工: 点击返回异常 {_plain(last)}"}
        clicks = count
        if clicks >= WORK_CLICKS:
            break
        time.sleep(0.6)
    if clicks < WORK_CLICKS:
        return {"ok": False, "msg": f"TSDM打工: 点击未满 {WORK_CLICKS} 次（当前 {clicks}）"}

    time.sleep(0.6)
    status, claim = post_form(work_url, {"act": "getcre"}, headers=post_headers)
    if status != 200:
        return {"ok": False, "msg": f"TSDM打工: 领取 HTTP {status}"}
    return _claim_result(claim)


def _sign(base: str, headers: dict[str, str]) -> dict:
    # 1) 打开签到页拿 formhash
    status, html = get_text(f"{base}/plugin.php?id=dsu_paulsign:sign", headers=headers)
    if status != 200:
        return {"ok": False, "msg": f"TSDM: 签到页 HTTP {status}"}
    if "member.php?mod=logging" in html and "formhash" not in html:
        return {"ok": False, "msg": "TSDM: Cookie 失效，请重新登录后抓取"}

    m = re.search(r'name="formhash" value="([0-9a-f]+)"', html)
    if not m:
        m = re.search(r'formhash=([0-9a-f]+)', html)
    if not m:
        return {"ok": False, "msg": "TSDM: 未找到 formhash，可能未登录或页面改版"}
    formhash = m.group(1)

    # 已签到？
    if "今天已经签到" in html or "您今日已经签到" in html or "已经签到" in html:
        return {"ok": True, "msg": "TSDM: 今日已签到"}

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
        return {"ok": True, "msg": "TSDM: 签到成功"}
    if "已经签到" in text or "今日已签" in text:
        return {"ok": True, "msg": "TSDM: 今日已签到"}
    return {"ok": False, "msg": f"TSDM: {_plain(text, 160) or '未知结果'}"}


def _run_one(cookie: str) -> list[dict]:
    base = os.environ.get("TSDM_BASE", "https://www.tsdm39.com").rstrip("/")
    headers = {
        "Cookie": cookie,
        "User-Agent": UA,
        "Referer": f"{base}/forum.php",
        "Accept": "text/html,application/xhtml+xml",
    }
    signed = _sign(base, headers)
    if not signed["ok"] and "失效" in signed["msg"]:
        return [signed]
    return [signed, _work(base, headers)]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["TSDM_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 TSDM_COOKIE"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        results.extend(tag(_run_one(cookie), index, len(cookies)))
    return results
