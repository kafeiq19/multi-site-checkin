"""AI风月 (aisearches.xyz) 每日签到 — 仅标准库。

需要 Secret:
  AISEARCHES_COOKIE   浏览器登录后的 Cookie
                      多账号：一行一个，或 AISEARCHES_COOKIE_2、_3…

接口（登录后）:
  GET https://aisearches.xyz/console/api/monthly_calendar?date=YYYY-MM&sign_in_type=3
  GET https://aisearches.xyz/console/api/sign_in
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from .http_util import get_text

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
BASE = "https://aisearches.xyz/console/api"
PROFILE = "https://aisearches.xyz/go/api/account/profile"
SIGN_IN_TYPE = 3  # SignInRewardType.checkin
BJT = timezone(timedelta(hours=8))


def _headers(cookie: str, referer: str = "https://aisearches.xyz/zh/checkin") -> dict[str, str]:
    return {
        "Cookie": cookie,
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Referer": referer,
        "Origin": "https://aisearches.xyz",
        "X-Timezone": "Asia/Shanghai",
        "X-Language": "zh-Hans",
    }


def _loads(text: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _payload(data: dict) -> dict:
    inner = data.get("data")
    return inner if isinstance(inner, dict) else data


def _is_guest(data: dict) -> bool:
    if data.get("code") == "guest_limit":
        return True
    payload = _payload(data)
    if payload.get("is_trial_account") is True:
        return True
    name = str(payload.get("name") or "")
    return name in ("", "Guest")


def _get(url: str, cookie: str) -> tuple[int, dict]:
    status, text = get_text(url, headers=_headers(cookie), timeout=20)
    return status, _loads(text)


def _already_signed(calendar: dict, today: str) -> bool:
    days = calendar.get("calendar")
    if isinstance(days, list):
        for item in days:
            if isinstance(item, dict) and item.get("date") == today and item.get("signed"):
                return True
    return calendar.get("can_sign_in_today") is False


def _run_one(cookie: str) -> list[dict]:
    now = datetime.now(BJT)
    month = now.strftime("%Y-%m")
    today = now.strftime("%Y-%m-%d")

    status, profile = _get(PROFILE, cookie)
    if status != 200 or not profile:
        return [{"ok": False, "msg": f"AI风月: 读账号失败 HTTP {status}"}]
    if _is_guest(profile):
        return [{"ok": False, "msg": "AI风月: Cookie 未登录或已过期，请重新抓取 AISEARCHES_COOKIE"}]
    account = _payload(profile)
    name = str(account.get("name") or "AI风月")

    cal_q = urlencode({"date": month, "sign_in_type": str(SIGN_IN_TYPE)})
    status, cal_raw = _get(f"{BASE}/monthly_calendar?{cal_q}", cookie)
    if cal_raw.get("code") == "guest_limit":
        return [{"ok": False, "msg": f"AI风月: {name} Cookie 失效（游客限制）"}]
    calendar = _payload(cal_raw)
    streak = calendar.get("consecutive_days")
    streak_s = f"，连签 {streak} 天" if streak not in (None, "") else ""

    if status == 200 and calendar and _already_signed(calendar, today):
        return [{"ok": True, "msg": f"AI风月: {name} 今日已签到{streak_s}"}]

    status, signed = _get(f"{BASE}/sign_in", cookie)
    code = signed.get("code")
    result = str(signed.get("result") or "")
    msg = str(signed.get("message") or signed.get("msg") or "")
    data = _payload(signed)
    if code == "guest_limit":
        return [{"ok": False, "msg": f"AI风月: {name} Cookie 失效（游客限制）"}]
    if any(s in msg for s in ("已签", "已经签到", "重复签到", "already")):
        return [{"ok": True, "msg": f"AI风月: {name} 今日已签到"}]
    ok = status == 200 and code not in ("fail", "guest_limit") and result != "fail"
    if ok and (code in (0, 100000, "0", "100000", None) or result in ("success", "ok", "")):
        reward = data.get("reward") or data.get("points") or data.get("stardust")
        extra = f"，奖励 {reward}" if reward not in (None, "") else ""
        days = data.get("consecutive_days") or streak
        days_s = f"，连签 {days} 天" if days not in (None, "") else streak_s
        return [{"ok": True, "msg": f"AI风月: {name} 签到成功{days_s}{extra}"}]
    detail = msg or json.dumps(signed, ensure_ascii=False)[:160] or f"HTTP {status}"
    return [{"ok": False, "msg": f"AI风月: {name} 签到失败 {detail}"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["AISEARCHES_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 AISEARCHES_COOKIE"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        results.extend(tag(_run_one(cookie), index, len(cookies)))
    return results
