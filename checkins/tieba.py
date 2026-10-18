"""百度贴吧签到 — 仅标准库。

需要 Secret:
  TIEBA_BDUSS     浏览器 Cookie 里的 BDUSS 值。多账号一行一个，或 TIEBA_BDUSS_2…
  TIEBA_COOKIES   完整 Cookie，同样一行一个。和 BDUSS 重复的账号只签一次。

自动对关注吧签到，最多 200 个。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse

from .http_util import get_text, post_raw

SIGN_KEY = "tiebaclient!!!"
UA_PC = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
UA_APP = "bdtb for Android 12.2.0.0"


def _bduss_from_cookie(cookie: str) -> str:
    for part in cookie.split(";"):
        part = part.strip()
        if part.upper().startswith("BDUSS="):
            return part.split("=", 1)[1].strip()
    return ""


def _accounts() -> list[tuple[str, str]]:
    """返回 (bduss, cookie)。完整 Cookie 优先，纯 BDUSS 补上没出现过的号。"""
    from .accounts import credential_values

    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for cookie in credential_values(["TIEBA_COOKIES"]):
        bduss = _bduss_from_cookie(cookie)
        if not bduss or bduss in seen:
            continue
        seen.add(bduss)
        header = cookie if "BDUSS=" in cookie.upper() else f"{cookie}; BDUSS={bduss}"
        found.append((bduss, header))
    for raw in credential_values(["TIEBA_BDUSS"]):
        bduss = _bduss_from_cookie(raw) or raw.split(";", 1)[0].strip()
        if not bduss or bduss in seen:
            continue
        seen.add(bduss)
        found.append((bduss, f"BDUSS={bduss}"))
    return found


def _sign_params(params: dict[str, str]) -> dict[str, str]:
    s = "".join(f"{k}={params[k]}" for k in sorted(params))
    params = dict(params)
    params["sign"] = hashlib.md5((s + SIGN_KEY).encode()).hexdigest().upper()
    return params


def _get_tbs(cookie: str) -> str:
    for url in (
        "http://tieba.baidu.com/dc/common/tbs",
        "https://tieba.baidu.com/dc/common/tbs",
    ):
        status, html = get_text(
            url,
            headers={"Cookie": cookie, "User-Agent": UA_PC, "Referer": "https://tieba.baidu.com/"},
        )
        try:
            data = json.loads(html)
            if data.get("tbs"):
                return data["tbs"]
        except json.JSONDecodeError:
            continue
    return ""


def _limit() -> int:
    raw = os.environ.get("TIEBA_LIMIT", "200").strip()
    try:
        return max(1, min(int(raw), 200))
    except ValueError:
        return 200


def _client_post(url: str, params: dict[str, str], cookie: str) -> dict:
    params = _sign_params(params)
    body = urllib.parse.urlencode(params).encode()
    _status, data = post_raw(
        url,
        body,
        {
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": UA_APP,
            "Cookie": cookie,
        },
        timeout=10,
    )
    return data if isinstance(data, dict) else {}


def _liked_forums(bduss: str, cookie: str) -> tuple[list[dict], str]:
    """客户端关注列表，一次带回 fid，避免逐个打开贴吧页面。"""
    forums: list[dict] = []
    seen: set[str] = set()
    tbs = ""
    limit = _limit()
    page_size = 50
    for page in range(1, 17):
        if len(forums) >= limit:
            break
        try:
            data = _client_post(
                "http://c.tieba.baidu.com/c/f/forum/like",
                {
                    "BDUSS": bduss,
                    "_client_type": "2",
                    "_client_version": "12.2.0.0",
                    "page_no": str(page),
                    "page_size": str(page_size),
                },
                cookie,
            )
        except (urllib.error.URLError, TimeoutError, OSError):
            break
        anti = data.get("anti") or {}
        if isinstance(anti, dict) and anti.get("tbs"):
            tbs = str(anti["tbs"])
        forum_list = data.get("forum_list") or {}
        batch: list = []
        if isinstance(forum_list, dict):
            for key in ("non-gconforum", "gconforum"):
                items = forum_list.get(key) or []
                if isinstance(items, list):
                    batch.extend(items)
        elif isinstance(forum_list, list):
            batch = forum_list
        if not batch:
            break
        for item in batch:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or item.get("forum_name") or "")
            fid = str(item.get("id") or item.get("forum_id") or "")
            if not name or not fid or name in seen:
                continue
            seen.add(name)
            forums.append({"kw": name, "fid": fid})
            if len(forums) >= limit:
                break
        if len(batch) < page_size:
            break
        time.sleep(0.2)
    return forums, tbs


def _sign_one(kw: str, fid: str, tbs: str, bduss: str, cookie: str) -> dict:
    params = {
        "BDUSS": bduss,
        "_client_id": "03-00-DA-59-05-00-72-96-06-00-01-00-04-00-4C-43-01-00-34-F4-02-00-BC-25-09-00-4E-36",
        "_client_type": "4",
        "_client_version": "12.2.0.0",
        "_phone_imei": "540b43b59d21b7a4824e1fd31b08e9a6",
        "fid": fid,
        "kw": kw,
        "net_type": "3",
        "tbs": tbs,
    }
    params = _sign_params(params)
    body = urllib.parse.urlencode(params).encode()
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": UA_APP,
        "Cookie": cookie,
    }
    # 单吧签到幂等（重复签会返回 160002/已签到），所以超时和「签得太快」都值得再试一次。
    for attempt in (1, 2):
        try:
            _status, data = post_raw(
                "http://c.tieba.baidu.com/c/c/forum/sign", body, headers, timeout=10
            )
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt == 1:
                time.sleep(2)
                continue
            return {"ok": False, "msg": f"{kw}: 请求超时"}
        if not isinstance(data, dict):
            if attempt == 1:
                time.sleep(2)
                continue
            return {"ok": False, "msg": f"{kw}: bad response"}
        code = str(data.get("error_code", ""))
        err = data.get("error_msg") or data.get("error") or ""
        if code in ("0", "160002") or "已经签过" in str(err) or "已签到" in str(err):
            return {"ok": True, "msg": f"{kw}: 已签/成功"}
        if code == "340006":
            return {"ok": True, "msg": f"{kw}: 吧已失效，跳过"}
        # 340011「你签得太快了」是频控，歇几秒再来一次通常就过了
        if code == "340011" and attempt == 1:
            time.sleep(3)
            continue
        return {"ok": False, "msg": f"{kw}: {code} {err}"}
    return {"ok": False, "msg": f"{kw}: 未拿到结果"}


def _run_account(bduss: str, cookie: str) -> list[dict]:
    if "STOKEN=" not in cookie.upper() and "BAIDUID=" not in cookie.upper():
        return [{"ok": False, "msg": "贴吧需要完整 Cookie（含 BDUSS 和 STOKEN），只有 BDUSS 会被拒绝"}]
    forums, tbs = _liked_forums(bduss, cookie)
    if not tbs:
        try:
            tbs = _get_tbs(cookie)
        except (urllib.error.URLError, TimeoutError, OSError):
            tbs = ""
    if not tbs:
        return [{"ok": False, "msg": "获取 tbs 失败，Cookie 可能已失效"}]
    if not forums:
        return [{"ok": False, "msg": "未拉到关注吧，Cookie 可能已失效"}]
    results = []
    ok = fail = 0
    for forum in forums:
        kw = forum["kw"]
        try:
            result = _sign_one(kw, forum["fid"], tbs, bduss, cookie)
        except (urllib.error.URLError, TimeoutError, OSError):
            result = {"ok": False, "msg": f"{kw}: 请求超时"}
        results.append(result)
        ok += 1 if result["ok"] else 0
        fail += 0 if result["ok"] else 1
        if (ok + fail) % 5 == 0:
            print(f"  …进度 {ok + fail}/{len(forums)}", flush=True)
        time.sleep(0.3)
    summary_ok = fail == 0 or ok > 0
    results.append({
        "ok": summary_ok,
        "msg": f"贴吧汇总: 成功/已签 {ok}，失败 {fail}，本次 {len(forums)} 个（上限 {_limit()}）",
    })
    return results


def run() -> list[dict]:
    from .accounts import tag

    accounts = _accounts()
    if not accounts:
        return [{"ok": False, "msg": "未设置 TIEBA_BDUSS（或 TIEBA_COOKIES 中的 BDUSS）"}]
    results: list[dict] = []
    for index, (bduss, cookie) in enumerate(accounts, 1):
        results.extend(tag(_run_account(bduss, cookie), index, len(accounts)))
    return results
