#!/usr/bin/env python3
"""Open a headed browser and save cookies once login keys appear.

Writes auths/<site>_cookie.txt (Cookie header only). Prints names, never values.
"""
from __future__ import annotations

import sys
import time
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
    "zaimanhua": {
        "url": "https://www.zaimanhua.com/",
        "domain": "zaimanhua.com",
        "need_substrings": ["token"],
    },
    "douyu": {
        "url": "https://www.douyu.com/",
        "domain": "douyu.com",
        "need_substrings": ["acf_uid", "acf_auth"],
    },
    "vqq": {
        "url": "https://v.qq.com/",
        "domain": "qq.com",
        "need_substrings": ["v_vuserid"],
    },
}

PROFILE = Path.home() / ".workbuddy-github-checkin" / "browser-profile"
ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    site = sys.argv[1] if len(sys.argv) > 1 else "pojie52"
    cfg = SITES[site]
    timeout_s = int(sys.argv[2]) if len(sys.argv) > 2 else 600
    PROFILE.mkdir(parents=True, exist_ok=True)
    out = ROOT / "auths" / f"{site}_cookie.txt"
    out.parent.mkdir(exist_ok=True)

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(PROFILE),
            channel="chrome",
            headless=False,
            viewport={"width": 1280, "height": 860},
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(cfg["url"], wait_until="domcontentloaded", timeout=60000)
        print(f"OPENED {cfg['url']}", flush=True)
        print("请在弹出的浏览器里登录。检测到登录 Cookie 后会自动保存并关闭。", flush=True)
        deadline = time.time() + timeout_s
        saved = False
        while time.time() < deadline:
            cookies = ctx.cookies()
            host_cookies = [
                c for c in cookies if cfg["domain"] in (c.get("domain") or "")
            ]
            names = [c["name"] for c in host_cookies]
            if all(any(sub.lower() in n.lower() for n in names) for sub in cfg["need_substrings"]):
                header = "; ".join(f"{c['name']}={c['value']}" for c in host_cookies)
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
