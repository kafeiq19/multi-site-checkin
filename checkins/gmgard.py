"""绅士之庭 (gmgard.us) 每日签到 — 仅标准库。

需要 Secret:
  GMGARD_COOKIE  浏览器 Cookie 整段复制，必须含 .AspNetCore.Identity.Application
                 （登录 gmgard.us 后，从任意已登录请求的 Cookie 头复制）
                 多账号：一行一个，或 GMGARD_COOKIE_2、_3…

接口（实测 2026-10）:
  POST /api/PunchIn/Do   JSON 体 {}，带登录 Cookie，无需防伪 token
  成功  200  {"Success":true,"Points":2000,"ConsecutiveDays":1,"ExpBonus":1}
  已签  400  {"Success":false,"ErrorMessage":"此日已签","ConsecutiveDays":1,...}
  字段大小写两种格式都出现过，解析时按不区分大小写处理。

Identity Cookie 是滚动续期的：响应带新 Cookie 时回写到 auths/gmgard_state.json
（auths/ 已被 Actions 缓存，跨运行保留）。之后 Secret 里的旧 Cookie 到期失效时
自动改用续期后的；重新抓 Cookie 更新 Secret 后以 Secret 为准。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
PUNCH_URL = "https://gmgard.us/api/PunchIn/Do"
IDENTITY_COOKIE = ".AspNetCore.Identity.Application"


def state_path() -> str:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.environ.get(
        "GMGARD_STATE", os.path.join(root, "auths", "gmgard_state.json")
    )


def load_state() -> dict:
    try:
        with open(state_path(), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    path = state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(tmp, path)


def parse_cookies(header: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in header.split(";"):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def cookie_header(cookies: dict[str, str]) -> str:
    return "; ".join(f"{k}={v}" for k, v in cookies.items())


def _absorb_set_cookie(cookies: dict[str, str], headers: dict[str, str]) -> None:
    # urllib 会把多个 Set-Cookie 拼在一起；值里的 Expires 逗号要避开
    raw = headers.get("Set-Cookie") or headers.get("set-cookie") or ""
    if not raw:
        return
    for part in re.split(r",(?=[^;=]+\s*=)", raw):
        first = part.split(";", 1)[0].strip()
        if "=" in first:
            k, v = first.split("=", 1)
            cookies[k.strip()] = v.strip()


def _field(data: dict, *names: str):
    """响应字段大小写不定（Success/success 都出现过），按不区分大小写取值。"""
    lowered = {k.lower(): v for k, v in data.items()}
    for name in names:
        key = name.lower()
        if key in lowered:
            return lowered[key]
    return None


def punch(cookie_header_str: str) -> tuple[int, object, dict[str, str]]:
    """请求签到接口。返回 (HTTP状态码, 解析出的JSON或原始文本, 响应头)。"""
    headers = {
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Content-Type": "application/json",
        "Cookie": cookie_header_str,
        "Origin": "https://gmgard.us",
        "Referer": "https://gmgard.us/",
        "X-Requested-With": "XMLHttpRequest",
    }
    req = urllib.request.Request(
        PUNCH_URL, data=b"{}", headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            raw = resp.read()
            resp_headers = dict(resp.headers)
            status = resp.status
    except urllib.error.HTTPError as e:
        raw = e.read() if e.fp else b""
        resp_headers = dict(e.headers or {})
        status = e.code
    text = raw.decode("utf-8", errors="replace")
    try:
        return status, json.loads(text or "null"), resp_headers
    except ValueError:
        return status, text, resp_headers


def _judge(status: int, data: object) -> dict | None:
    """把接口返回归类成结果；None 表示没认出来。"""
    if not isinstance(data, dict):
        return None
    success = _field(data, "success")
    days = _field(data, "consecutiveDays")
    days_part = f"连签{days}天" if isinstance(days, int) else ""
    if success is True:
        points = _field(data, "points")
        exp = _field(data, "expBonus")
        parts = ["绅士之庭: 签到成功"]
        if isinstance(points, int):
            parts.append(f"积分+{points}")
        if exp:
            parts.append(f"经验加成x{exp}")
        if days_part:
            parts.append(days_part)
        return {"ok": True, "msg": " ".join(parts)}
    if success is False:
        err = str(_field(data, "errorMessage", "message", "error") or "")
        if status in (400, 409) or "已签" in err or "重复" in err or "already" in err.lower():
            return {"ok": True, "msg": f"绅士之庭: 今日已签到 {days_part}".rstrip()}
        return {"ok": False, "msg": f"绅士之庭: 签到失败 {err or data}"[:180]}
    return None


def _run_one(seed: str) -> list[dict]:
    cookies = parse_cookies(seed)
    if not any(k.lower() == IDENTITY_COOKIE.lower() for k in cookies):
        return [{"ok": False, "msg": "GMGARD_COOKIE 缺少 .AspNetCore.Identity.Application"}]

    state = load_state()
    key = hashlib.sha1(seed.encode()).hexdigest()[:12]
    stored = (state.get(key) or {}).get("cookie", "")
    # Secret 里的新 Cookie 优先；它失效了再用上次续期存下来的
    candidates = [seed] + ([stored] if stored and stored != seed else [])

    last = None
    for index, current in enumerate(candidates):
        jar = parse_cookies(current)
        status, data, resp_headers = punch(cookie_header(jar))
        _absorb_set_cookie(jar, resp_headers)
        merged = cookie_header(jar)
        if merged != current and IDENTITY_COOKIE.lower() in merged.lower():
            state[key] = {"cookie": merged, "updated": int(time.time())}
            save_state(state)

        hit = _judge(status, data)
        if hit:
            return [hit]
        if status in (401, 403):
            last = {"ok": False, "msg": f"绅士之庭: Cookie 失效 (HTTP {status})，请重新抓取"}
            continue  # 换续期存档再试
        brief = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        return [{"ok": False, "msg": f"绅士之庭: 未识别的返回 HTTP {status} {str(brief)[:140]}"}]
    return [last] if last else [{"ok": False, "msg": "绅士之庭: 未能签到"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    raws = credential_values(["GMGARD_COOKIE"])
    if not raws:
        return [{"ok": False, "msg": "未设置 GMGARD_COOKIE"}]
    results: list[dict] = []
    for index, raw in enumerate(raws, 1):
        try:
            results.extend(tag(_run_one(raw), index, len(raws)))
        except Exception as e:
            results.extend(tag([{"ok": False, "msg": f"绅士之庭: 异常 {e}"}], index, len(raws)))
        if index < len(raws):
            time.sleep(1)
    return results
