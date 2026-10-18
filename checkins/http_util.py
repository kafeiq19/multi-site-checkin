"""Shared HTTP helpers (stdlib only)."""
from __future__ import annotations

import gzip
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)


def _maybe_ungzip(raw: bytes, headers: dict[str, str]) -> bytes:
    enc = ""
    for key, value in headers.items():
        if key.lower() == "content-encoding":
            enc = value.lower()
            break
    if "gzip" in enc or raw[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(raw)
        except OSError:
            return raw
    return raw


def request(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 15,
    decode: str = "utf-8",
) -> tuple[int, bytes, dict[str, str]]:
    hdrs = {"User-Agent": DEFAULT_UA, "Accept-Encoding": "gzip"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            headers = dict(resp.headers)
            return resp.status, _maybe_ungzip(raw, headers), headers
    except urllib.error.HTTPError as e:
        raw = e.read() if e.fp else b""
        headers = dict(e.headers or {})
        return e.code, _maybe_ungzip(raw, headers), headers


def get_text(url: str, **kw) -> tuple[int, str]:
    status, raw, _ = request(url, method="GET", **kw)
    enc = kw.get("decode", "utf-8")
    return status, raw.decode(enc, errors="replace")


# 站点侧的瞬时拦截（WAF 限速、Cloudflare 抖动、5xx）重试一次往往就过去了。
RETRY_STATUS = (403, 408, 425, 429, 500, 502, 503, 504)


def get_text_retry(
    url: str,
    *,
    attempts: int = 3,
    waits: tuple[float, ...] = (2, 6),
    retry_status: tuple[int, ...] = RETRY_STATUS,
    label: str = "",
    **kw,
) -> tuple[int, str]:
    """GET 专用：对瞬时失败做有限次退避重试，日志里留一行。

    只给幂等的读取用。签到、回帖这类有副作用的 POST 不能走这里：
    站点可能已经处理成功，重试会变成重复提交。
    """
    status, text, reason = 0, "", ""
    for attempt in range(1, max(1, attempts) + 1):
        try:
            status, text = get_text(url, **kw)
            reason = f"HTTP {status}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            status, text, reason = 0, "", type(exc).__name__
        if status == 200 or (status and status not in retry_status):
            return status, text
        if attempt >= attempts:
            break
        wait = waits[min(attempt - 1, len(waits) - 1)]
        print(f"  [retry] {label or url}: {reason}，{wait:g}s 后重试", flush=True)
        time.sleep(wait)
    return status, text


def post_form(url: str, form: dict[str, str], **kw) -> tuple[int, str]:
    body = urllib.parse.urlencode(form).encode()
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    headers.update(kw.pop("headers", {}) or {})
    status, raw, _ = request(url, method="POST", data=body, headers=headers, **kw)
    enc = kw.get("decode", "utf-8")
    return status, raw.decode(enc, errors="replace")


def post_json(url: str, obj: Any, **kw) -> tuple[int, Any]:
    body = json.dumps(obj, ensure_ascii=False).encode()
    headers = {"Content-Type": "application/json"}
    headers.update(kw.pop("headers", {}) or {})
    status, raw, _ = request(url, method="POST", data=body, headers=headers, **kw)
    try:
        return status, json.loads(raw.decode("utf-8", errors="replace") or "{}")
    except json.JSONDecodeError:
        return status, {"_raw": raw.decode("utf-8", errors="replace")[:500]}


def post_raw(url: str, body: bytes, headers: dict[str, str], **kw) -> tuple[int, Any]:
    status, raw, _ = request(url, method="POST", data=body, headers=headers, **kw)
    try:
        return status, json.loads(raw.decode("utf-8", errors="replace") or "{}")
    except json.JSONDecodeError:
        return status, {"_raw": raw.decode("utf-8", errors="replace")[:500]}
