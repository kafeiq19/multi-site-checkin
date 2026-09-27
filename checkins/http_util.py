"""Shared HTTP helpers (stdlib only)."""
from __future__ import annotations

import gzip
import json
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
