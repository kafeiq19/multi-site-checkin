"""从环境变量收集同一渠道的多个账号。仅标准库。

一个 Secret 里一行一个账号（空行和 # 开头的说明行忽略）。
也可以另设 NAME_2、NAME_3……（NAME_1 同样认）。
整段以 { 或 [ 开头时视为一份 JSON，不按行拆开。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys


def _parts(text: str) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if text[0] in "{[":
        return [text]
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        out.append(line)
    return out


def _entries(names: list[str]) -> list[str]:
    """按变量名顺序收集账号文本。同文去重。"""
    order = {name: i for i, name in enumerate(names)}
    found: list[tuple[int, int, str]] = []
    for key, raw in os.environ.items():
        if not raw or not str(raw).strip():
            continue
        name = None
        index = 0
        if key in order:
            name = key
        else:
            for candidate in names:
                matched = re.fullmatch(rf"{re.escape(candidate)}_(\d+)", key)
                if matched:
                    name = candidate
                    index = int(matched.group(1))
                    break
        if name is None:
            continue
        found.append((order[name], index, str(raw).strip()))
    found.sort(key=lambda item: (item[0], item[1]))
    values: list[str] = []
    seen: set[str] = set()
    for _, _, text in found:
        for part in _parts(text):
            if part in seen:
                continue
            seen.add(part)
            values.append(part)
    return values


def credential_values(names: list[str]) -> list[str]:
    return _entries(names)


def has_any(names: list[str]) -> bool:
    return bool(_entries(names))


def tag(results: list[dict], index: int, total: int) -> list[dict]:
    if total <= 1:
        return results
    tagged = []
    for item in results:
        msg = item.get("msg", "")
        tagged.append({**item, "msg": f"#{index} {msg}"})
    return tagged


def _identity(data: dict) -> dict[str, str]:
    auth = data["auth"] if isinstance(data.get("auth"), dict) else data
    account = data["account"] if isinstance(data.get("account"), dict) else {}
    return {
        "uid": str(account.get("uid") or data.get("uid") or ""),
        "access": str(auth.get("accessToken") or ""),
        "refresh": str(auth.get("refreshToken") or ""),
    }


def _same_account(left: dict[str, str], right: dict[str, str]) -> bool:
    if left["uid"] and left["uid"] == right["uid"]:
        return True
    if left["access"] and left["access"] == right["access"]:
        return True
    if left["refresh"] and left["refresh"] == right["refresh"]:
        return True
    return False


def _json_accounts(text: str) -> list[dict]:
    chunks = re.split(r"(?m)^---[ \t]*$", text)
    accounts: list[dict] = []
    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            data = json.loads(chunk)
        except json.JSONDecodeError:
            raise SystemExit("WORKBUDDY_AUTH 不是合法 JSON")
        if isinstance(data, list):
            for item in data:
                if not isinstance(item, dict):
                    raise SystemExit("WORKBUDDY_AUTH 数组里必须都是对象")
                accounts.append(item)
        elif isinstance(data, dict):
            accounts.append(data)
        else:
            raise SystemExit("WORKBUDDY_AUTH 必须是 JSON 对象或数组")
    return accounts


def materialize_workbuddy(auth_dir: str) -> tuple[int, int]:
    """把 WORKBUDDY_AUTH / WORKBUDDY_AUTH_N 写成 auths/workbuddy-<uid>.json。

    已有文件不覆盖，这样 Actions 缓存里刷新过的 token 会留下来。
    用 uid、accessToken 或 refreshToken 判断是不是同一个账号。
    返回 (目录里的凭证文件数, 本次新写的文件数)。
    """
    os.makedirs(auth_dir, exist_ok=True)
    from .workbuddy_checkin import list_auth_files, load_auth

    existing: list[dict[str, str]] = []
    for path in list_auth_files(auth_dir):
        try:
            existing.append(_identity(load_auth(path)))
        except (json.JSONDecodeError, ValueError, OSError):
            continue

    written = 0
    for text in _entries(["WORKBUDDY_AUTH"]):
        for data in _json_accounts(text):
            ident = _identity(data)
            if not ident["access"]:
                raise SystemExit("WORKBUDDY_AUTH 缺少 accessToken")
            if any(_same_account(ident, old) for old in existing):
                continue
            uid = ident["uid"] or hashlib.sha256(ident["access"].encode()).hexdigest()[:12]
            safe = re.sub(r"[^\w.-]", "", uid)[:80] or "account"
            path = os.path.join(auth_dir, f"workbuddy-{safe}.json")
            suffix = 2
            while os.path.exists(path):
                path = os.path.join(auth_dir, f"workbuddy-{safe}-{suffix}.json")
                suffix += 1
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
            existing.append(ident)
            written += 1

    total = len(list_auth_files(auth_dir))
    return total, written


def _self_check() -> None:
    saved = {
        key: os.environ.get(key)
        for key in list(os.environ)
        if key.startswith("DEMO_") or key.startswith("WORKBUDDY_AUTH")
    }

    def clear(prefix: str) -> None:
        for key in list(os.environ):
            if key == prefix or key.startswith(prefix + "_"):
                del os.environ[key]

    clear("DEMO_COOKIE")
    os.environ["DEMO_COOKIE"] = "aaa\n\n# note\nbbb"
    os.environ["DEMO_COOKIE_2"] = "bbb\nccc"
    os.environ["DEMO_COOKIE_10"] = "ddd"
    got = _entries(["DEMO_COOKIE"])
    assert got == ["aaa", "bbb", "ccc", "ddd"], got
    clear("DEMO_COOKIE")
    os.environ["DEMO_COOKIE"] = '{\n  "accessToken": "x"\n}'
    assert _entries(["DEMO_COOKIE"]) == ['{\n  "accessToken": "x"\n}']
    blob = '{"accessToken":"1"}\n---\n[{"accessToken":"2"},{"accessToken":"3"}]'
    parsed = _json_accounts(blob)
    assert [item["accessToken"] for item in parsed] == ["1", "2", "3"]

    import tempfile
    clear("WORKBUDDY_AUTH")
    os.environ["WORKBUDDY_AUTH"] = (
        '{"auth":{"accessToken":"tok-a","refreshToken":"r1"},"account":{"uid":"u1"}}\n'
        "---\n"
        '{"auth":{"accessToken":"tok-b","refreshToken":"r2"},"account":{"uid":"u2"}}'
    )
    with tempfile.TemporaryDirectory() as folder:
        total, written = materialize_workbuddy(folder)
        assert (total, written) == (2, 2), (total, written)
        again, wrote_again = materialize_workbuddy(folder)
        assert (again, wrote_again) == (2, 0), (again, wrote_again)

    clear("DEMO_COOKIE")
    clear("WORKBUDDY_AUTH")
    for key, value in saved.items():
        if value is not None:
            os.environ[key] = value
    print("accounts self-check ok")


def main() -> int:
    if len(sys.argv) == 2 and sys.argv[1] == "--self-check":
        _self_check()
        return 0
    if len(sys.argv) == 3 and sys.argv[1] == "materialize-workbuddy":
        total, written = materialize_workbuddy(sys.argv[2])
        print(f"WorkBuddy 凭证文件 {total} 个，本次新增 {written} 个")
        return 0
    print(
        "usage: python -m checkins.accounts materialize-workbuddy <dir>",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
