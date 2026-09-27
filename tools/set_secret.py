#!/usr/bin/env python3
"""Set a GitHub Actions secret using libsodium sealed box."""
from __future__ import annotations

import base64
import json
import os
import sys
import urllib.request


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
    res = subprocess.run(
        [node, path, public_key_b64, base64.b64encode(message).decode()],
        capture_output=True,
        text=True,
        env=env,
    )
    os.unlink(path)
    if res.returncode != 0:
        raise RuntimeError(f"node seal failed: {res.stderr}")
    return res.stdout.strip()


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: set_secret.py NAME VALUE_FILE", file=sys.stderr)
        return 2
    name, value_file = sys.argv[1], sys.argv[2]
    token = os.environ["GH_PASS"]
    repo = os.environ.get("GH_REPO", "").strip()
    if not repo or "/" not in repo:
        print("请设置 GH_REPO，例如 owner/repo", file=sys.stderr)
        return 2
    raw = open(value_file, "rb").read()

    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/secrets/public-key",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "checkin-setup",
        },
    )
    with urllib.request.urlopen(req) as resp:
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
    with urllib.request.urlopen(req) as resp:
        print(f"secret {name}: HTTP {resp.status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
