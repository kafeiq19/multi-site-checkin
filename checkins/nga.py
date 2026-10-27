"""NGA 玩家社区 (bbs.nga.cn) 每日签到 — 仅标准库。

需要 Secret:
  NGA_COOKIE   浏览器登录 bbs.nga.cn 后的整段 Cookie（需含 ngaPassportUid / ngaPassportCid）
               多账号：一行一个，或 NGA_COOKIE_2、_3…

接口（登录后，实测）:
  POST /nuke.php?__lib=check_in&__act=get_stat&__output=14    连签 / 累签 / 铜币
  POST /nuke.php?__lib=check_in&__act=check_in&__output=14    签到

说明:
  - 库名是 check_in（带下划线），不是 checkin；动作名同样。
  - 必须带 User-Agent: Nga_Official（普通浏览器 UA 会被拒），POST 空 body，form 编码。
  - 当天已签返回 code=1 且 msg 含「已经签到」，按成功处理，重复跑安全。
  - Cookie 失效时返回 HTML 而不是 JSON，脚本按「未登录」报错。
  - 这套是网页/APP 同源的签到接口，只签到不做任务（视频、分享等任务不在本渠道范围）。
"""
from __future__ import annotations

import json
import os

from .http_util import request

BASE = "https://bbs.nga.cn/nuke.php"
UA = "Nga_Official"

ERRNO_OK = 0
# 未登录和「今天已签到」都可能是 code 1，所以只能靠 msg 文案区分，这里不按 code 派发。


def _dump(label: str, data: object) -> None:
    if os.environ.get("NGA_DUMP", "").strip() in ("1", "true", "yes"):
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        print(f"  [dump] {label}: {text[:800]}", flush=True)


def _headers(cookie: str) -> dict[str, str]:
    return {
        "Cookie": cookie,
        "User-Agent": UA,
        "X-User-Agent": UA,
        "Referer": "https://bbs.nga.cn/",
        "Origin": "https://bbs.nga.cn",
        "Content-Type": "application/x-www-form-urlencoded",
    }


def _call(cookie: str, act: str) -> dict:
    url = f"{BASE}?__lib=check_in&__act={act}&__output=14"
    status, raw, _ = request(url, method="POST", data=b"", headers=_headers(cookie), timeout=25)
    text = raw.decode("utf-8", errors="replace")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = {"_raw": text[:300], "_status": status}
    if not isinstance(data, dict):
        data = {"_raw": text[:300], "_status": status}
    _dump(act, data)
    return data


def _code(data: dict) -> int | None:
    value = data.get("code")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.lstrip("-").isdigit():
        return int(value)
    return None


def _result_list(data: dict) -> list:
    result = data.get("result")
    return result if isinstance(result, list) else []


def _stats(data: dict) -> dict:
    """get_stat 的 result[0] 是签到统计，result[1] 是铜币。"""
    items = _result_list(data)
    stat = items[0] if items and isinstance(items[0], dict) else {}
    money = items[1] if len(items) > 1 and isinstance(items[1], dict) else {}
    return {"stat": stat, "money": money}


def _stat_line(cookie: str) -> str:
    data = _call(cookie, "get_stat")
    if _code(data) != ERRNO_OK:
        return ""
    info = _stats(data)
    stat, money = info["stat"], info["money"]
    bits: list[str] = []
    if isinstance(stat.get("continued"), int):
        bits.append(f"连签 {stat['continued']} 天")
    if isinstance(stat.get("sum"), int):
        bits.append(f"累签 {stat['sum']} 天")
    if isinstance(money.get("money"), int):
        bits.append(f"铜币 {money['money']}")
    return ("，" + "，".join(bits)) if bits else ""


def _not_logged(data: dict) -> bool:
    """未登录时 NGA 返回 HTML 页面，JSON 解析不出来。"""
    return "_raw" in data and not isinstance(data.get("code"), int)


def _run_one(cookie: str) -> list[dict]:
    stats = _stat_line(cookie)
    data = _call(cookie, "check_in")
    if _not_logged(data):
        return [{"ok": False, "msg": "NGA: Cookie 未登录或已失效，请重新抓取 NGA_COOKIE"}]

    code = _code(data)
    items = _result_list(data)
    first = str(items[0]) if items and not isinstance(items[0], dict) else ""
    msg = str(data.get("msg") or first or "")

    # 未登录时 NGA 也返回 code 1，靠文案区分，别把「必须先登录论坛」当成已签到。
    if any(word in msg for word in ("登录", "登陆")):
        return [{"ok": False, "msg": f"NGA: Cookie 未登录或已失效（{msg[:60]}）"}]
    if any(word in msg for word in ("已经签到", "已签到")):
        return [{"ok": True, "msg": f"NGA: 今日已签到{stats}"}]
    if code == ERRNO_OK:
        return [{"ok": True, "msg": f"NGA: 签到成功{stats}"}]
    detail = msg or json.dumps(data, ensure_ascii=False)[:160]
    return [{"ok": False, "msg": f"NGA: 签到失败 {detail}"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["NGA_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 NGA_COOKIE"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        try:
            results.extend(tag(_run_one(cookie), index, len(cookies)))
        except Exception as exc:  # 单个账号异常不影响其它账号
            results.extend(tag([{"ok": False, "msg": f"NGA: 异常 {exc}"}], index, len(cookies)))
    return results


def _probe() -> int:
    """本地排查：打印 get_stat 的原始响应（只读，不签到）。"""
    from .accounts import credential_values

    cookies = credential_values(["NGA_COOKIE"])
    if not cookies:
        print("未设置 NGA_COOKIE")
        return 2
    os.environ["NGA_DUMP"] = "1"
    _call(cookies[0], "get_stat")
    return 0


if __name__ == "__main__":
    raise SystemExit(_probe())
