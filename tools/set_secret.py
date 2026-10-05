#!/usr/bin/env python3
"""Set a GitHub Actions secret using libsodium sealed box."""
from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.request


SEAL_HELP = """\
加密依赖缺失，装一个即可（推荐第一个）：
  python -m pip install pynacl
  npm install tweetnacl          # 走 Node 兜底时才需要，可配 MIMO_NODE_MODULES 指定路径
"""


def seal(message: bytes, public_key_b64: str) -> str:
    pk = base64.b64decode(public_key_b64)
    try:
        import nacl.public
        sealed = nacl.public.SealedBox(nacl.public.PublicKey(pk)).encrypt(message)
        return base64.b64encode(sealed).decode()
    except ImportError:
        pass
    # Node + tweetnacl fallback
    import subprocess
    import tempfile
    script = r"""
const crypto = require('crypto');
const nacl = require('tweetnacl');
const pk = Buffer.from(process.argv[2], 'base64');
const msg = Buffer.from(process.argv[3], 'base64');
const ephemeral = nacl.box.keyPair();
const nonce = nacl.randomBytes(nacl.box.nonceLength);
const boxed = nacl.box(msg, nonce, pk, ephemeral.secretKey);
const out = Buffer.concat([ephemeral.publicKey, nonce, boxed]);
process.stdout.write(out.toString('base64'));
"""
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(script)
        path = f.name
    env = os.environ.copy()
    node_path = env.get("MIMO_NODE_MODULES", "")
    if node_path:
        env["NODE_PATH"] = node_path
    node = env.get("MIMO_NODE") or "node"
    try:
        res = subprocess.run(
            [node, path, public_key_b64, base64.b64encode(message).decode()],
            capture_output=True,
            text=True,
            env=env,
        )
    except FileNotFoundError:
        os.unlink(path)
        raise SystemExit(SEAL_HELP)
    os.unlink(path)
    if res.returncode != 0:
        detail = res.stderr or ""
        if "tweetnacl" in detail or "Cannot find module" in detail:
            raise SystemExit(SEAL_HELP)
        raise RuntimeError(f"node seal failed: {detail}")
    return res.stdout.strip()


MISSING_ENV_HINT = """\
缺少环境变量。需要两项：GH_PASS（GitHub 令牌，要有仓库 Secrets 的写权限）和 GH_REPO。

  cmd.exe     set GH_PASS=你的令牌
              set GH_REPO=owner/repo

  PowerShell  $env:GH_PASS="你的令牌"
              $env:GH_REPO="owner/repo"

  bash        export GH_PASS=你的令牌
              export GH_REPO=owner/repo

然后重跑：python tools/set_secret.py <Secret 名> <凭证文件>

不想弄令牌的话可以直接走网页，不需要这个脚本：
仓库 → Settings → Secrets and variables → Actions → New repository secret，
Name 填 Secret 名，Secret 把凭证文件内容整个粘进去。
"""


def _http_hint(code: int, repo: str) -> str:
    if code == 401:
        return "GH_PASS 无效或已过期，请换一个令牌（或走网页 UI 建 Secret）"
    if code == 403:
        return f"令牌没有 {repo} 的 Secrets 写权限；细粒度令牌要勾 Secrets: Read and write"
    if code == 404:
        return f"访问不到 {repo}：GH_REPO 写错了，或令牌看不到这个仓库"
    return f"HTTP {code}"


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: set_secret.py NAME VALUE_FILE", file=sys.stderr)
        return 2
    name, value_file = sys.argv[1], sys.argv[2]

    token = (os.environ.get("GH_PASS") or os.environ.get("GITHUB_TOKEN") or "").strip()
    repo = os.environ.get("GH_REPO", "").strip()
    if not token or not repo or "/" not in repo:
        print(MISSING_ENV_HINT, file=sys.stderr)
        return 2

    try:
        with open(value_file, "rb") as handle:
            raw = handle.read()
    except OSError as exc:
        print(f"读不到凭证文件 {value_file}：{exc}", file=sys.stderr)
        return 2
    if not raw.strip():
        print(f"凭证文件 {value_file} 是空的", file=sys.stderr)
        return 2

    def call(req: urllib.request.Request):
        try:
            return urllib.request.urlopen(req)
        except urllib.error.HTTPError as exc:
            print(f"设置 Secret 失败：{_http_hint(exc.code, repo)}", file=sys.stderr)
            raise SystemExit(1)

    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/secrets/public-key",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "checkin-setup",
        },
    )
    with call(req) as resp:
        key = json.loads(resp.read().decode())

    enc = seal(raw, key["key"])
    body = json.dumps({"encrypted_value": enc, "key_id": key["key_id"]}).encode()
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/secrets/{name}",
        data=body,
        method="PUT",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "checkin-setup",
            "Content-Type": "application/json",
        },
    )
    with call(req) as resp:
        print(f"secret {name}: HTTP {resp.status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
