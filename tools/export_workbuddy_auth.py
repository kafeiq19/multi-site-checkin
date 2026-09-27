#!/usr/bin/env python3
"""从本机 WorkBuddy / CodeBuddy 登录态导出 GitHub Actions 用的 auth JSON。

用法:
  python tools/export_workbuddy_auth.py
  python tools/export_workbuddy_auth.py --uid 05d2188e-...
  python tools/export_workbuddy_auth.py --list

输出: auths/workbuddy-auth.json  (已 gitignore，请勿提交)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

# 常见登录态位置（Windows / 跨平台）
CANDIDATES = [
    # CodeBuddy 扩展 / WorkBuddy 桌面
    Path(os.environ.get("LOCALAPPDATA", "")) / "CodeBuddyExtension/Data/Public/auth/workbuddy-desktop.info",
    Path(os.environ.get("LOCALAPPDATA", "")) / "CodeBuddyExtension/Data/Public/auth/workbuddy-desktop.info",
    Path(os.environ.get("APPDATA", "")) / "@genie/workbuddy-desktop/workbuddy-desktop.info",
    Path(os.environ.get("USERPROFILE", "")) / ".workbuddy/auth/workbuddy-desktop.info",
    Path(os.environ.get("USERPROFILE", "")) / ".codebuddy/auth/workbuddy-desktop.info",
    # macOS
    Path.home() / "Library/Application Support/CodeBuddyExtension/Data/Public/auth/workbuddy-desktop.info",
    Path.home() / ".workbuddy/auth/workbuddy-desktop.info",
]


def _norm_ms(value) -> float:
    """兼容毫秒 / 秒时间戳，统一成秒。"""
    try:
        v = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    if v <= 0:
        return 0.0
    # 约 2001-09 之后的毫秒时间戳一定大于 1e12
    return v / 1000.0 if v > 1e12 else v


def find_info_file(explicit: str | None = None) -> Path | None:
    if explicit:
        p = Path(explicit)
        return p if p.is_file() else None
    for p in CANDIDATES:
        try:
            if p.is_file() and p.stat().st_size > 100:
                return p
        except OSError:
            continue
    # 最后兜底：在 LOCALAPPDATA 下浅搜
    root = Path(os.environ.get("LOCALAPPDATA", "")) / "CodeBuddyExtension"
    if root.is_dir():
        for p in root.rglob("workbuddy-desktop.info"):
            if p.is_file() and p.stat().st_size > 100:
                return p
    return None


def extract_accounts(raw: dict) -> list[dict]:
    """从登录态文件抽出账号列表（兼容多种形状）。"""
    out: list[dict] = []

    def pack(auth: dict, account: dict) -> dict | None:
        if not auth or not auth.get("accessToken"):
            return None
        return {
            "auth": {
                "accessToken": auth.get("accessToken", ""),
                "refreshToken": auth.get("refreshToken", ""),
                "expiresAt": int(_norm_ms(auth.get("expiresAt"))),
                "refreshExpiresAt": int(_norm_ms(auth.get("refreshExpiresAt"))),
                "domain": auth.get("domain") or "www.codebuddy.cn",
                "expiresIn": auth.get("expiresIn"),
                "tokenType": auth.get("tokenType", "Bearer"),
            },
            "account": {
                "uid": account.get("uid", ""),
                "nickname": account.get("nickname", ""),
                "enterpriseId": account.get("enterpriseId") or account.get("enterprise_id") or "",
            },
            "disabled": bool(raw.get("disabled", False)),
        }

    # 形状 1: {auth, account, accounts?, allAccounts?}
    if isinstance(raw.get("auth"), dict) and raw["auth"].get("accessToken"):
        top = pack(raw.get("auth") or {}, raw.get("account") or {})
        if top:
            out.append(top)

    # 形状 2: accounts 列表
    for key in ("accounts", "allAccounts"):
        items = raw.get(key)
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                auth = item.get("auth") if isinstance(item.get("auth"), dict) else item
                account = item.get("account") if isinstance(item.get("account"), dict) else item
                got = pack(auth or {}, account or {})
                if got:
                    out.append(got)

    # 形状 3: 扁平 {accessToken, ...}
    if not out and raw.get("accessToken"):
        got = pack(raw, raw)
        if got:
            out.append(got)

    # 去重（按 uid + accessToken 前缀）
    seen = set()
    uniq = []
    for item in out:
        uid = item["account"].get("uid") or ""
        tok = (item["auth"].get("accessToken") or "")[:16]
        k = (uid, tok)
        if k in seen:
            continue
        seen.add(k)
        uniq.append(item)
    return uniq


def main() -> int:
    ap = argparse.ArgumentParser(description="导出 WorkBuddy 登录态为 auth JSON")
    ap.add_argument("--file", help="指定 workbuddy-desktop.info 路径")
    ap.add_argument("--uid", help="只导出指定 uid")
    ap.add_argument("--list", action="store_true", help="只列出可用账号，不写文件")
    ap.add_argument("--out", default="auths/workbuddy-auth.json", help="输出路径")
    ap.add_argument("--all", action="store_true", help="导出全部账号到 auths/ 目录")
    args = ap.parse_args()

    info = find_info_file(args.file)
    if not info:
        print("未找到本机登录态文件 workbuddy-desktop.info", file=sys.stderr)
        print("请先登录 WorkBuddy/CodeBuddy 客户端，或用 --file 指定路径。", file=sys.stderr)
        return 2

    raw = json.loads(info.read_text(encoding="utf-8"))
    accounts = extract_accounts(raw)
    if not accounts:
        print(f"登录态文件里没有可用 accessToken: {info}", file=sys.stderr)
        return 3

    print(f"来源: {info}")
    now = time.time()
    for i, a in enumerate(accounts):
        exp = a["auth"]["expiresAt"]
        left = int(exp - now) if exp else -1
        mark = "OK" if left <= 0 or left > 3600 else "SOON"
        if left > 0:
            left_h = left / 3600
            exp_s = f"{left_h:.1f}h"
        else:
            exp_s = "unknown/already"
        print(f"  [{i}] uid={a['account'].get('uid')} nick={a['account'].get('nickname')} "
              f"domain={a['auth'].get('domain')} expires_in={exp_s} [{mark}]")

    if args.list:
        return 0

    if args.uid:
        picked = [a for a in accounts if a["account"].get("uid") == args.uid]
        if not picked:
            print(f"未找到 uid={args.uid}", file=sys.stderr)
            return 4
    else:
        picked = [a for a in accounts if "workbuddy.ai" not in (a["auth"].get("domain") or "")]
        if not picked:
            picked = accounts
        picked = picked[:1] if not args.all else picked

    out_dir = Path(args.out).parent
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.all:
        for a in picked:
            uid = a["account"].get("uid") or "unknown"
            path = out_dir / f"workbuddy-{uid}.json"
            path.write_text(json.dumps(a, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"已写出 {path}")
    else:
        path = Path(args.out)
        path.write_text(json.dumps(picked[0], indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"已写出 {path}")
        print("下一步: 把该文件内容粘贴为 GitHub Secret WORKBUDDY_AUTH（私有仓库）")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
