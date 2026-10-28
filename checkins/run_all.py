#!/usr/bin/env python3
"""多渠道每日签到的统一入口。WorkBuddy 只是其中一个渠道。

不传站点名时跑全部已配置渠道（腾讯视频、斗鱼已下线），贴吧排在最后。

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
    "sstm": "checkins.sstm",
    "zaimanhua": "checkins.zaimanhua",
    "aisearches": "checkins.aisearches",
    "kukuai": "checkins.kukuai",
    "nga": "checkins.nga",
    "bilibili_task": "checkins.bilibili_task",
    "heybox": "checkins.heybox",
    "manga": "checkins.manga",
    "smzdm": "checkins.smzdm",
    "pica": "checkins.pica",
    "gmgard": "checkins.gmgard",
}

# 配了其中任一 Secret（含 NAME_2 / 多行）才跑。第一个名字是文档里的主 Secret。
SITE_ENVS = {
    "workbuddy": ["WORKBUDDY_AUTH"],
    "skland": ["SKLAND_TOKEN"],
    "tieba": ["TIEBA_BDUSS", "TIEBA_COOKIES"],
    "pojie52": ["POJIE_COOKIE", "POJIE"],
    "tsdm": ["TSDM_COOKIE"],
    "sstm": ["SSTM_COOKIE"],
    "zaimanhua": ["ZAIMANHUA_COOKIE"],
    "aisearches": ["AISEARCHES_COOKIE"],
    "kukuai": ["KUKUAI_COOKIE"],
    "nga": ["NGA_COOKIE"],
    "bilibili_task": ["BILI_COOKIE", "MANGA_COOKIE"],
    "heybox": ["HEYBOX_COOKIE"],
    "manga": ["MANGA_COOKIE"],
    "smzdm": ["SMZDM_COOKIE"],
    "pica": ["PICA_AUTH"],
    "gmgard": ["GMGARD_COOKIE"],
}


# sstm 会以你的账号在论坛公开发帖，所以定时任务才默认跑；手动触发且没填 sites 时不跑。
DEFAULT_SKIP_ENV = "SSTM_SKIP_DEFAULT"
FALSEY = ("", "0", "false", "False", "no", "off")


def default_targets(configured: dict[str, bool], force: bool) -> tuple[list[str], list[str]]:
    """返回 (默认要跑的站点, 因默认规则被排除的站点)。"""
    keys = [k for k in SITES if configured.get(k) or force]
    if os.environ.get(DEFAULT_SKIP_ENV, "").strip() in FALSEY:
        return keys, []
    skipped = [k for k in keys if k == "sstm"]
    return [k for k in keys if k != "sstm"], skipped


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


def _log(lines: list[str], text: str) -> None:
    print(text)
    lines.append(text)


def _order_tieba_last(targets: list[str]) -> list[str]:
    """贴吧要签几百个吧、耗时最长，统一放到最后跑。"""
    ordered = list(dict.fromkeys(targets))
    if "tieba" in ordered:
        ordered.remove("tieba")
        ordered.append("tieba")
    return ordered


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

    from .notify import notify_checkin

    lines: list[str] = []
    total_fail = 0
    skipped_missing: list[str] = []
    code = 0
    try:
        default_keys, skipped_keys = default_targets(configured, args.force)
        targets = _order_tieba_last(args.sites or default_keys)
        for key in skipped_keys:
            _log(lines, f"[skip] {key} 未在 sites 里点名，本次不跑（它会以你的账号公开发帖）")
        if not targets:
            _log(lines, "没有已配置的站点。请设置相关 Secret，或用 --force。")
            _log(lines, "站点与 Secret 对照:")
            for k, envs in SITE_ENVS.items():
                _log(lines, f"  {k:12} {envs[0]}")
            code = 1
        else:
            for key in targets:
                if key not in SITES:
                    _log(lines, f"[skip] 未知站点 {key}")
                    continue
                if not args.force and not configured.get(key, False):
                    _log(lines, f"[skip] {key} 未配置 {SITE_ENVS[key][0]}")
                    skipped_missing.append(key)
                    continue
                _log(lines, f"======== {key} ========")
                try:
                    results = run_site(key)
                except Exception as e:
                    results = [{"ok": False, "msg": f"{key} 异常: {e}"}]
                for r in results:
                    mark = "OK  " if r.get("ok") else "FAIL"
                    _log(lines, f"  [{mark}] {r.get('msg')}")
                    if not r.get("ok"):
                        total_fail += 1
                time.sleep(1)
            _log(lines, "======== 汇总 ========")
            if skipped_missing:
                # 没配 Secret 的渠道容易被当成"跑了但没输出"，单独列出来
                _log(lines, f"未配置跳过 {len(skipped_missing)} 个渠道: {'、'.join(skipped_missing)}")
            if total_fail:
                _log(lines, f"整次已跑完。部分失败条目: {total_fail}")
            else:
                _log(lines, "整次已跑完。失败条目: 0")
            code = 0
    except Exception as e:
        _log(lines, f"签到过程异常: {e}")
        code = 1
        raise
    finally:
        notify_checkin(ok=(code == 0), lines=lines, fail_count=total_fail)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
