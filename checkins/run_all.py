#!/usr/bin/env python3
"""多渠道每日签到的统一入口。WorkBuddy 只是其中一个渠道。

用法:
  python -m checkins.run_all
  python -m checkins.run_all skland pojie52
  python -m checkins.run_all --list
"""
from __future__ import annotations

import argparse
import importlib
import os
import sys
import time

from .accounts import has_any

# site_key -> module name
SITES = {
    "workbuddy": "workbuddy_checkin",  # special-cased below
    "skland": "checkins.skland",
    "tieba": "checkins.tieba",
    "pojie52": "checkins.pojie52",
    "tsdm": "checkins.tsdm",
    "zaimanhua": "checkins.zaimanhua",
    "douyu": "checkins.douyu",
    "vqq": "checkins.vqq",
}

# 配了其中任一 Secret（含 NAME_2 / 多行）才跑。第一个名字是文档里的主 Secret。
SITE_ENVS = {
    "workbuddy": ["WORKBUDDY_AUTH"],
    "skland": ["SKLAND_TOKEN"],
    "tieba": ["TIEBA_BDUSS", "TIEBA_COOKIES"],
    "pojie52": ["POJIE_COOKIE", "POJIE"],
    "tsdm": ["TSDM_COOKIE"],
    "zaimanhua": ["ZAIMANHUA_COOKIE"],
    "douyu": ["DOUYU_COOKIE"],
    "vqq": ["VQQ_COOKIE"],
}


def run_workbuddy() -> list[dict]:
    import subprocess

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    auth_dir = os.environ.get("WORKBUDDY_AUTH_DIR", os.path.join(root, "auths"))
    script = os.path.join(root, "checkins", "workbuddy_checkin.py")
    env = os.environ.copy()
    p = subprocess.run(
        [sys.executable, script, "signin", auth_dir],
        capture_output=True,
        text=True,
        env=env,
        cwd=root,
    )
    out = (p.stdout or "") + (p.stderr or "")
    print(out)
    ok = p.returncode == 0
    return [{"ok": ok, "msg": "workbuddy: " + ("完成" if ok else "失败")}]


def site_ready(key: str) -> bool:
    if has_any(SITE_ENVS[key]):
        return True
    if key != "workbuddy":
        return False
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    auth_dir = os.environ.get("WORKBUDDY_AUTH_DIR", os.path.join(root, "auths"))
    from .workbuddy_checkin import list_auth_files

    return bool(list_auth_files(auth_dir))


def run_site(key: str) -> list[dict]:
    if key == "workbuddy":
        return run_workbuddy()
    mod = importlib.import_module(SITES[key])
    return mod.run()


def main() -> int:
    ap = argparse.ArgumentParser(description="多站点每日签到")
    ap.add_argument("sites", nargs="*", help="站点 key；默认全部已配置的")
    ap.add_argument("--list", action="store_true", help="列出站点与配置状态")
    ap.add_argument("--force", action="store_true", help="忽略 Secret 缺失也执行")
    args = ap.parse_args()

    configured = {k: site_ready(k) for k in SITES}

    if args.list:
        for k in SITES:
            mark = "OK" if configured[k] else "missing " + SITE_ENVS[k][0]
            print(f"  {k:12} {mark}")
        return 0

    targets = args.sites or [k for k in SITES if configured[k] or args.force]
    if not targets:
        print("没有已配置的站点。请设置相关 Secret，或用 --force。")
        print("站点与 Secret 对照:")
        for k, envs in SITE_ENVS.items():
            print(f"  {k:12} {envs[0]}")
        return 1

    total_fail = 0
    for key in targets:
        if key not in SITES:
            print(f"[skip] 未知站点 {key}")
            continue
        if not args.force and not configured.get(key, False):
            print(f"[skip] {key} 未配置 {SITE_ENVS[key][0]}")
            continue
        print(f"\n======== {key} ========")
        try:
            results = run_site(key)
        except Exception as e:
            results = [{"ok": False, "msg": f"{key} 异常: {e}"}]
        for r in results:
            mark = "OK  " if r.get("ok") else "FAIL"
            print(f"  [{mark}] {r.get('msg')}")
            if not r.get("ok"):
                total_fail += 1
        time.sleep(1)

    print(f"\n======== 汇总 ========\n  失败条目: {total_fail}")
    return 0 if total_fail == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
