"""签到结果邮件。SMTP 只从环境变量读，仓库里不放授权码。"""
from __future__ import annotations

import argparse
import os
import smtplib
import ssl
import time
from datetime import datetime, timezone, timedelta
from email.header import Header
from email.mime.text import MIMEText
from email.utils import formataddr, formatdate, parseaddr
from pathlib import Path

SENT_MARK = ".checkin-mail-sent"
BJT = timezone(timedelta(hours=8))


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def smtp_config() -> dict[str, str | int | bool] | None:
    user = _env("SMTP_USER")
    password = _env("SMTP_PASS")
    if not user or not password:
        return None
    host = _env("SMTP_HOST")
    if not host:
        domain = user.rsplit("@", 1)[-1].lower() if "@" in user else ""
        host = {
            "qq.com": "smtp.qq.com",
            "163.com": "smtp.163.com",
            "126.com": "smtp.126.com",
            "gmail.com": "smtp.gmail.com",
        }.get(domain, "smtp.qq.com")
    port = int(_env("SMTP_PORT") or ("587" if host == "smtp.gmail.com" else "465"))
    mail_from = _env("MAIL_FROM") or user
    mail_to = _env("MAIL_TO") or user
    to_addrs = [part.strip() for part in mail_to.replace(";", ",").split(",") if part.strip()]
    if not to_addrs:
        return None
    use_ssl = _env("SMTP_SSL", "1" if port == 465 else "0") not in ("0", "false", "no")
    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "mail_from": mail_from,
        "to_addrs": to_addrs,
        "use_ssl": use_ssl,
    }


def _send_once(cfg: dict, msg: MIMEText) -> None:
    ctx = ssl.create_default_context()
    host, port = cfg["host"], int(cfg["port"])
    if cfg["use_ssl"] or port == 465:
        server = smtplib.SMTP_SSL(host, port, timeout=30, context=ctx)
    else:
        server = smtplib.SMTP(host, port, timeout=30)
        server.ehlo()
        server.starttls(context=ctx)
        server.ehlo()
    with server:
        server.login(cfg["user"], cfg["password"])
        server.sendmail(cfg["mail_from"], cfg["to_addrs"], msg.as_string())


def send_mail(subject: str, body: str) -> bool:
    cfg = smtp_config()
    if cfg is None:
        print("[通知] 未配置 SMTP_USER / SMTP_PASS，跳过邮件")
        return False
    from_name, from_addr = parseaddr(str(cfg["mail_from"]))
    if not from_addr:
        from_addr = str(cfg["user"])
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = formataddr((str(Header(from_name or "多渠道签到", "utf-8")), from_addr))
    msg["To"] = ", ".join(cfg["to_addrs"])
    msg["Date"] = formatdate(localtime=True)

    last_err: Exception | None = None
    for attempt in range(1, 4):
        try:
            _send_once(cfg, msg)
            print(f"[通知] 邮件已发送 → {', '.join(cfg['to_addrs'])}")
            return True
        except smtplib.SMTPAuthenticationError:
            print("[通知] SMTP 认证失败：检查 SMTP_USER 与授权码（不是登录密码）")
            return False
        except (smtplib.SMTPException, OSError) as e:
            last_err = e
            print(f"[通知] 发信第 {attempt} 次失败：{type(e).__name__}")
            time.sleep(min(3 * attempt, 10))
    print(f"[通知] 邮件最终发送失败：{type(last_err).__name__}")
    return False


def mark_sent(root: str | None = None) -> None:
    path = Path(root or os.getcwd()) / SENT_MARK
    try:
        path.write_text("1", encoding="utf-8")
    except OSError:
        pass


def already_sent(root: str | None = None) -> bool:
    return (Path(root or os.getcwd()) / SENT_MARK).is_file()


def run_url() -> str:
    server = _env("GITHUB_SERVER_URL")
    repo = _env("GITHUB_REPOSITORY")
    run_id = _env("GITHUB_RUN_ID")
    if server and repo and run_id:
        return f"{server}/{repo}/actions/runs/{run_id}"
    return ""


def notify_checkin(
    ok: bool,
    lines: list[str],
    extra: str = "",
    fail_count: int = 0,
    expired: list[tuple[str, str, str]] | None = None,
    manual: list[tuple[str, str]] | None = None,
) -> bool:
    """发签到汇总邮件。

    expired: [(站点名, Secret 名, 说明)] —— 凭证失效，最需要人看见，进标题。
    manual:  [(站点名, 说明)]           —— 只能人工去点（签到入口只在桌面客户端的站点），单独一段。
    """
    expired = list(expired or [])
    manual = list(manual or [])
    now = datetime.now(BJT).strftime("%Y-%m-%d %H:%M")
    names = lambda items: "、".join(item[0] for item in items[:3]) + ("…" if len(items) > 3 else "")
    if not ok:
        status = "失败"
    elif expired:
        status = f"掉登录：{names(expired)}"
    elif manual:
        status = f"待手动：{names(manual)}"
    elif fail_count > 0:
        status = "完成（部分失败）"
    else:
        status = "完成"
    subject = f"[多渠道签到] {status} {now}"
    body_lines = [f"多渠道每日签到 {status}", f"时间（北京）：{now}", ""]
    if expired:
        body_lines.append("⚠ 以下渠道登录已失效，今天没签到，需要重新抓 Cookie：")
        for label, secret, msg in expired:
            body_lines.append(f"  - {label}：抓完更新 Secret {secret}")
            body_lines.append(f"    （{msg}）")
        body_lines.append("")
    if manual:
        body_lines.append("✋ 以下渠道脚本做不了，需要你手动点一下：")
        for label, msg in manual:
            body_lines.append(f"  - {label}：{msg}")
        body_lines.append("")
    body_lines.extend(lines or ["（没有明细）"])
    url = run_url()
    if url:
        body_lines.extend(["", f"运行记录：{url}"])
    if extra:
        body_lines.extend(["", extra.strip()])
    sent = send_mail(subject, "\n".join(body_lines).rstrip() + "\n")
    if sent:
        mark_sent()
    return sent


def main() -> int:
    ap = argparse.ArgumentParser(description="发送签到进度邮件")
    ap.add_argument("--subject", default="")
    ap.add_argument("--body", default="")
    ap.add_argument("--body-file", default="")
    ap.add_argument("--ok", action="store_true")
    ap.add_argument("--failed", action="store_true")
    ap.add_argument("--skip-if-sent", action="store_true")
    args = ap.parse_args()

    if args.skip_if_sent and already_sent():
        print("[通知] 本次已发过邮件，跳过")
        return 0

    body = args.body
    if args.body_file:
        body = Path(args.body_file).read_text(encoding="utf-8", errors="replace")
    ok = args.ok and not args.failed
    lines = [line.rstrip() for line in (body or "").splitlines()]
    subject = args.subject
    if subject:
        sent = send_mail(subject, (body or "（空）").rstrip() + "\n")
        if sent:
            mark_sent()
        return 0 if sent else 1
    notify_checkin(ok, lines)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
