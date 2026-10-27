"""哔哩哔哩每日任务（分享视频）— 仅标准库。

需要 Secret:
  BILI_COOKIE   浏览器登录 bilibili.com 后的整段 Cookie（需含 SESSDATA、bili_jct）
  MANGA_COOKIE  已配哔哩哔哩漫画渠道的话可直接复用（同一套 Cookie）
                多账号：一行一个，或 BILI_COOKIE_2、_3…

接口（实测）:
  GET  /x/member/web/exp/reward            每日任务状态 {login, watch, share, coins, ...}
  GET  /x/web-interface/ranking/v2         取一个真实 aid 用来"分享"
  POST /x/web-interface/share/add          aid + type=3 + csrf=bili_jct

说明:
  - 只补「分享视频」这一项：登录/观看是打开客户端和看视频自然完成的，投币要花硬币，都不做。
  - 分享只是记一次分享动作（返回视频的分享计数），不会发到动态。
  - 任务状态是异步更新的：share/add 成功后要过几秒 exp/reward 的 share 才变 true，
    所以这里会轮询确认，避免误报失败。
  - 当天已分享过就直接跳过，重复跑安全。BILI_DUMP=1 打印原始响应。
"""
from __future__ import annotations

import json
import os
import random
import time
import urllib.parse

from .http_util import request

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
REWARD_URL = "https://api.bilibili.com/x/member/web/exp/reward"
RANKING_URL = "https://api.bilibili.com/x/web-interface/ranking/v2?rid=0&type=all"
SHARE_URL = "https://api.bilibili.com/x/web-interface/share/add"
NOT_LOGIN = -101
# SESSDATA 无效时站点不一定给 -101，还会给 -400「请求错误」
BAD_COOKIE = (NOT_LOGIN, -400)
COOKIE_HINT = "哔哩哔哩任务: Cookie 未登录或已失效（code {code}），请重新抓取 BILI_COOKIE"
# 热门榜拉不到时的兜底视频（av170001）
FALLBACK_AID = 170001
CONFIRM_ROUNDS = 4
CONFIRM_WAIT = 2


def _dump(label: str, data: object) -> None:
    if os.environ.get("BILI_DUMP", "").strip() in ("1", "true", "yes"):
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        print(f"  [dump] {label}: {text[:600]}", flush=True)


def _headers(cookie: str) -> dict[str, str]:
    return {
        "Cookie": cookie,
        "User-Agent": UA,
        "Referer": "https://www.bilibili.com/",
        "Origin": "https://www.bilibili.com",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Sec-Fetch-Site": "same-site",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
    }


def _csrf(cookie: str) -> str:
    for part in cookie.split(";"):
        if "=" not in part:
            continue
        name, value = part.strip().split("=", 1)
        if name == "bili_jct":
            return value.strip()
    return ""


def _get_json(url: str, cookie: str) -> dict:
    status, raw, _ = request(url, method="GET", headers=_headers(cookie), timeout=20)
    text = raw.decode("utf-8", errors="replace")
    try:
        data = json.loads(text or "{}")
    except json.JSONDecodeError:
        data = {"_raw": text[:200], "_status": status}
    return data if isinstance(data, dict) else {"_raw": text[:200]}


def _post_form(url: str, form: dict, cookie: str) -> dict:
    body = urllib.parse.urlencode(form).encode()
    headers = _headers(cookie)
    headers["Content-Type"] = "application/x-www-form-urlencoded"
    status, raw, _ = request(url, method="POST", data=body, headers=headers, timeout=20)
    text = raw.decode("utf-8", errors="replace")
    try:
        data = json.loads(text or "{}")
    except json.JSONDecodeError:
        data = {"_raw": text[:200], "_status": status}
    return data if isinstance(data, dict) else {"_raw": text[:200]}


def _code(data: dict) -> int | None:
    value = data.get("code")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.lstrip("-").isdigit():
        return int(value)
    return None


def _tasks(data: dict) -> dict:
    inner = data.get("data")
    return inner if isinstance(inner, dict) else {}


def _pick_aid(cookie: str) -> int:
    data = _get_json(RANKING_URL, cookie)
    items = _tasks(data).get("list")
    if isinstance(items, list) and items:
        picks = [item for item in items if isinstance(item, dict) and isinstance(item.get("aid"), int)]
        if picks:
            return random.choice(picks)["aid"]
    return FALLBACK_AID


def _status_line(tasks: dict) -> str:
    bits = []
    if tasks.get("login") is True:
        bits.append("登录")
    if tasks.get("watch") is True:
        bits.append("观看")
    if tasks.get("share") is True:
        bits.append("分享")
    return f"（已完成 {'/'.join(bits)}）" if bits else ""


def _run_one(cookie: str) -> list[dict]:
    csrf = _csrf(cookie)
    if not csrf:
        return [{"ok": False, "msg": "哔哩哔哩任务: Cookie 缺少 bili_jct，请重新抓取整段 Cookie"}]

    reward = _get_json(REWARD_URL, cookie)
    _dump("exp/reward", reward)
    code = _code(reward)
    if code in BAD_COOKIE:
        return [{"ok": False, "msg": COOKIE_HINT.format(code=code)}]
    if code != 0:
        return [{"ok": False, "msg": f"哔哩哔哩任务: 读任务状态失败 code {code} {reward.get('message') or ''}".strip()}]

    tasks = _tasks(reward)
    if tasks.get("share") is True:
        return [{"ok": True, "msg": f"哔哩哔哩任务: 今日分享任务已完成{_status_line(tasks)}"}]

    aid = _pick_aid(cookie)
    shared = _post_form(SHARE_URL, {"aid": aid, "type": 3, "csrf": csrf}, cookie)
    _dump(f"share/add aid={aid}", shared)
    code = _code(shared)
    message = str(shared.get("message") or "")
    if code in BAD_COOKIE:
        return [{"ok": False, "msg": COOKIE_HINT.format(code=code)}]
    if code != 0 and "频繁" not in message:
        return [{"ok": False, "msg": f"哔哩哔哩任务: 分享失败 {message or f'code {code}'}"}]

    # 任务状态是异步写的，轮询几轮再判定，别把延迟误报成失败。
    for round_no in range(CONFIRM_ROUNDS):
        time.sleep(CONFIRM_WAIT)
        again = _tasks(_get_json(REWARD_URL, cookie))
        if again.get("share") is True:
            return [{"ok": True, "msg": f"哔哩哔哩任务: 分享任务已完成（视频 av{aid}）{_status_line(again)}"}]
        _dump(f"confirm round {round_no + 1}", again)

    return [{"ok": False, "msg": f"哔哩哔哩任务: 分享请求已提交（av{aid}），但任务状态未更新，请稍后手动确认"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["BILI_COOKIE", "MANGA_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 BILI_COOKIE（或 MANGA_COOKIE）"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        try:
            results.extend(tag(_run_one(cookie), index, len(cookies)))
        except Exception as exc:  # 单个账号异常不影响其它账号
            results.extend(tag([{"ok": False, "msg": f"哔哩哔哩任务: 异常 {exc}"}], index, len(cookies)))
    return results


def _probe() -> int:
    """本地排查：打印任务状态原始响应（只读，不分享）。"""
    from .accounts import credential_values

    cookies = credential_values(["BILI_COOKIE", "MANGA_COOKIE"])
    if not cookies:
        print("未设置 BILI_COOKIE")
        return 2
    os.environ["BILI_DUMP"] = "1"
    _dump("exp/reward", _get_json(REWARD_URL, cookies[0]))
    return 0


if __name__ == "__main__":
    raise SystemExit(_probe())
