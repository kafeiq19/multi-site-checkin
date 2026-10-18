"""SS同盟（绅士同盟，sstm.moe）每日签到 — IPS4 回复签到帖，仅标准库。

签到机制（2026-10 核对过真实页面）:
  「同盟签到区」/forum/72 每天有一个当日签到帖，标题形如
  「版主招募区签到！祝大家开心每一天！【2026/10/5】」。标题里的日期是版主每天改出来的，
  主题创建时间 ≠ 签到日期，所以**只能按标题里的日期找帖**。
  在该帖回复一条即领红包（每份 10~20 节操），帖内显示「回复即可获得 / 还剩 N 份」。
  论坛规则：回复内容与你上一次签到帖的回复完全重复拿不到红包，默认文案带当天日期。
  回帖需要「新手上路」及以上用户组。

触发规则（配合 daily-checkin.yml）:
  * 定时任务（schedule）会正常跑 sstm，但**每个账号每天最多签到一次**。
  * 手动触发（workflow_dispatch）且 sites 入参为空时 **不跑 sstm**（它会以你的账号公开发帖，
    必须显式点名）。要手动跑就填 `sstm`。
  * 「每天最多一次」有两层：① auths/sstm_state.json（auths/ 已被 Actions 缓存）记录当天已成功；
    ② 站点侧判重——翻个人资料页的帖子流，看今天有没有回过这个签到帖，能挡住"你在浏览器里
    手动签过、但缓存里没有记录"的情况。SSTM_FORCE=1 只绕过第 ① 层。
  * 日期一律按**北京时间**算（GitHub runner 是 UTC，凌晨手动跑不会找错天）。

需要 Secret:
  SSTM_COOKIE   浏览器 Cookie，至少含 ips4_login_key、ips4_member_id、ips4_device_key、ips4_ss_id

可选:
  SSTM_BASE     默认 https://sstm.moe
  SSTM_MESSAGE  回复模板，{date} 会替换成当天日期，默认「签到喵~【{date}】」
  SSTM_STATE    状态文件路径，默认 <仓库根>/auths/sstm_state.json
  SSTM_FORCE    设为 1 时忽略当天已签到记录，强制再发一次

已知限制:
  * 回帖是 POST，不幂等。这里只发一次、不重试；结果未确认时会记 status=unconfirmed，
    同一天默认不再重发。
  * 站点若改版（回复表单字段变化），会返回 [FAIL] 并提示，不会静默乱发。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta, timezone

from .http_util import get_text_retry, post_form

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)

BASE_DEFAULT = "https://sstm.moe"
FORUM_PATH = "/forum/72-%E5%90%8C%E7%9B%9F%E7%AD%BE%E5%88%B0%E5%8C%BA/"
DEFAULT_MESSAGE = "签到喵~【{date}】"

# IPS4 回复表单里固定要带的字段
STATIC_FORM = {"_contentReply": "1", "topic_auto_follow": "0", "MAX_FILE_SIZE": "2097152"}

TAG_RE = re.compile(r"<(?:input|textarea)\b[^>]*>", re.I)
ATTR_RE = re.compile(r"""([A-Za-z_:][-\w:.]*)\s*=\s*("([^"]*)"|'([^']*)'|([^\s"'>]+))""")
CLAIMED_RE = re.compile(r"(已领取|已经领取|已获得红包)")
REMAIN_RE = re.compile(r"还剩\s*([\d,]+)\s*份")
PACKET_RE = re.compile(r"回复即可获得")
LOCKED_RE = re.compile(r"(主题已锁定|该主题已关闭|不能再回复|你无权回复)")
FALSEY = ("", "0", "false", "False", "no", "off")

# 论坛的"天"按北京时间算，而 GitHub runner 是 UTC：凌晨手动跑会差一天，所以统一走这里
CN_TZ = timezone(timedelta(hours=8))


def today_cn() -> date:
    """北京时间的今天。"""
    return datetime.now(timezone.utc).astimezone(CN_TZ).date()


# --------------------------------------------------------------------------- 解析


def _attrs(tag: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in ATTR_RE.finditer(tag):
        val = m.group(3)
        if val is None:
            val = m.group(4)
        if val is None:
            val = m.group(5) or ""
        out[m.group(1).lower()] = val
    return out


def parse_fields(html: str) -> list[dict[str, str]]:
    return [_attrs(t) for t in TAG_RE.findall(html or "")]


def strip_tags(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html or "")).strip()


BLOCK_MARKERS = (
    ("lunasec", "站点 WAF（luna）"),
    ("cloudflare", "Cloudflare 挑战"),
    ("waf_zw_verify", "WZWS WAF"),
)


def block_hint(html: str) -> str:
    """非 200 时补一句现场线索，下次出事能分清是拦截还是改版。"""
    low = (html or "").lower()
    for marker, label in BLOCK_MARKERS:
        if marker in low:
            return f"（{label} 拦截页）"
    brief = strip_tags(html)[:80]
    return f"（响应片段：{brief}）" if brief else "（空响应）"


def reply_area(html: str) -> str:
    """截取回复表单片段，避免抓到登录框/搜索框的 csrfKey。

    优先 data-role=replyArea；没有时退而锁定「含 commentform_N_submitted 的 form」。
    """
    html = html or ""
    m = re.search(r"data-role=[\"']replyArea[\"']", html, re.I)
    if m:
        seg = html[m.start():]
        end = seg.lower().find("</form>")
        return seg[: end + 7] if end != -1 else seg

    m2 = re.search(r"name=[\"']commentform_\d+_submitted[\"']", html, re.I)
    if m2:
        start = html.rfind("<form", 0, m2.start())
        if start != -1:
            end = html.lower().find("</form>", m2.start())
            return html[start: end + 7] if end != -1 else html[start:]
    return html


def topic_links(html: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for m in re.finditer(
        r"<a\b([^>]*?)href=[\"']([^\"']*/topic/\d+[^\"']*)[\"']([^>]*)>(.*?)</a>",
        html or "",
        re.I | re.S,
    ):
        attrs = _attrs("<a " + m.group(1) + m.group(3) + ">")
        out.append(
            {
                "raw_href": m.group(2),
                "text": strip_tags(m.group(4)),
                "title": attrs.get("title", ""),
            }
        )
    return out


def topic_id(url: str) -> str:
    m = re.search(r"/topic/(\d+)", url or "")
    return m.group(1) if m else ""


def date_tag(day: date) -> str:
    return f"【{day.year}/{day.month}/{day.day}】"


def login_name(html: str) -> str:
    m = re.search(r"id=[\"']elUserLink[\"'][^>]*>(.*?)</a>", html or "", re.I | re.S)
    return strip_tags(m.group(1)) if m else ""


def packet_left(html: str) -> int | None:
    m = REMAIN_RE.search(html or "")
    return int(m.group(1).replace(",", "")) if m else None


def find_topic(html: str, today: date, allow_yesterday: bool = True) -> tuple[dict | None, date | None]:
    """按标题日期找当日签到帖；找不到可回退昨天，再不行取第一个「签到」类主题。"""
    links = topic_links(html)
    days = [today] + ([today - timedelta(days=1)] if allow_yesterday else [])
    for day in days:
        pat = date_tag(day)
        for link in links:
            if pat in f"{link['text']} {link['title']} {link['raw_href']}":
                return link, day
    for link in links:
        if "签到" in link["text"] or "签到" in link["title"]:
            return link, None
    return None, None


def parse_reply_form(html: str) -> dict[str, str]:
    """从主题页解析回复表单字段。返回空 dict 表示没有回复框。"""
    seg = reply_area(html)
    fields = parse_fields(seg)
    csrf = next((f.get("value", "") for f in fields if f.get("name") == "csrfKey"), "")
    submitted = next(
        (f["name"] for f in fields if re.fullmatch(r"commentform_\d+_submitted", f.get("name") or "")),
        None,
    )
    if not csrf or not submitted:
        return {}

    editor = ""
    m = re.search(r"<(?:textarea|div)\b[^>]*data-role=[\"']contentEditor[\"'][^>]*>", html, re.I)
    if m:
        editor = _attrs(m.group(0)).get("name", "")
    if not editor:
        # 回退时跳过 topic_comment_<id>_noscript 那个诱饵字段
        editor = next(
            (
                f["name"]
                for f in parse_fields(html)
                if (f.get("name") or "").startswith("topic_comment_")
                and not (f.get("name") or "").endswith("_noscript")
            ),
            "",
        )
    if not editor:
        return {}

    # 固定字段优先用页面上的真实值（MAX_FILE_SIZE 站点改过：2023 是 2097152，2026 是 5242880）
    out: dict[str, str] = {"csrfKey": csrf, submitted: "1"}
    for name, default in STATIC_FORM.items():
        value = next((f.get("value", "") for f in fields if f.get("name") == name), "")
        out[name] = value or default
    plupload = next((f.get("value", "") for f in fields if f.get("name") == "plupload"), "")
    if plupload:
        out["plupload"] = plupload
    out["_editor"] = editor
    return out


def last_page_url(html: str, topic_url: str) -> str:
    """最后一页的 URL。这个站用 /page/N/ 路径式分页（也兼容 ?page=N）。"""
    base = (topic_url or "").rstrip("/")
    path_pages = [int(x) for x in re.findall(r"/page/(\d+)/?", html or "")]
    if path_pages:
        return f"{base}/page/{max(path_pages)}/"
    query_pages = [int(x) for x in re.findall(r"[?&]page=(\d+)", html or "")]
    if query_pages:
        sep = "&" if "?" in base else "?"
        return f"{base}{sep}page={max(query_pages)}"
    return topic_url


# --------------------------------------------------------------------------- 每天最多一次


def state_path() -> str:
    explicit = os.environ.get("SSTM_STATE", "").strip()
    if explicit:
        return explicit
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "auths", "sstm_state.json")


def load_state() -> dict:
    try:
        with open(state_path(), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    path = state_path()
    try:
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp, path)
    except OSError:
        # 没缓存也能签到，只是少一层防重复
        pass


def account_keys(cookie: str, who: str = "") -> list[str]:
    """账号标识：优先 cookie 里的 ips4_member_id，其次用户名。"""
    keys: list[str] = []
    m = re.search(r"ips4_member_id=([^;\s]+)", cookie or "")
    if m and m.group(1):
        keys.append("id:" + m.group(1))
    if who:
        keys.append("name:" + who)
    if not keys:
        keys.append("ck:" + hashlib.sha256((cookie or "").encode()).hexdigest()[:12])
    return keys


def record_for(state: dict, keys: list[str]) -> dict:
    accounts = state.get("accounts")
    if not isinstance(accounts, dict):
        return {}
    for key in keys:
        entry = accounts.get(key)
        if isinstance(entry, dict) and entry:
            return entry
    return {}


def write_record(state: dict, key: str, entry: dict) -> None:
    accounts = state.get("accounts")
    if not isinstance(accounts, dict):
        accounts = {}
        state["accounts"] = accounts
    accounts[key] = entry
    save_state(state)


def is_forced() -> bool:
    return os.environ.get("SSTM_FORCE", "").strip() not in FALSEY


def guard(state: dict, keys: list[str], today_str: str) -> dict | None:
    """当天已处理过就返回一条结果，否则 None。"""
    if is_forced():
        return None
    entry = record_for(state, keys)
    if entry.get("date") != today_str:
        return None
    if entry.get("status") == "ok":
        return {"ok": True, "msg": f"SSTM: 今日已签到（本地记录 {entry.get('at', '')}），跳过"}
    return {
        "ok": False,
        "msg": "SSTM: 今天已尝试过但结果未确认，按「每天最多一次」跳过；"
        "确认没发出去可设 SSTM_FORCE=1 再跑",
    }


def member_id_of(cookie: str) -> str:
    m = re.search(r"ips4_member_id=(\d+)", cookie or "")
    return m.group(1) if m else ""


def profile_url_from(html: str, member_id: str, base: str) -> str:
    """从页面顶栏取本账号的个人资料页链接。"""
    if not member_id:
        return ""
    m = re.search(r"href=['\"]([^'\"]*/profile/" + re.escape(member_id) + r"-[^'\"]*/)['\"]", html or "")
    if not m:
        return ""
    url = m.group(1)
    return url if url.startswith("http") else base + url


def _utc_to_cn_date(value: str) -> date | None:
    try:
        stamp = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(CN_TZ).date()


def posted_in_topic_on(profile_html: str, topic: str, day: date) -> bool:
    """个人资料页的帖子流里，有没有「day 那天发在 topic 里」的帖子。

    条目形如 <li data-rowID='19114313'>…<a href='…/topic/383298-…?do=findComment&comment=19114313'>
    …<time datetime='2026-10-05T09:08:11Z'>，datetime 是 UTC。
    """
    if not topic:
        return False
    chunks = re.split(r"data-rowID=['\"]\d+['\"]", profile_html or "")
    for chunk in chunks[1:]:
        link = re.search(r"href=['\"]([^'\"]*?/topic/(\d+)[^'\"]*)['\"]", chunk)
        if not link or link.group(2) != str(topic):
            continue
        stamp = re.search(r"<time[^>]*datetime=['\"]([^'\"]+)['\"]", chunk)
        if stamp and _utc_to_cn_date(stamp.group(1)) == day:
            return True
    return False


def already_signed_today(cookie: str, headers: dict, base: str, topic_html: str,
                         topic: str, timeout: int = 20) -> bool | None:
    """站点侧判重：今天是否已经在这个签到帖里回复过。

    站点没有「已签到」标记，但个人资料页的「帖子」列表会列出自己的回复（时间倒序、带时间戳），
    所以能看出今天有没有回过这个帖子。判断不了时返回 None —— 只拦 True，避免误判漏签。
    """
    profile = profile_url_from(topic_html, member_id_of(cookie), base)
    if not profile:
        return None
    status, page = get_text_retry(
        profile.rstrip("/") + "/content/?type=forums_topic_post",
        headers=headers,
        timeout=timeout,
        attempts=2,
        label="SSTM 资料页",
    )
    if status != 200:
        return None
    return posted_in_topic_on(page, topic, today_cn())


# --------------------------------------------------------------------------- 主流程


def _headers(cookie: str) -> dict[str, str]:
    base = os.environ.get("SSTM_BASE", BASE_DEFAULT).rstrip("/")
    return {
        "Cookie": cookie,
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": f"{base}/",
    }


def _run_one(cookie: str) -> list[dict]:
    base = os.environ.get("SSTM_BASE", BASE_DEFAULT).rstrip("/")
    headers = _headers(cookie)
    today = today_cn()
    today_str = today.isoformat()
    template = os.environ.get("SSTM_MESSAGE", DEFAULT_MESSAGE)
    try:
        message = template.format(date=f"{today.year}/{today.month}/{today.day}")
    except (KeyError, IndexError, ValueError):
        message = DEFAULT_MESSAGE.format(date=f"{today.year}/{today.month}/{today.day}")

    state = load_state()
    keys = account_keys(cookie)
    early = guard(state, keys, today_str)
    if early:
        return [early]

    # 1) 签到区列表
    status, listing = get_text_retry(f"{base}{FORUM_PATH}", headers=headers, label="SSTM 签到区")
    if status != 200:
        return [{"ok": False, "msg": f"SSTM: 签到区 HTTP {status}{block_hint(listing)}"}]
    if "cloudflare" in listing.lower() and "elUserLink" not in listing:
        return [{"ok": False, "msg": "SSTM: 被 Cloudflare 拦了，Cookie 需要带 cf_clearance 或换网络"}]

    link, hit_day = find_topic(listing, today)
    if not link:
        return [{"ok": False, "msg": f"SSTM: 没找到 {today} 的签到帖（标题日期未出现，可能版主还没改标题）"}]

    topic_url = link["raw_href"]
    if topic_url.startswith("/"):
        topic_url = base + topic_url
    day_note = f"{hit_day}" if hit_day else "标题未命中，按「签到」类主题取用"

    # 2) 主题页
    status, topic = get_text_retry(topic_url, headers=headers, label="SSTM 签到帖")
    if status != 200:
        return [{"ok": False, "msg": f"SSTM: 签到帖 HTTP {status}（{day_note}）{block_hint(topic)}"}]

    who = login_name(topic) or login_name(listing)
    keys = account_keys(cookie, who)
    again = guard(load_state(), keys, today_str)
    if again:
        return [again]

    form = parse_reply_form(topic)
    if not form:
        if not who:
            return [{"ok": False, "msg": "SSTM: Cookie 失效（页面未见登录态），请重新抓取"}]
        if LOCKED_RE.search(topic):
            return [{"ok": False, "msg": f"SSTM: 主题已锁定，今日未能签到（{day_note}）"}]
        if CLAIMED_RE.search(topic) and not PACKET_RE.search(topic):
            return [{"ok": True, "msg": f"SSTM: {who} 今日已签到（页面显示已领取）"}]
        return [
            {
                "ok": False,
                "msg": f"SSTM: {who} 已登录但没找到回复框（用户组不足？主题已锁？站点改版？）",
            }
        ]

    # 站点侧判重：站点没有「已签到」标记，但资料页帖子流能看出今天是否已在此帖回复。
    # 这一层能挡住"你在浏览器里手动签过、缓存里却没记录"的情况。
    try:
        site_done = already_signed_today(cookie, headers, base, topic, topic_id(topic_url))
    except Exception:  # noqa: BLE001 - 判重失败不该影响签到
        site_done = None
    if site_done:
        stamp = datetime.now(CN_TZ).isoformat(timespec="seconds")
        write_record(
            load_state(),
            keys[0],
            {
                "date": today_str,
                "status": "ok",
                "at": stamp,
                "topic": topic_id(topic_url),
                "who": who,
                "note": "站点侧检测到今日已在该帖回复",
            },
        )
        return [{"ok": True, "msg": f"SSTM: {who} 今天已在本帖回复过（资料页帖子流里有今天的记录），跳过"}]

    left_before = packet_left(topic)
    if PACKET_RE.search(topic) and left_before == 0:
        return [{"ok": True, "msg": "SSTM: 红包已领完，跳过（不是配置问题）"}]

    # 3) 回复（只发一次，绝不重试）
    editor = form.pop("_editor")
    payload = dict(form)
    payload[editor] = f"<p>{message}</p>"

    stamp = datetime.now(CN_TZ).isoformat(timespec="seconds")
    status, after = post_form(topic_url, payload, headers=headers)
    if status != 200:
        write_record(
            load_state(),
            keys[0],
            {"date": today_str, "status": "unconfirmed", "at": stamp, "topic": topic_id(topic_url), "who": who},
        )
        return [{"ok": False, "msg": f"SSTM: 回帖 HTTP {status}，结果未知，请手动确认（今天不会自动重发）"}]

    key = re.sub(r"\s+", "", message)
    confirmed = key in re.sub(r"\s+", "", strip_tags(after))
    if not confirmed:
        status2, last_html = get_text_retry(
            last_page_url(after or topic, topic_url), headers=headers, attempts=2, label="SSTM 末页确认"
        )
        if status2 == 200:
            confirmed = key in re.sub(r"\s+", "", strip_tags(last_html))

    left_after = packet_left(after)
    delta = ""
    if left_before is not None and left_after is not None:
        delta = f"，红包剩余 {left_before}→{left_after}"
        if left_before == left_after:
            delta += "（未减少，可能未被计入，建议手动看一眼）"

    entry = {
        "date": today_str,
        "status": "ok" if confirmed else "unconfirmed",
        "at": stamp,
        "topic": topic_id(topic_url),
        "who": who,
    }
    write_record(load_state(), keys[0], entry)

    if not confirmed:
        return [{"ok": False, "msg": f"SSTM: 回帖结果未确认{delta}，请手动打开帖子确认（今天默认不再重发）"}]
    return [{"ok": True, "msg": f"SSTM: {who} 签到成功（{day_note}）{delta}"}]


def run() -> list[dict]:
    from .accounts import credential_values, tag

    cookies = credential_values(["SSTM_COOKIE"])
    if not cookies:
        return [{"ok": False, "msg": "未设置 SSTM_COOKIE"}]
    results: list[dict] = []
    for index, cookie in enumerate(cookies, 1):
        results.extend(tag(_run_one(cookie), index, len(cookies)))
    return results


# --------------------------------------------------------------------------- 自测


def _self_check() -> None:
    """离线自测：只验证解析与「每天一次」逻辑，不联网、不发帖。"""
    import tempfile

    today = today_cn()
    pat = date_tag(today)
    listing = f"""
    <html><body>
      <form id="login"><input type="hidden" name="csrfKey" value="LOGIN"></form>
      <a href="/topic/177580-ss同盟总版规/">SS同盟总版规</a>
      <a href="/topic/383298-x/" title="版主招募区签到！祝大家开心每一天！{pat}">
        版主招募区签到！祝大家开心每一天！{pat}</a>
      <a href="/topic/383269-y/">版主招募区签到！{date_tag(today - timedelta(days=1))}</a>
    </body></html>
    """
    link, hit = find_topic(listing, today)
    assert link and hit == today and "383298" in link["raw_href"], (link, hit)
    assert topic_id(link["raw_href"]) == "383298"

    only_yesterday = f'<html><a href="/topic/1-a/">签到{date_tag(today - timedelta(days=1))}</a></html>'
    link_y, hit_y = find_topic(only_yesterday, today)
    assert link_y is not None and hit_y == today - timedelta(days=1), (link_y, hit_y)

    topic_html = """
    <html><body>
      <form action="/login/"><input type="hidden" name="csrfKey" value="LOGIN_CSRF">
        <input id="auth" name="auth"></form>
      <div class="ipsAreaBackground">
        <form action="/topic/383298-x/" method="post" data-role="replyForm">
          <input type="hidden" name="csrfKey" value="REPLY_CSRF">
          <input type="hidden" name="plupload" value="PL">
          <input type="hidden" name="commentform_999_submitted" value="1">
          <textarea name="topic_comment_999" data-role="contentEditor"></textarea>
        </form>
      </div>
      <div>回复即可获得 每份 20节操 还剩 1,417 份</div>
    </body></html>
    """
    form = parse_reply_form(topic_html)
    assert form.get("csrfKey") == "REPLY_CSRF", form
    assert form.get("commentform_999_submitted") == "1", form
    assert form.get("_editor") == "topic_comment_999", form
    assert form.get("plupload") == "PL", form
    assert packet_left(topic_html) == 1417
    # 分页：这个站是 /page/N/ 路径式（2026-10 实测：第 1 页里出现 /page/2/ … /page/25/）
    assert last_page_url(".../page/2/ .../page/25/", "https://sstm.moe/topic/383298-x/").endswith("/topic/383298-x/page/25/"), \
        last_page_url(".../page/2/ .../page/25/", "https://sstm.moe/topic/383298-x/")
    assert last_page_url("x?page=3&y=1", "https://sstm.moe/topic/1-a/").endswith("/topic/1-a?page=3")
    assert last_page_url("<html>没有分页</html>", "https://sstm.moe/topic/1-a/") == "https://sstm.moe/topic/1-a/"

    no_form = '<html><body><form><input name="csrfKey" value="X"></form></body></html>'
    assert parse_reply_form(no_form) == {}, parse_reply_form(no_form)

    # 2026-10-05 实测到的真实回复框（登录态），含 _noscript 诱饵与新的 MAX_FILE_SIZE
    real_form = """
    <div data-role="replyArea">
      <form method="post">
        <input type="hidden" name="commentform_383298_submitted" value="1">
        <input type="hidden" name="csrfKey" value="REAL_CSRF">
        <input type="hidden" name="_contentReply" value="1">
        <input type="hidden" name="MAX_FILE_SIZE" value="5242880">
        <input type="hidden" name="plupload" value="PLUPLOAD_REAL">
        <textarea name="topic_comment_383298_noscript"></textarea>
        <textarea name="topic_comment_383298" data-role="contentEditor"></textarea>
        <input type="hidden" name="topic_auto_follow" value="0">
        <input type="checkbox" name="topic_auto_follow_checkbox" value="1">
      </form>
    </div>
    """
    rform = parse_reply_form(real_form)
    assert rform.get("commentform_383298_submitted") == "1", rform
    assert rform.get("csrfKey") == "REAL_CSRF", rform
    assert rform.get("_editor") == "topic_comment_383298", rform
    assert rform.get("MAX_FILE_SIZE") == "5242880", rform
    assert rform.get("plupload") == "PLUPLOAD_REAL", rform
    assert rform.get("_contentReply") == "1" and rform.get("topic_auto_follow") == "0", rform

    # 没有 data-role 时也不该选到 _noscript
    no_role = real_form.replace(' data-role="contentEditor"', "")
    assert parse_reply_form(no_role).get("_editor") == "topic_comment_383298", parse_reply_form(no_role)

    # 「每天最多一次」
    saved_state, saved_force = os.environ.get("SSTM_STATE"), os.environ.get("SSTM_FORCE")
    with tempfile.TemporaryDirectory() as folder:
        os.environ["SSTM_STATE"] = os.path.join(folder, "state.json")
        os.environ.pop("SSTM_FORCE", None)
        cookie = "ips4_login_key=k; ips4_member_id=777; ips4_ss_id=s"
        assert account_keys(cookie) == ["id:777"], account_keys(cookie)
        assert account_keys("ips4_login_key=k", "某人") == ["name:某人"]
        assert account_keys("x=1")[0].startswith("ck:")

        state = load_state()
        assert state == {}
        assert guard(state, ["id:777"], today.isoformat()) is None

        write_record(state, "id:777", {"date": today.isoformat(), "status": "ok", "at": "now"})
        got = guard(load_state(), ["id:777"], today.isoformat())
        assert got and got["ok"] is True and "今日已签到" in got["msg"], got

        write_record(load_state(), "id:777", {"date": today.isoformat(), "status": "unconfirmed", "at": "now"})
        got2 = guard(load_state(), ["id:777"], today.isoformat())
        assert got2 and got2["ok"] is False and "SSTM_FORCE" in got2["msg"], got2

        os.environ["SSTM_FORCE"] = "1"
        assert guard(load_state(), ["id:777"], today.isoformat()) is None
        os.environ.pop("SSTM_FORCE", None)

        # 昨天的记录不该拦住今天
        write_record(load_state(), "id:777", {"date": (today - timedelta(days=1)).isoformat(), "status": "ok"})
        assert guard(load_state(), ["id:777"], today.isoformat()) is None

    # 北京时间的"今天"（runner 是 UTC）
    assert _utc_to_cn_date("2026-10-05T09:08:11Z") == date(2026, 10, 5)
    assert _utc_to_cn_date("2026-10-04T16:30:00Z") == date(2026, 10, 5), "北京凌晨 00:30 要算 10-05"
    assert _utc_to_cn_date("2026-10-04T15:59:00Z") == date(2026, 10, 4)
    assert _utc_to_cn_date("不是时间") is None

    # 站点侧判重：个人资料页帖子流
    profile_html = """
    <li class='ipsMargin' data-rowID='19114313'>
      <a href='https://sstm.moe/topic/383298-x/?do=findComment&amp;comment=19114313'>发布于
        <time datetime='2026-10-05T09:08:11Z' title='2026年10月05日 17:08'>18 分钟前</time></a>
      <div data-role='commentContent'><p>签到喵~【2026/10/5】</p></div>
    </li>
    <li class='ipsMargin' data-rowID='19000000'>
      <a href='https://sstm.moe/topic/383269-y/?do=findComment&amp;comment=19000000'>发布于
        <time datetime='2026-10-05T02:00:00Z' title='2026年10月05日 10:00'>10 小时前</time></a>
    </li>
    """
    assert posted_in_topic_on(profile_html, "383298", date(2026, 10, 5)) is True
    assert posted_in_topic_on(profile_html, "383298", date(2026, 10, 4)) is False, "日期不符不该算"
    assert posted_in_topic_on(profile_html, "999999", date(2026, 10, 5)) is False, "别的帖子不该算"
    assert posted_in_topic_on("<html>空</html>", "383298", date(2026, 10, 5)) is False
    assert posted_in_topic_on(profile_html, "", date(2026, 10, 5)) is False
    midnight = '<li data-rowID="1"><a href="/topic/383298-x/">x</a><time datetime="2026-10-04T16:30:00Z"></time></li>'
    assert posted_in_topic_on(midnight, "383298", date(2026, 10, 5)) is True, "北京凌晨那条要算今天"

    chrome = '<a href="https://sstm.moe/profile/44604-%E5%92%96%E5%95%A1%E3%80%83/" title="转到您的个人资料">'
    assert profile_url_from(chrome, "44604", "https://sstm.moe").endswith("/profile/44604-%E5%92%96%E5%95%A1%E3%80%83/")
    assert profile_url_from(chrome, "99999", "https://sstm.moe") == ""
    assert member_id_of("a=1; ips4_member_id=44604; b=2") == "44604"
    assert member_id_of("a=1") == ""

    if saved_state is None:
        os.environ.pop("SSTM_STATE", None)
    else:
        os.environ["SSTM_STATE"] = saved_state
    if saved_force is not None:
        os.environ["SSTM_FORCE"] = saved_force
    print("sstm self-check ok")


def main() -> int:
    import sys

    if len(sys.argv) == 2 and sys.argv[1] == "--self-check":
        _self_check()
        return 0
    print("usage: python -m checkins.sstm --self-check", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
