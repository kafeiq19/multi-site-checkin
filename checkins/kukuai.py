"""库库AI (kuku.baidu.com) 每日签到 — 仅标准库。

需要 Secret:
  KUKUAI_COOKIE   浏览器登录 https://kuku.baidu.com/ 后的整段 Cookie
                  多账号：一行一个，或 KUKUAI_COOKIE_2、_3…

接口（登录后，实测）:
  GET  /act/v2/api/conf?conf_key=kukuSignConf   读活动 tid（免登录，换期自动跟随）
  GET  /act/v2/kukuai30/homepage?tid=<tid>      签到状态：signed_today / continuous_days / claimed_days
  POST /act/v2/kukuai30/signin                  form 提交 tid=<tid>；JSON body 会被判参数错误

说明:
  - 签到参数必须是 application/x-www-form-urlencoded 或 query，不能用 JSON body
    （JSON 一律 errno 2 参数错误）。
  - 当天已签时站点返回 errno 10152「already signed」，按成功处理，所以重复跑是安全的。
  - 活动页的「领奖」接口（/act/v2/kukuai30/claimreward）除了 tid 还要站点前端生成的
    额外参数，脚本侧没有可靠复现方式，因此这里不调它；有未领奖励时结果里给一句提示。
  - KUKUAI_DUMP=1 时把 homepage / signin 的原始响应打到日志。
"""
from __future__ import annotations

import json
import os
import urllib.parse
from datetime import datetime, timedelta, timezone

from .http_util import get_text, request

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
BASE = "https://kuku.baidu.com"
ACT_PAGE = f"{BASE}/operation/activitys/kukuPcSignAct/main"
CONF_URL = f"{BASE}/act/v2/api/conf?conf_key=kukuSignConf"

# conf 里当前活动 tid；读不到 conf 时用这个兜底。
DEFAULT_TID = "291651792210"

ERRNO_OK = 0
ERRNO_ALREADY_SIGNED = 10152
ERRNO_NOT_LOGIN = -6
ERRNO_BAD_PARAM = 2
# 活动页要求浏览器指纹（HTJ）与 jsToken，纯 HTTP 请求过不了这层；出现即需人工签到
RISK_ERRNO = {
    8001: "风控参数校验未通过（HTJ 浏览器指纹）",
    8002: "风控参数校验未通过（jsToken）",
    8011: "请求过于频繁",
    8024: "请求过于频繁",
}

BJT = timezone(timedelta(hours=8))  # 签到日期按北京时间算


def _dump(label: str, data: object) -> None:
    if os.environ.get("KUKUAI_DUMP", "").strip() in ("1", "true", "yes"):
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        print(f"  [dump] {label}: {text[:1200]}", flush=True)


def _headers(cookie: str) -> dict[str, str]:
    return {
        "Cookie": cookie,
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": ACT_PAGE,
        "Origin": BASE,
        "X-Requested-With": "XMLHttpRequest",
    }


def _loads(text: str) -> dict:
    try:
        data = json.loads(text or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _get_json(url: str, cookie: str, params: dict | None = None) -> tuple[int, dict]:
    if params:
        url = f"{url}{'&' if '?' in url else '?'}{urllib.parse.urlencode(params)}"
    status, text = get_text(url, headers=_headers(cookie), timeout=20)
    return status, _loads(text)


def activity_tid(cookie: str) -> str:
    """活动 tid 会随换期变化，先从 conf 读，读不到再用兜底值。"""
    _status, data = _get_json(CONF_URL, cookie)
    _dump("conf.activityTid", data.get("data"))
    try:
        conf = data["data"][0]["conf_value"]
        tid = str(conf.get("activityTid") or "").strip()
        if tid.isdigit():
            return tid
    except (KeyError, IndexError, TypeError, AttributeError):
        pass
    return DEFAULT_TID


def _errno(data: dict) -> int | None:
    value = data.get("errno")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.lstrip("-").isdigit():
        return int(value)
    return None


def _msg(data: dict) -> str:
    for key in ("show_msg", "errmsg", "msg", "message"):
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _payload(data: dict) -> dict:
    inner = data.get("data")
    return inner if isinstance(inner, dict) else {}


def _sign(cookie: str, tid: str) -> tuple[int, dict]:
    """签到。必须是 form 编码，JSON body 会被判参数错误。"""
    body = urllib.parse.urlencode({"tid": tid}).encode()
    headers = _headers(cookie)
    headers["Content-Type"] = "application/x-www-form-urlencoded"
    status, raw, _ = request(
        f"{BASE}/act/v2/kukuai30/signin", method="POST", data=body, headers=headers, timeout=20
    )
    return status, _loads(raw.decode("utf-8", errors="replace"))


def _state_suffix(home: dict) -> str:
    """「连签 N 天，累计 M 天」这类补充说明。"""
    payload = _payload(home)
    bits: list[str] = []
    streak = payload.get("continuous_days")
    if isinstance(streak, int) and streak > 0:
        bits.append(f"连签 {streak} 天")
    total = payload.get("total_days")
    if isinstance(total, int) and total > 0:
        bits.append(f"累计 {total} 天")
    return ("，" + "，".join(bits)) if bits else ""


def _pending_rewards(home: dict, today: str) -> str:
    """今天已签但奖励还没领时给一句提示（领奖接口复现不了，只能去页面点）。"""
    payload = _payload(home)
    claimed = payload.get("claimed_days")
    awards = payload.get("daily_awards")
    if not isinstance(claimed, list) or not isinstance(awards, list) or not awards:
        return ""
    if today in claimed:
        return ""
    names = [str(item.get("name")) for item in awards if isinstance(item, dict) and item.get("name")]
    detail = f"（{'、'.join(names[:3])}）" if names else ""
    return f"，今日奖励待领取{detail}，需在活动页手动领"


def _run_one(cookie: str) -> list[dict]:
    tid = activity_tid(cookie)

    status, home = _get_json(f"{BASE}/act/v2/kukuai30/homepage", cookie, {"tid": tid})
    _dump("homepage", home)
    code = _errno(home)
    if status != 200 or not home:
        return [{"ok": False, "msg": f"库库AI: 读签到状态失败 HTTP {status}"}]
    if code == ERRNO_NOT_LOGIN:
        return [{"ok": False, "msg": "库库AI: Cookie 未登录或已过期，请重新抓取 KUKUAI_COOKIE"}]
    if code != ERRNO_OK:
        return [{"ok": False, "msg": f"库库AI: 读签到状态失败 {_msg(home) or f'errno {code}'}"}]

    payload = _payload(home)
    suffix = _state_suffix(home)
    today = datetime.now(BJT).strftime("%Y-%m-%d")
    if payload.get("signed_today") is True:
        return [{"ok": True, "msg": f"库库AI: 今日已签到{suffix}{_pending_rewards(home, today)}"}]

    status, signed = _sign(cookie, tid)
    _dump("signin", signed)
    code = _errno(signed)
    detail = _msg(signed)

    if code in (ERRNO_OK, ERRNO_ALREADY_SIGNED):
        note = "，今日已签到" if code == ERRNO_ALREADY_SIGNED else ""
        return [{"ok": True, "msg": f"库库AI: 签到成功{note}{suffix}"}]
    if code == ERRNO_NOT_LOGIN:
        return [{"ok": False, "msg": f"库库AI: Cookie 失效（{detail or '未登录'}）"}]
    if code in RISK_ERRNO:
        # 站点要求浏览器指纹（HTJ）/ jsToken，纯 HTTP 复现不了：算人工处理，不算脚本失败
        reason = RISK_ERRNO[code]
        hint = f"站点提示：{detail}。" if detail else ""
        return [{
            "ok": False,
            "manual": True,
            "msg": f"库库AI: 签到被活动风控拦截（errno {code}，{reason}）。{hint}"
                   "脚本签到办不到，请在活动页手动签一次",
        }]
    if code == ERRNO_BAD_PARAM:
        return [{
            "ok": False,
            "msg": "库库AI: 签到参数被拒（errno 2 参数错误）。活动换期后 tid 可能变了，"
                   "可用 KUKUAI_DUMP=1 看 conf 里的 activityTid",
        }]
    if status != 200:
        return [{"ok": False, "msg": f"库库AI: 签到失败 HTTP {status} {detail}".strip()}]
    return [{"ok": False, "msg": f"库库AI: 签到失败 {detail or f'errno {code}'}"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["KUKUAI_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 KUKUAI_COOKIE"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        try:
            results.extend(tag(_run_one(cookie), index, len(cookies)))
        except Exception as exc:  # 单个账号异常不影响其它账号
            results.extend(tag([{"ok": False, "msg": f"库库AI: 异常 {exc}"}], index, len(cookies)))
    return results


def _probe() -> int:
    """本地排查：打印 conf / homepage / signin 的原始响应（signin 只读状态，不提交签到）。"""
    from .accounts import credential_values

    cookies = credential_values(["KUKUAI_COOKIE"])
    if not cookies:
        print("未设置 KUKUAI_COOKIE")
        return 2
    cookie = cookies[0]
    os.environ["KUKUAI_DUMP"] = "1"
    tid = activity_tid(cookie)
    print(f"tid={tid}")
    status, home = _get_json(f"{BASE}/act/v2/kukuai30/homepage", cookie, {"tid": tid})
    print(f"homepage HTTP {status}: {json.dumps(home, ensure_ascii=False)[:1500]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_probe())
