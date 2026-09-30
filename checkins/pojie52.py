"""吾爱破解 (52pojie.cn) 每日签到 — 仅标准库。

需要 Secret:
  POJIE_COOKIE   浏览器 Cookie（需含 *_saltkey 与 *_auth）

流程：
  1. 访问首页判断是否已签（wbs.png = 已签，qds.png = 未签）
  2. 未签则申请每日任务 (id=2) 并领取奖励
  3. 全程自动穿透网宿 WZWS WAF 挑战盾（纯 Python，无浏览器）
"""
from __future__ import annotations

import gzip
import json
import re
import time
import urllib.error
import urllib.request
from typing import Optional

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)
BASE = "https://www.52pojie.cn"
HOME = f"{BASE}/"
APPLY = f"{BASE}/home.php?mod=task&do=apply&id=2&referer=%2F"
DRAW = f"{BASE}/home.php?mod=task&do=draw&id=2"


# ─── cookie-aware HTTP session (stdlib) ──────────────────────────────


class _Session:
    def __init__(self, cookie_header: str = "") -> None:
        self.cookies: dict[str, str] = {}
        for part in cookie_header.split(";"):
            part = part.strip()
            if "=" in part:
                k, v = part.split("=", 1)
                self.cookies[k.strip()] = v.strip()
        self.headers = {
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Accept-Encoding": "gzip",
            "Connection": "close",
        }

    def _cookie_header(self) -> str:
        return "; ".join(f"{k}={v}" for k, v in self.cookies.items())

    def _absorb_set_cookie(self, headers: dict[str, str]) -> None:
        # urllib may join multiple Set-Cookie headers
        raw = headers.get("Set-Cookie") or headers.get("set-cookie") or ""
        if not raw:
            return
        # split carefully: cookie values can contain commas in Expires
        parts = re.split(r",(?=[^;=]+=)", raw)
        for part in parts:
            first = part.split(";", 1)[0].strip()
            if "=" in first:
                k, v = first.split("=", 1)
                self.cookies[k.strip()] = v.strip()

    def request(
        self,
        url: str,
        *,
        method: str = "GET",
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: int = 25,
    ) -> tuple[int, str]:
        hdrs = dict(self.headers)
        if headers:
            hdrs.update(headers)
        hdrs["Cookie"] = self._cookie_header()
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                rh = dict(resp.headers)
                status = resp.status
        except urllib.error.HTTPError as e:
            raw = e.read() if e.fp else b""
            rh = dict(e.headers or {})
            status = e.code
        self._absorb_set_cookie(rh)
        raw = self._ungzip(raw, rh)
        return status, self._decode(raw, rh)

    @staticmethod
    def _ungzip(raw: bytes, headers: dict[str, str]) -> bytes:
        enc = ""
        for k, v in headers.items():
            if k.lower() == "content-encoding":
                enc = v.lower()
                break
        if "gzip" in enc or raw[:2] == b"\x1f\x8b":
            try:
                return gzip.decompress(raw)
            except OSError:
                return raw
        return raw

    @staticmethod
    def _decode(raw: bytes, headers: dict[str, str]) -> str:
        ctype = headers.get("Content-Type") or headers.get("content-type") or ""
        m = re.search(r"charset=([\w-]+)", ctype, re.I)
        candidates = [m.group(1)] if m else []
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


# ─── WZWS WAF solver (stdlib) ────────────────────────────────────────


def _calc_answer(question: str, factor: int) -> str:
    d = 0
    s = 1
    for p, ch in enumerate(question):
        d = 2 * (d + ord(ch))
        s = 2 * (s + p + 1)
    d = d * factor + s
    return f"WZWS_CONFIRM_PREFIX_LABEL{d}"


def _encode_custom_base64(data: bytes, chars: str) -> str:
    out: list[str] = []
    i = 0
    n = len(data)
    while i < n:
        f = data[i]
        i += 1
        if i == n:
            out.append(chars[f >> 2])
            out.append(chars[(f & 3) << 4])
            out.append("==")
            break
        u = data[i]
        i += 1
        if i == n:
            out.append(chars[f >> 2])
            out.append(chars[((f & 3) << 4) | ((u & 0xF0) >> 4)])
            out.append(chars[(u & 0xF) << 2])
            out.append("=")
            break
        z = data[i]
        i += 1
        out.append(chars[f >> 2])
        out.append(chars[((f & 3) << 4) | ((u & 0xF0) >> 4)])
        out.append(chars[((u & 0xF) << 2) | ((z & 0xC0) >> 6)])
        out.append(chars[z & 0x3F])
    return "".join(out)


def _build_fp_payload(ts: int, answer: str) -> dict:
    y = (ts % 10) or 10
    plugins = [
        {"name": "PDF Viewer", "description": "Portable Document Format", "filename": "internal-pdf-viewer", "mimetypes": [{"type": "application/pdf", "suffixes": "pdf"}, {"type": "text/pdf", "suffixes": "pdf"}]},
        {"name": "Chrome PDF Viewer", "description": "Portable Document Format", "filename": "internal-pdf-viewer", "mimetypes": [{"type": "application/pdf", "suffixes": "pdf"}, {"type": "text/pdf", "suffixes": "pdf"}]},
        {"name": "Chromium PDF Viewer", "description": "Portable Document Format", "filename": "internal-pdf-viewer", "mimetypes": [{"type": "application/pdf", "suffixes": "pdf"}, {"type": "text/pdf", "suffixes": "pdf"}]},
        {"name": "Microsoft Edge PDF Viewer", "description": "Portable Document Format", "filename": "internal-pdf-viewer", "mimetypes": [{"type": "application/pdf", "suffixes": "pdf"}, {"type": "text/pdf", "suffixes": "pdf"}]},
        {"name": "WebKit built-in PDF", "description": "Portable Document Format", "filename": "internal-pdf-viewer", "mimetypes": [{"type": "application/pdf", "suffixes": "pdf"}, {"type": "text/pdf", "suffixes": "pdf"}]},
    ]
    fp_infos = {
        "errors": {},
        "plugins": {
            "details": plugins,
            "names": [p["name"] for p in plugins],
            "fp": "9772d5556d57fcc8177f76029bfd92ef",
        },
        "fonts": {
            "names": ["Arial", "Arial Black", "Calibri", "Comic Sans MS", "Courier New", "Georgia", "Helvetica", "Impact", "Segoe UI", "Tahoma", "Times New Roman", "Verdana"],
            "fp": "1b16b21419cf4eed8bdae341d01ae629",
        },
        "screenObject": {
            "screenResolution": [1920, 1080],
            "availableScreenResolution": [1920, 1040],
            "colorDepth": 24,
            "availTop": 0,
            "availLeft": 0,
            "isExtended": False,
            "pixelDepth": 24,
            "orientation": {"angle": 0, "type": "landscape-primary"},
        },
        "intlObject": {
            "locale": "zh-CN",
            "calendar": "gregory",
            "numberingSystem": "latn",
            "timeZone": "Asia/Shanghai",
            "year": "numeric",
            "month": "numeric",
            "day": "numeric",
            "timezoneOffset": -480,
        },
        "touchSupport": [0, False, False],
        "audio": "124.04347527516074",
        "webdriver": False,
        "webGL": {
            "webgl_version": "WebGL 1.0 (OpenGL ES 2.0 Chromium)",
            "webgl_vendor_and_renderer": "Google Inc. (NVIDIA)~ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 Laptop GPU Direct3D11 vs_5_0 ps_5_0, D3D11)",
            "webgl_unmasked_renderer": "ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 Laptop GPU Direct3D11 vs_5_0 ps_5_0, D3D11)",
            "webgl_unmasked_vendor": "Google Inc. (NVIDIA)",
            "webgl_aliased_point_size_range": [1, 1024],
            "webgl_fragment_shader_medium_int_precision_rangeMax": 30,
            "webgl_fragment_shader_medium_int_precision_rangeMin": 31,
            "fp": "ba6faa254e58a06a3de7ed87b7f1f4e5",
        },
        "canvas": {"canvas_winding": True, "fp": "5f1789b44d2008b266b283ffa91bb040"},
        "deviceInfos": {"deviceMemory": 8, "hardwareConcurrency": 16},
        "storageObject": {
            "localStorage": True,
            "openDatabase": False,
            "indexedDb": True,
            "sessionStorage": True,
            "addBehavior": False,
        },
        "navigatorObject": {
            "userAgent": UA,
            "platform": "Win32",
            "vendor": "Google Inc.",
            "language": "zh-CN",
            "languages": ["zh-CN", "zh", "en"],
            "productSub": "20030107",
        },
        "functions": {"eval_tostring_length": 33},
        "dateTime": {"timestamp": ts},
        "fp": "11f1f389f6f17388040dfca306404b31",
        "protocol": "https",
    }
    for section in fp_infos.values():
        if isinstance(section, dict):
            x = 0
            for val in section.values():
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    x += int(val)
                elif isinstance(val, str):
                    x += len(val)
                else:
                    x += y
            if x:
                section["verify"] = x * y
    return {
        "fp_infos": fp_infos,
        "answer": answer,
        "hostname": "www.52pojie.cn",
        "scheme": "https",
    }


def _is_waf_page(text: str) -> bool:
    return ("wzwsquestion" in text or "LZ=" in text) and "waf_zw_verify" in text


def _extract_waf_params(html: str) -> Optional[tuple[str, int, str, str]]:
    m_q = re.search(r"wzwsquestion='(\d+)'", html) or re.search(r"LZ='(\d+)'", html)
    m_f = re.search(r"wzwsfactor='(\d+)'", html) or re.search(r"LJ='(\d+)'", html)
    m_b = re.search(r"base64_chars='([^']+)'", html) or re.search(r"LE='([^']+)'", html)
    m_api = re.search(r"dynamicapi='([^']+)'", html)
    if m_q and m_f and m_b:
        return (
            m_q.group(1),
            int(m_f.group(1)),
            m_b.group(1),
            m_api.group(1) if m_api else "/waf_zw_verify",
        )
    return None


def _bypass_waf(sess: _Session, url: str, html: str) -> bool:
    params = _extract_waf_params(html)
    if not params:
        return False
    question, factor, chars, api = params
    ts = int(time.time() * 1000)
    answer = _calc_answer(question, factor)
    payload = _build_fp_payload(ts, answer)
    encoded = _encode_custom_base64(
        json.dumps(payload, separators=(",", ":")).encode("utf-8"), chars
    )
    api_url = f"{BASE}{api}" if api.startswith("/") else api
    headers = {
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Referer": url,
        "Origin": BASE,
        "X-Requested-With": "XMLHttpRequest",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
    }
    for attempt in range(1, 4):
        status, body = sess.request(
            api_url, method="POST", data=encoded.encode("utf-8"), headers=headers
        )
        if status == 200 and ("ok" in body.lower() or not _is_waf_page(body)):
            return True
        time.sleep(1.5 * attempt)
    return False


def _get(sess: _Session, url: str, referer: str | None = None) -> tuple[int, str]:
    headers: dict[str, str] = {
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "same-origin" if referer else "none",
        "Upgrade-Insecure-Requests": "1",
    }
    if referer:
        headers["Referer"] = referer
    status, text = sess.request(url, headers=headers)
    if _is_waf_page(text):
        if _bypass_waf(sess, url, text):
            time.sleep(2)
            status, text = sess.request(url, headers=headers)
    return status, text


# ─── page parsing ────────────────────────────────────────────────────


def _message_from(text: str) -> str:
    m = re.search(r'id="messagetext"[^>]*>\s*<p>(.*?)</p>', text, re.S)
    if not m:
        return ""
    return re.sub(r"<[^>]+>", "", m.group(1)).strip()


def _classify(text: str) -> dict | None:
    if "需要先登录" in text or "您需要先登录" in text:
        return {"ok": False, "msg": "Cookie 失效，请重新抓取 POJIE_COOKIE"}
    if "wbs.png" in text or "暂无新任务" in text:
        return {"ok": True, "msg": "52破解: 今日已签到"}
    msg = _message_from(text)
    if "恭喜" in msg:
        return {"ok": True, "msg": f"52破解: 签到成功 ({msg})"}
    if any(s in msg for s in ("已申请过此任务", "不是进行中的任务", "任务已完成", "已经完成")):
        return {"ok": True, "msg": "52破解: 今日已签到"}
    if any(s in text for s in ("不是进行中的任务", "已经完成", "今日已签到")):
        return {"ok": True, "msg": "52破解: 今日已签到"}
    return None


# ─── main flow ───────────────────────────────────────────────────────


def _login_cookie(header: str) -> str:
    kept: list[str] = []
    for part in header.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name = part.split("=", 1)[0].strip()
        if (
            name.startswith("htV")
            or name.startswith("htC")
            or name.endswith("_saltkey")
            or name.endswith("_auth")
        ):
            kept.append(part)
    return "; ".join(kept)


def _run_one(raw: str) -> list[dict]:
    cookie = _login_cookie(raw)
    if "saltkey" not in cookie or "auth" not in cookie:
        return [{"ok": False, "msg": "POJIE_COOKIE 缺少 saltkey 或 auth"}]

    sess = _Session(cookie)

    # 1) home: login + sign status
    status, text = _get(sess, HOME)
    if status == 403 or "403 Forbidden" in text:
        time.sleep(3)
        status, text = _get(sess, HOME + f"?_={int(time.time() * 1000)}")
    if status != 200:
        return [{"ok": False, "msg": f"52破解: 首页 HTTP {status}"}]
    if _is_waf_page(text) or "请完成安全验证" in text:
        return [{"ok": False, "msg": "52破解: 首页 WAF 穿透失败"}]
    if "退出" not in text:
        return [{"ok": False, "msg": "Cookie 失效，请重新抓取 POJIE_COOKIE"}]

    hit = _classify(text)
    if hit:
        return [hit]
    if "qds.png" not in text:
        return [{"ok": False, "msg": "52破解: 已登录但没找到签到图标"}]

    # 2) apply task
    time.sleep(2.5)
    status, apply_text = _get(sess, APPLY, referer=HOME)
    if "需要先登录" in apply_text or "您需要先登录" in apply_text:
        return [{"ok": False, "msg": "Cookie 失效，请重新抓取 POJIE_COOKIE"}]

    # 3) draw reward
    time.sleep(3)
    status, draw_text = _get(sess, DRAW, referer=APPLY)
    hit = _classify(draw_text)
    if hit:
        return [hit]

    msg = _message_from(draw_text)
    if msg:
        if any(s in msg for s in ("恭喜", "完成", "奖励", "已申请")):
            return [{"ok": True, "msg": f"52破解: 签到成功 ({msg})"}]
        return [{"ok": False, "msg": f"52破解: {msg}"}]
    if "wbs.png" in draw_text:
        return [{"ok": True, "msg": "52破解: 今日已签到"}]
    brief = re.sub(r"\s+", " ", draw_text)[:80]
    return [{"ok": False, "msg": f"52破解: 未识别签到结果 {brief}"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    raws = credential_values(["POJIE_COOKIE", "POJIE"])
    if not raws:
        return [{"ok": False, "msg": "未设置 POJIE_COOKIE"}]
    results: list[dict] = []
    for index, raw in enumerate(raws, 1):
        try:
            results.extend(tag(_run_one(raw), index, len(raws)))
        except Exception as e:
            results.extend(tag([{"ok": False, "msg": f"52破解: 异常 {e}"}], index, len(raws)))
    return results
