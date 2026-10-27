"""库库AI (kuku.baidu.com) 每日签到 — 仅标准库。

需要 Secret:
  KUKUAI_COOKIE   浏览器登录 https://kuku.baidu.com/ 后的整段 Cookie
                  多账号：一行一个，或 KUKUAI_COOKIE_2、_3…

接口（登录后）:
  GET  /act/v2/api/conf?conf_key=kukuSignConf   读活动 tid（免登录，用来自动跟随活动换期）
  GET  /act/v2/kukuai30/homepage?tid=<tid>      当日签到状态、连签天数、积分
  POST /act/v2/kukuai30/signin                  签到（活动口径每次 signPoint 积分，现为 10）
  POST /act/v2/kukuai30/claimreward             补领奖励（有可领奖励时才调）

说明:
  签到页本身是 AMIS 配置驱动，前端还会带上一串风控参数（htj 指纹 + jsToken，
  对应错误码 8001/8002）。这些参数由浏览器前端 SDK 生成，脚本只提交能自行构造的
  部分；站点若强制校验，会在结果里以 [FAIL] + 错误码形式提示，不会静默算成功。
  KUKUAI_DUMP=1 时把原始响应打到日志，便于对字段。
"""
from __future__ import annotations

import json
import os
import urllib.parse

from .http_util import get_text, post_json

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
BASE = "https://kuku.baidu.com"
ACT_PAGE = f"{BASE}/operation/activitys/kukuPcSignAct/main"
CONF_URL = f"{BASE}/act/v2/api/conf?conf_key=kukuSignConf"
JS_TOKEN_URL = f"{BASE}/operation/activitys/api/getJsToken"

# 活动页当前用的 tid；conf 读不到时的兜底值。
DEFAULT_TID = "291651792210"
APP = "genflow"

# 站点错误码
ERRNO_OK = 0
ERRNO_NOT_LOGIN = (-6, -1, 1)
ERRNO_CHEAT = {8001: "风控参数缺失（HTJ）", 8002: "风控参数缺失（jsToken）",
               8011: "请求过于频繁", 8024: "请求过于频繁"}


def _dump(label: str, data: object) -> None:
    if os.environ.get("KUKUAI_DUMP", "").strip() in ("1", "true", "yes"):
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        print(f"  [dump] {label}: {text[:800]}", flush=True)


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


def _get_json(url: str, cookie: str, params: dict | None = None, timeout: int = 20) -> tuple[int, dict]:
    if params:
        url = f"{url}{'&' if '?' in url else '?'}{urllib.parse.urlencode(params)}"
    status, text = get_text(url, headers=_headers(cookie), timeout=timeout)
    return status, _loads(text)


def activity_tid(cookie: str) -> str:
    """从 conf 读当前活动 tid，读不到就用兜底值。"""
    status, data = _get_json(CONF_URL, cookie)
    _dump("conf", data)
    try:
        conf = data["data"][0]["conf_value"]
        tid = str(conf.get("activityTid") or "").strip()
        if tid.isdigit():
            return tid
    except (KeyError, IndexError, TypeError, AttributeError):
        pass
    return DEFAULT_TID


def _js_token(cookie: str) -> str:
    """签到页会带上 jsToken；拿不到就留空，由站点自行判断。"""
    status, data = _get_json(JS_TOKEN_URL, cookie)
    _dump("getJsToken", data)
    inner = data.get("data")
    token = inner.get("jsToken") if isinstance(inner, dict) else None
    if isinstance(token, str) and token and "function" not in token[:60]:
        return token
    return ""


def _signed_today(home: dict) -> bool | None:
    """从 homepage 里尽力判断今天签没签；判断不出来返回 None。"""
    payload = home.get("data")
    if not isinstance(payload, dict):
        return None
    for key in ("is_sign", "is_signed", "signed", "today_signed", "sign_status",
                "is_sign_today", "has_signed", "signInStatus"):
        value = payload.get(key)
        if isinstance(value, bool):
            return value
        if isinstance(value, int) and value in (0, 1):
            return bool(value)
        if isinstance(value, str) and value.isdigit():
            return value == "1"
    return None


def _streak(home: dict) -> int | None:
    payload = home.get("data")
    if not isinstance(payload, dict):
        return None
    for key in ("continuous_days", "sign_days", "continuous_day", "sign_count",
                "total_sign_days", "days"):
        value = payload.get(key)
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
    return None


def _nickname(home: dict) -> str:
    payload = home.get("data")
    if not isinstance(payload, dict):
        return ""
    for key in ("uname", "user_name", "username", "name", "nickname"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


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


def _sign(cookie: str, tid: str, token: str) -> tuple[int, dict]:
    body = {
        "tid": tid,
        "app": APP,
        "clienttype": 0,
        "js_env": "h5",
    }
    if token:
        body["jsToken"] = token
    status, data = post_json(
        f"{BASE}/act/v2/kukuai30/signin", body, headers=_headers(cookie), timeout=20
    )
    return status, data if isinstance(data, dict) else {}


def _claim(cookie: str, tid: str) -> tuple[int, dict]:
    status, data = post_json(
        f"{BASE}/act/v2/kukuai30/claimreward",
        {"tid": tid, "app": APP, "clienttype": 0, "js_env": "h5"},
        headers=_headers(cookie),
        timeout=20,
    )
    return status, data if isinstance(data, dict) else {}


def _run_one(cookie: str) -> list[dict]:
    tid = activity_tid(cookie)

    status, home = _get_json(f"{BASE}/act/v2/kukuai30/homepage", cookie, {"tid": tid})
    _dump("homepage", home)
    code = _errno(home)
    if status != 200 or not home:
        return [{"ok": False, "msg": f"库库AI: 读签到状态失败 HTTP {status}"}]
    if code == ERRNO_NOT_LOGIN or (code is not None and code < 0):
        return [{"ok": False, "msg": "库库AI: Cookie 未登录或已过期，请重新抓取 KUKUAI_COOKIE"}]
    if code != ERRNO_OK:
        detail = _msg(home) or f"errno {code}"
        return [{"ok": False, "msg": f"库库AI: 读签到状态失败 {detail}"}]

    name = _nickname(home) or "库库AI"
    streak = _streak(home)
    streak_s = f"，连签 {streak} 天" if streak is not None else ""

    if _signed_today(home) is True:
        return [{"ok": True, "msg": f"库库AI: {name} 今日已签到{streak_s}"}]

    token = _js_token(cookie)
    status, signed = _sign(cookie, tid, token)
    _dump("signin", signed)
    code = _errno(signed)
    detail = _msg(signed)

    if code == ERRNO_OK:
        results = [{"ok": True, "msg": f"库库AI: {name} 签到成功{streak_s}"}]
        claimed_status, claimed = _claim(cookie, tid)
        _dump("claimreward", claimed)
        claim_code = _errno(claimed)
        if claim_code == ERRNO_OK:
            results.append({"ok": True, "msg": f"库库AI: {name} 奖励已领取"})
        else:
            reason = _msg(claimed) or f"errno {claim_code}"
            results.append({"ok": True, "msg": f"库库AI: {name} 无可领奖励（{reason}）"})
        return results

    if code in ERRNO_CHEAT:
        return [{
            "ok": False,
            "msg": (f"库库AI: {name} 被站点风控拦截（{ERRNO_CHEAT[code]}）。"
                    "该活动校验浏览器指纹，脚本签到不可用，请手动签到"),
        }]
    if code == ERRNO_NOT_LOGIN or (code is not None and code < 0):
        return [{"ok": False, "msg": f"库库AI: {name} Cookie 失效（{detail or f'errno {code}'}）"}]
    if any(word in detail for word in ("已签", "已经签到", "重复")):
        return [{"ok": True, "msg": f"库库AI: {name} 今日已签到{streak_s}"}]
    if status != 200:
        return [{"ok": False, "msg": f"库库AI: {name} 签到失败 HTTP {status} {detail}".strip()}]
    return [{"ok": False, "msg": f"库库AI: {name} 签到失败 {detail or f'errno {code}'}"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["KUKUAI_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 KUKUAI_COOKIE"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        try:
            results.extend(tag(_run_one(cookie), index, len(cookies)))
        except Exception as exc:  # 单个账号异常不拖垮其它账号
            results.extend(tag([{"ok": False, "msg": f"库库AI: 异常 {exc}"}], index, len(cookies)))
    return results


def _probe() -> int:
    """本地排查用：打印 conf / homepage 的原始响应。"""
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
    print(f"homepage HTTP {status}: {json.dumps(home, ensure_ascii=False)[:1200]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_probe())
