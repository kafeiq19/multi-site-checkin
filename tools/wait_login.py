#!/usr/bin/env python3
"""Open a headed browser and save cookies once login keys appear.

Writes auths/<site>_cookie.txt (Cookie header only). Prints names, never values.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from pathlib import Path

SITES = {
    "tieba": {
        "url": "https://tieba.baidu.com/",
        "domain": "baidu.com",
        "need_substrings": ["BDUSS"],
    },
    "pojie52": {
        "url": "https://www.52pojie.cn/home.php?mod=task&do=view&id=2",
        "domain": "52pojie.cn",
        "need_substrings": ["saltkey", "auth"],
    },
    "tsdm": {
        "url": "https://www.tsdm39.com/plugin.php?id=dsu_paulsign:sign",
        "domain": "tsdm39.com",
        "need_substrings": ["saltkey", "auth"],
    },
    "sstm": {
        "url": "https://sstm.moe/",
        "domain": "sstm.moe",
        "need_substrings": ["ips4_login_key", "ips4_member_id"],
    },
    "zaimanhua": {
        "url": "https://www.zaimanhua.com/",
        "domain": "zaimanhua.com",
        "need_substrings": ["token"],
        "verify": "zaimanhua",
    },
    "aisearches": {
        "url": "https://aisearches.xyz/zh/signin?redirect=%2Fzh%2Fcheckin",
        "domain": "aisearches.xyz",
        "domains": ["aisearches.xyz", "aiero.cc"],
        "need_substrings": [],
        "verify": "aisearches",
    },
    "kukuai": {
        "url": "https://kuku.baidu.com/",
        "domain": "baidu.com",
        "need_substrings": ["BDUSS"],
        "verify": "kukuai",
    },
    "nga": {
        "url": "https://bbs.nga.cn/",
        "domain": "nga.cn",
        "domains": ["nga.cn", "ngabbs.com"],
        "need_substrings": ["ngaPassportUid", "ngaPassportCid"],
        "verify": "nga",
    },
    "bilibili": {
        "url": "https://live.bilibili.com/",
        "domain": "bilibili.com",
        "need_substrings": ["SESSDATA", "bili_jct"],
        "verify": "bilibili",
    },
    "heybox": {
        "url": "https://www.xiaoheihe.cn/",
        "domain": "xiaoheihe.cn",
        "need_substrings": ["pkey"],
    },
    "manga": {
        "url": "https://manga.bilibili.com/",
        "domain": "bilibili.com",
        "need_substrings": ["SESSDATA"],
    },
    "smzdm": {
        "url": "https://www.smzdm.com/",
        "domain": "smzdm.com",
        "need_substrings": ["sess"],
    },
    "gmgard": {
        "url": "https://gmgard.us/Account/Login",
        "domain": "gmgard.us",
        "need_substrings": [".AspNetCore.Identity.Application"],
    },
}

PROFILE = Path.home() / ".workbuddy-github-checkin" / "browser-profile"
ROOT = Path(__file__).resolve().parents[1]


def _launch_browser(p, profile: Path, headless: bool = False):
    """按 chrome → msedge → playwright 自带 chromium 的顺序启动，返回 context。

    本机 Chrome 装在非标准路径时 playwright 的 channel="chrome" 找不到它，
    所以这里逐个回退；可用 WAIT_LOGIN_CHANNEL 强制指定（chrome / msedge / chromium）。
    """
    forced = os.environ.get("WAIT_LOGIN_CHANNEL", "").strip()
    channels: list[str | None] = [forced] if forced else ["chrome", "msedge", None]
    problems: list[str] = []
    for channel in channels:
        label = channel or "chromium(playwright 自带)"
        kwargs = {
            "headless": headless,
            "viewport": {"width": 1280, "height": 860},
            "args": ["--disable-blink-features=AutomationControlled"],
        }
        if channel:
            kwargs["channel"] = channel
        try:
            ctx = p.chromium.launch_persistent_context(str(profile), **kwargs)
            print(f"BROWSER {label}", flush=True)
            return ctx
        except Exception as exc:  # noqa: BLE001 - 换下一个浏览器继续试
            first = (str(exc).splitlines() or [""])[0][:140]
            problems.append(f"{label}: {first}")
            print(f"[浏览器] {label} 不可用：{first}", flush=True)
    raise SystemExit(
        "没有可用的浏览器：\n  " + "\n  ".join(problems)
        + "\n可执行 python -m playwright install chromium，或用 WAIT_LOGIN_CHANNEL=msedge 指定浏览器"
    )


def _cookie_header(cookies: list[dict], domains: list[str]) -> str:
    """按域过滤后拼 Cookie 头；同名只留第一个，避免镜像域重复。"""
    seen: dict[str, str] = {}
    for item in cookies:
        domain = item.get("domain") or ""
        if any(d in domain for d in domains):
            seen.setdefault(item["name"], item["value"])
    return "; ".join(f"{name}={value}" for name, value in seen.items())


KUKUAI_CONF = "https://kuku.baidu.com/act/v2/api/conf?conf_key=kukuSignConf"
KUKUAI_HOMEPAGE = "https://kuku.baidu.com/act/v2/kukuai30/homepage"
KUKUAI_REFERER = "https://kuku.baidu.com/operation/activitys/kukuPcSignAct/main"
KUKUAI_FALLBACK_TID = "291651792210"


def _aisearches_profile(header: str) -> dict:
    req = urllib.request.Request(
        "https://aisearches.xyz/go/api/account/profile",
        headers={
            "Cookie": header,
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return {}
    payload = data.get("data") if isinstance(data.get("data"), dict) else data
    return payload if isinstance(payload, dict) else {}


def _aisearches_logged_in(cookies: list[dict], exclude_ids: set[str] | None = None) -> bool:
    header = _cookie_header(cookies, ["aisearches.xyz", "aiero.cc"])
    if not header:
        return False
    payload = _aisearches_profile(header)
    if payload.get("is_trial_account") is True:
        return False
    if str(payload.get("name") or "") in ("", "Guest"):
        return False
    uid = str(payload.get("id") or "")
    if not uid:
        return False
    if exclude_ids and uid in exclude_ids:
        return False
    return True


def _kukuai_get(url: str, header: str) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "Cookie": header,
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json, text/plain, */*",
            "Referer": KUKUAI_REFERER,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


NGA_STAT = "https://bbs.nga.cn/nuke.php?__lib=check_in&__act=get_stat&__output=14"
NGA_UA = "Nga_Official"


BILI_SIGN_INFO = "https://api.live.bilibili.com/xlive/web-ucenter/v1/sign/WebGetSignInfo"


ZAIMANHUA_TASKS = "https://i.zaimanhua.com/lpi/v1/task/list"


def _zaimanhua_logged_in(header: str) -> bool:
    """再漫画过期 token 也返回 HTTP 200（errno 99 请先登录），必须看 errno 才算数。"""
    token = ""
    for item in header.split(";"):
        item = item.strip()
        if item.startswith("token="):
            token = item[6:]
            break
    if not token:
        return False
    req = urllib.request.Request(
        ZAIMANHUA_TASKS,
        headers={
            "Authorization": f"Bearer {token}",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Referer": "https://i.zaimanhua.com/",
            "Accept": "application/json, text/plain, */*",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return False
    return isinstance(data, dict) and data.get("errno") == 0


def _bilibili_logged_in(header: str) -> bool:
    """直播间的签到状态接口返回 code 0 才算登录（-101 表示未登录）。"""
    if "SESSDATA" not in header:
        return False
    req = urllib.request.Request(
        BILI_SIGN_INFO,
        headers={
            "Cookie": header,
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://live.bilibili.com/",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return False
    return isinstance(data, dict) and data.get("code") == 0


def _nga_logged_in(header: str) -> bool:
    """NGA 给游客也发 ngaPassportUid/Cid，光看名字会误判；用 get_stat 真验一次（只读）。"""
    if "ngaPassportCid" not in header or "ngaPassportUid" not in header:
        return False
    req = urllib.request.Request(
        NGA_STAT,
        data=b"",
        headers={
            "Cookie": header,
            "User-Agent": NGA_UA,
            "X-User-Agent": NGA_UA,
            "Referer": "https://bbs.nga.cn/",
            "Origin": "https://bbs.nga.cn",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return False
    return isinstance(data, dict) and data.get("code") == 0


def _kukuai_logged_in(header: str) -> bool:
    """homepage 返回 errno 0 才算真登录。活动换期后 tid 会变，先读 conf。"""
    if "BDUSS" not in header:
        return False
    tid = KUKUAI_FALLBACK_TID
    conf = _kukuai_get(KUKUAI_CONF, header)
    try:
        found = str(conf["data"][0]["conf_value"]["activityTid"]).strip()  # type: ignore[index]
        if found.isdigit():
            tid = found
    except (KeyError, IndexError, TypeError, AttributeError):
        pass
    return _kukuai_get(f"{KUKUAI_HOMEPAGE}?tid={tid}", header).get("errno") == 0


def main() -> int:
    site = sys.argv[1] if len(sys.argv) > 1 else "pojie52"
    if site not in SITES:
        print(f"未知站点 {site!r}。可用: {' '.join(sorted(SITES))}", file=sys.stderr)
        return 2
    cfg = SITES[site]
    timeout_s = int(sys.argv[2]) if len(sys.argv) > 2 else 600
    account = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    profile = PROFILE if account <= 1 else PROFILE.parent / f"browser-profile-{site}-{account}"
    profile.mkdir(parents=True, exist_ok=True)
    out = ROOT / "auths" / (f"{site}_cookie.txt" if account <= 1 else f"{site}_cookie_{account}.txt")
    out.parent.mkdir(exist_ok=True)
    exclude_ids: set[str] = set()
    if site == "aisearches" and account > 1:
        first = ROOT / "auths" / "aisearches_cookie.txt"
        if first.is_file():
            payload = _aisearches_profile(first.read_text(encoding="utf-8").strip())
            uid = str(payload.get("id") or "")
            if uid:
                exclude_ids.add(uid)
                print(f"请登录另一个账号（不要再用 {payload.get('name') or uid}）", flush=True)

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("缺少 playwright 依赖，先执行：")
        print("  python -m pip install playwright")
        print("本机没有 Chrome/Edge 时再执行：python -m playwright install chromium")
        return 2

    with sync_playwright() as p:
        ctx = _launch_browser(p, profile)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(cfg["url"], wait_until="domcontentloaded", timeout=60000)
        print(f"OPENED {cfg['url']}", flush=True)
        print("请在弹出的浏览器里登录。检测到登录 Cookie 后会自动保存并关闭。", flush=True)
        deadline = time.time() + timeout_s
        saved = False
        while time.time() < deadline:
            try:
                cookies = ctx.cookies()
            except Exception as exc:  # 窗口被手动关掉时别抛栈
                print(f"BROWSER_CLOSED {type(exc).__name__}", flush=True)
                break
            domains = list(cfg.get("domains") or [cfg["domain"]])
            host_cookies = [
                c for c in cookies if any(d in (c.get("domain") or "") for d in domains)
            ]
            if cfg.get("verify") == "aisearches":
                ready = _aisearches_logged_in(cookies, exclude_ids)
            elif cfg.get("verify") == "kukuai":
                ready = _kukuai_logged_in(_cookie_header(cookies, domains))
            elif cfg.get("verify") == "nga":
                ready = _nga_logged_in(_cookie_header(cookies, domains))
            elif cfg.get("verify") == "bilibili":
                ready = _bilibili_logged_in(_cookie_header(cookies, domains))
            elif cfg.get("verify") == "zaimanhua":
                ready = _zaimanhua_logged_in(_cookie_header(cookies, domains))
            else:
                names = [c["name"] for c in host_cookies]
                ready = all(
                    any(sub.lower() in n.lower() for n in names)
                    for sub in cfg["need_substrings"]
                )
            if ready:
                header = _cookie_header(cookies, domains)
                out.write_text(header, encoding="utf-8")
                print(f"SAVED fields={len(host_cookies)}", flush=True)
                saved = True
                break
            time.sleep(2)
        ctx.close()
    if not saved:
        print("TIMEOUT 未检测到登录 Cookie", flush=True)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
