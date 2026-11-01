# 多渠道每日签到

在 GitHub Actions 上给多个网站做每日签到。克隆仓库后，按下面每个渠道配好自己的 Secret 即可。

定时为每天北京时间 09:08。也可以在 Actions 里手动运行。未配置的渠道会跳过。

| 标记 | 含义 |
|---|---|
| `[OK]` | 签到成功，或今天已经签过 |
| `[AUTH]` | 凭证（Cookie/token）失效，今天没签到 —— 需要重新抓，邮件标题会写「掉登录：站点名」 |
| `[MAN]` | 脚本做不了、只能人工点（例如签到入口只在桌面客户端），邮件标题会写「待手动：站点名」 |
| `[FAIL]` | 该渠道其他失败。整次任务只要跑完，工作流仍记为成功 |
| `[skip]` | 未配置（会列在汇总里，不会悄悄消失） |

全部已配置渠道都跑完时，邮件标题按「失败 → 掉登录 → 待手动 → 完成（部分失败）→ 完成」的顺序取。
渠道失败不会让工作流变红，**邮件是唯一告警通道**，所以别把通知关掉。

工作流文件已经在 `.github/workflows/daily-checkin.yml`，不用自己新建。

## 配置 Actions

1. 把本仓库放到自己的 GitHub 账号下。可以用 Fork，也可以新建一个空仓库再把代码推上去。定时任务只在默认分支上运行，请把默认分支留在 `main`。
2. 打开仓库的 **Actions**。如果页面提示工作流未启用，点击 **I understand my workflows, go ahead and enable them**。
3. 左侧会出现 **多渠道每日签到**。先不要运行，回到仓库 **Settings → Secrets and variables → Actions**。
4. 点击 **New repository secret**。Name 填写下面某个渠道的 Secret 名，Secret 粘贴凭证原文。不加引号，也不加 `Cookie:` 前缀。需要几个渠道就建几个。每个渠道的取法和示例在后文。
5. 回到 **Actions → 多渠道每日签到 → Run workflow**。Branch 选 `main`。`sites` 留空表示跑全部已配置渠道（贴吧最后跑）；只跑一部分时按空格填写站点名，例如 `tieba smzdm`。注意 `sstm` 是例外：`sites` 留空时不会跑它，必须显式写 `sstm`。点击绿色的 **Run workflow**。
6. 在运行列表里点开这一次，再点开 **执行签到**。看到 `[OK]` 即该渠道已签到或今天已经签过。`[skip]` 表示对应 Secret 还没配。
7. 手动跑通之后，每天北京时间 09:08 会自动运行，不需要再点。GitHub 高峰期可能把定时任务推迟或丢弃，一般会在几小时内补跑；若当天始终没跑，到 Actions 里手动 Run 一次即可。仓库连续 60 天没有任何活动时，GitHub 会停用 schedule，到 Actions 里点 **Enable workflow** 恢复（本仓库另有 `keepalive` 工作流定期提交心跳，降低被停用概率）。

用命令写入 Secret 时，在仓库根目录执行。令牌需要目标仓库的 Secrets 写权限。`GH_REPO` 必填。

```bash
export GH_PASS="GitHub 个人访问令牌"
export GH_REPO="用户名/仓库名"
python tools/set_secret.py <Secret 名> <凭证文件>
```

`GH_PASS` / `GH_REPO` 在 cmd.exe 里用 `set GH_PASS=...`，PowerShell 里用 `$env:GH_PASS="..."`（`export` 只有 bash 认）。

不想要令牌就直接走网页，效果一样：仓库 → **Settings → Secrets and variables → Actions → New repository secret**，Name 填 Secret 名，Secret 把凭证文件内容整个粘进去。

网站 Cookie 可以用脚本抓取。需要本机 Chrome / Edge。

```bash
pip install playwright
python tools/wait_login.py <站点名>
```

登录完成后，Cookie 保存到 `auths/<站点名>_cookie.txt`。`auths/` 已在 `.gitignore` 中，不要提交。

## WorkBuddy

Secret：`WORKBUDDY_AUTH`

本机先登录 WorkBuddy 或 CodeBuddy，再执行：

```bash
python tools/export_workbuddy_auth.py
```

输出 `auths/workbuddy-auth.json`，全文写入 Secret。字段见 `auth.example.json`，至少包含 `auth.accessToken` 与 `auth.refreshToken`。

多个账号写成一个 JSON 数组，或在两段 JSON 之间单独放一行 `---`。也可以分别写入 `WORKBUDDY_AUTH`、`WORKBUDDY_AUTH_2`、`WORKBUDDY_AUTH_3`。

签到结果可推到 Bark。Secret 名 `BARK_URL`，值为 `https://api.day.app/<key>`。

签到跑完（含部分渠道失败）或整次崩掉，都会发进度邮件。配好下面这组 Secret 即可，授权码只放 Secret，不要写进仓库。

| Secret | 含义 |
|---|---|
| `SMTP_USER` | 发件邮箱，例如 QQ 邮箱 |
| `SMTP_PASS` | 邮箱 SMTP/IMAP 授权码，不是登录密码 |
| `MAIL_TO` | 收件邮箱，多个用逗号分隔。不填则发给 `SMTP_USER` |
| `SMTP_HOST` | 可选。QQ 邮箱可不填，脚本会用 `smtp.qq.com` |
| `SMTP_PORT` | 可选。默认 `465` |
| `MAIL_FROM` | 可选。默认与 `SMTP_USER` 相同 |

QQ 邮箱：在邮箱设置里开启 SMTP，把生成的授权码写入 `SMTP_PASS`。

邮件标题按严重程度排队，看一眼标题就知道今天要不要动手：

| 标题 | 含义 | 要做什么 |
|---|---|---|
| `失败` | 脚本自己崩了（没跑完） | 看正文里的异常信息 |
| `掉登录：库库AI、贴吧` | 有渠道凭证失效，当天**没签到** | 重抓 Cookie 更新对应 Secret |
| `待手动：某某站` | 脚本做不了，只能人工点 | 去对应客户端/页面点一下 |
| `完成（部分失败）` | 有渠道报错，但不是凭证问题 | 看 `[FAIL]` 那几行 |
| `完成` | 全部正常（含"今天已签过"） | 不用管 |

正文最上面会单独列出「⚠ 登录失效」和「✋ 需要手动点一下」两段，带上要更新的 Secret 名和重新抓取命令；
下面的明细里，`[OK]` 是签到/已签，`[AUTH]` 是凭证失效，`[MAN]` 是需要人工，`[FAIL]` 是其他失败，
`[skip]` 是 Secret 没配（这类渠道会被列进汇总里，别再让它悄悄消失）。

示例：

```text
Name: WORKBUDDY_AUTH
Secret:
{
  "auth": {
    "accessToken": "your-access-token",
    "refreshToken": "your-refresh-token",
    "expiresAt": 1795283320,
    "tokenType": "Bearer"
  },
  "account": {
    "uid": "your-uid",
    "nickname": "your-nickname"
  }
}
```

```text
Name: BARK_URL
Secret:
https://api.day.app/your-key
```

## 森空岛

Secret：`SKLAND_TOKEN`

填写登录森空岛时鹰角通行证返回的 token，对应登录请求中 `type` 为 `0` 的结果。一个 token 占一行。

会自动签到明日方舟和明日方舟：终末地（森空岛里绑定了哪个就签哪个，角色逐个签）。

可选 Secret `SKLAND_UIDS`：只签部分明日方舟角色时填，多个 UID 用逗号分隔。该项对全部
token 生效。各账号签自己的角色时不要填写。终末地默认全部绑定角色都签，要过滤的话另加
Secret `SKLAND_ENDFIELD_UIDS`，填终末地的 roleId。

示例：

```text
Name: SKLAND_TOKEN
Secret:
your-skland-token

Name: SKLAND_UIDS
Secret:
123456789,987654321
```

两个号写在同一个 Secret 里：

```text
Name: SKLAND_TOKEN
Secret:
# 主号
your-skland-token-1
# 小号
your-skland-token-2
```

## 绅士之庭

Secret：`GMGARD_COOKIE`

打开 https://gmgard.us/ 并登录。把任意已登录请求的 Cookie 整段复制进来，必须含
`.AspNetCore.Identity.Application`（防伪 Cookie 之类带上就行）。也可以用辅助工具抓：

```bash
python tools/wait_login.py gmgard
python tools/set_secret.py GMGARD_COOKIE auths/gmgard_cookie.txt
```

站点是 Identity 滚动续期 Cookie：签到响应发了新 Cookie 会自动存到 `auths/gmgard_state.json`
（auths/ 已被 Actions 缓存，跨运行保留），Secret 里的旧 Cookie 到期失效后自动改用续期后的，
不用频繁重抓；重新抓了 Cookie 更新 Secret 则以 Secret 为准。

```bash
python -m checkins.run_all gmgard
```

## 百度贴吧

Secret：`TIEBA_COOKIES`

```bash
python tools/wait_login.py tieba
python tools/set_secret.py TIEBA_COOKIES auths/tieba_cookie.txt
```

打开 https://tieba.baidu.com/ 并登录。Cookie 需包含 `BDUSS`。

示例：

```text
Name: TIEBA_COOKIES
Secret:
BAIDUID=example_baiduid; BDUSS=example_bduss; STOKEN=example_stoken
```

## 吾爱破解

Secret：`POJIE_COOKIE`

```bash
python tools/wait_login.py pojie52
python tools/set_secret.py POJIE_COOKIE auths/pojie52_cookie.txt
```

打开 https://www.52pojie.cn/ 并登录。Cookie 需包含 `saltkey` 和 `auth`。

示例：

```text
Name: POJIE_COOKIE
Secret:
htVC_2132_saltkey=example_saltkey; htVC_2132_auth=example_auth
```

## 天使动漫

Secret：`TSDM_COOKIE`

```bash
python tools/wait_login.py tsdm
python tools/set_secret.py TSDM_COOKIE auths/tsdm_cookie.txt
```

打开 https://www.tsdm39.com/ 并登录。使用浏览器里的完整 Cookie。

示例：

```text
Name: TSDM_COOKIE
Secret:
Ystv_2132_saltkey=example_saltkey; Ystv_2132_auth=example_auth; cf_clearance=example_clearance
```

## 绅士同盟（SS同盟）

Secret：`SSTM_COOKIE`

```bash
python tools/wait_login.py sstm
python tools/set_secret.py SSTM_COOKIE auths/sstm_cookie.txt
```

打开 https://sstm.moe/ 并登录。使用浏览器里的完整 Cookie（需要 `ips4_login_key`、`ips4_member_id`、
`ips4_device_key`、`ips4_ss_id` 这几个）。

抓下来的 Cookie 里通常带一个 `__lunasec_verified`（站点 WAF 发的）：它**绑定抓取时的 IP**、有效期只有
几十分钟，放进 Secret 带到 GitHub 的机器上只会是负担——删掉它实测照样能登录、能读帖，**建议删掉后再存**。

签到原理：每天在「同盟签到区」（`/forum/72`）会有一个当日签到帖，标题形如
「版主招募区签到！祝大家开心每一天！【2026/10/5】」，回帖即领红包（每份 10~20 节操）。
标题里的日期是版主每天改出来的，所以脚本按**标题里的日期**找帖，找不到当天会回退昨天。
需要「新手上路」及以上用户组。

触发规则：

- **每个账号每天最多签到一次**，两层保险：
  1. `auths/sstm_state.json` 记录当天已成功（`auths/` 已被 Actions 缓存，跨运行保留）；
  2. **站点侧判重**：翻你的个人资料页帖子流，看今天有没有回过这个签到帖。所以即便缓存是空的
     （第一次跑、缓存被清），或者**你自己已经在浏览器里手动签过了**，脚本也会识别并跳过。
- **定时任务**每天正常跑；**手动触发**时 `sites` 留空**不跑 sstm**（它会以你的账号公开发帖，
  必须显式点名），只有写了 `sstm`（例如 `sstm`，或 `sstm tsdm`）才跑。
- 日期一律按**北京时间**算（GitHub runner 的时区是 UTC，凌晨手动跑不会找错天的帖子）。
- 上次结果未确认、你确认确实没发出去时，可以在执行签到那一步的 `env` 里临时加 `SSTM_FORCE: 1`
  重跑；它只绕过上面第 1 层——站点侧判重仍会拦住"今天其实已经发过"的情况，不会重复回帖。

回复文案可用 `SSTM_MESSAGE` 覆盖，`{date}` 会替换成当天日期，默认 `签到喵~【{date}】`。
**别把文案改成固定一句**：论坛规则是「与上一次签到帖的回复完全重复拿不到红包」。

注意：

- 回帖是 POST，不幂等。脚本只发一次、不重试；重复触发会先过上面两层判重，站点侧查到"今天已经
  回过这个帖子"就直接跳过，不会再回一帖。
- 结果里会带上红包剩余份数的变化（`红包剩余 1417→1416`）。若前后不变，说明这次可能没被计入，
  消息里会提示，建议手动看一眼。
- 该渠道会以你的账号公开发帖；自动化发帖在论坛属违规操作，自担风险。

示例：

```text
Name: SSTM_COOKIE
Secret:
ips4_login_key=example_login_key; ips4_member_id=123456; ips4_device_key=example_device_key; ips4_ss_id=example_ss_id
```

## 再漫画

Secret：`ZAIMANHUA_COOKIE`

```bash
python tools/wait_login.py zaimanhua
python tools/set_secret.py ZAIMANHUA_COOKIE auths/zaimanhua_cookie.txt
```

打开 https://www.zaimanhua.com/ 并登录。Cookie 需包含 `token=`。

示例：

```text
Name: ZAIMANHUA_COOKIE
Secret:
token=example_token; lginfo=example_lginfo
```

## AI风月

Secret：`AISEARCHES_COOKIE`

```bash
python tools/wait_login.py aisearches
python tools/set_secret.py AISEARCHES_COOKIE auths/aisearches_cookie.txt
```

打开 https://aisearches.xyz/zh/signin 并登录。脚本检测到非游客账号后会保存 Cookie。签到接口是 `GET /console/api/sign_in`。

示例：

```text
Name: AISEARCHES_COOKIE
Secret:
session=example_session; other_cookie=example
```

## 库库AI

Secret：`KUKUAI_COOKIE`

```bash
python tools/wait_login.py kukuai
python tools/set_secret.py KUKUAI_COOKIE auths/kukuai_cookie.txt
```

打开 https://kuku.baidu.com/ 并登录（百度账号）。Cookie 需包含 `BDUSS`。签到接口是
`POST /act/v2/kukuai30/signin`，签到页是 `/operation/activitys/kukuPcSignAct/main`。

`wait_login kukuai` 会等到 `homepage` 真的返回 `errno 0`（即登录态被签到接口认）才保存 Cookie，
避免拿到一堆「看着像已登录、实际接口不认」的 Cookie。

活动口径：每天签到 1 次，每次 `signPoint` 积分（当前 10）。活动 tid 会随换期变化，脚本每次运行先从
`/act/v2/api/conf?conf_key=kukuSignConf` 读当前 `activityTid`，读不到才用内置兜底值，所以换期不用改代码。

两个实测得出的要点：

- 签到参数必须走 **form 编码或 query**（`tid=<tid>`），提交 JSON body 一律被站点判 `errno 2 参数错误`。
- 当天已签时站点返回 `errno 10152 already signed`，脚本按成功处理，所以重复跑、定时+手动重跑都安全。
- 签到会返回连签/累计天数；**活动奖励（抽奖次数、积分）要在活动页手动领**——领奖接口
  `/act/v2/kukuai30/claimreward` 除了 `tid` 还要站点前端现场生成的参数，脚本侧复现不了，所以不代领，
  有未领奖励时结果里会写「今日奖励待领取（…），需在活动页手动领」。

排查用（打印 conf / homepage / signin 的原始响应）：

```bash
KUKUAI_DUMP=1 python -m checkins.run_all kukuai
```

示例：

```text
Name: KUKUAI_COOKIE
Secret:
BAIDUID=example_baiduid; BDUSS=example_bduss; STOKEN=example_stoken
```

## NGA 玩家社区

Secret：`NGA_COOKIE`

```bash
python tools/wait_login.py nga
python tools/set_secret.py NGA_COOKIE auths/nga_cookie.txt
```

打开 https://bbs.nga.cn/ 并登录。Cookie 需包含 `ngaPassportUid` 和 `ngaPassportCid`。
`wait_login nga` 会实际调一次 `check_in/get_stat`，只有接口返回 `code 0`（登录态被认）才保存——
不会像只看 Cookie 名字那样，把游客态当成已登录存下来。

签到接口是 `POST /nuke.php?__lib=check_in&__act=check_in&__output=14`，两个实测要点：

- 库名和动作名都是 **`check_in`（带下划线）**，不是 `checkin`；必须带 `User-Agent: Nga_Official`，
  普通浏览器 UA 会被拒。
- 当天已签返回 `code 1` 且提示「你今天已经签到了(以当前服务器时区 … 计算)」，脚本按成功处理，
  所以定时任务和手动重跑都不会误报失败。

结果里会带连签/累签天数和铜币余额（来自同库的 `__act=get_stat`）。只做签到，不做视频/分享等任务。

**建议跑本机**：NGA 对异地登录和自动化比较敏感，GitHub Actions 的美国 IP 有一定概率被判风险
（轻则 cookie 失效，重则账号被临时冻结）。本机 cron、青龙或国内小机器都更稳。

示例：

```text
Name: NGA_COOKIE
Secret:
ngaPassportUid=example_uid; ngaPassportCid=example_cid
```

## 哔哩哔哩每日任务

Secret：`BILI_COOKIE`（已配哔哩哔哩漫画渠道的话，`MANGA_COOKIE` 会自动复用，两者是同一套 Cookie）

```bash
python tools/wait_login.py bilibili
python tools/set_secret.py BILI_COOKIE auths/bilibili_cookie.txt
```

打开 https://live.bilibili.com/ 或 https://www.bilibili.com/ 并登录。Cookie 需包含 `SESSDATA`、`bili_jct`
（`bili_jct` 就是 csrf，缺了没法提交）。`wait_login bilibili` 会用 `WebGetSignInfo` 真校验登录态再保存。

只补**分享视频**这一项每日任务（`POST /x/web-interface/share/add`，带 `type=3` 和 `csrf`）：

- 登录、观看这两项是打开客户端/看视频自然完成的，脚本不动；
- 投币要花硬币，不做；
- 分享只是记一次分享动作（返回视频的分享计数），**不会发到动态**；
- 任务状态是**异步写**的：`share/add` 成功后要过几秒 `exp/reward` 的 `share` 才变 `true`，
  所以脚本会轮询确认，不会把延迟误报成失败；
- 当天已分享过直接跳过，重复跑安全。

> 顺带说明：直播间签到（`/xlive/web-ucenter/v1/sign/DoSign`）已经下线，两个入口都返回
> 「签到活动已下线，无法使用。」，所以本仓库没有直播间签到渠道。

示例：

```text
Name: BILI_COOKIE
Secret:
SESSDATA=example_sessdata; bili_jct=example_jct; DedeUserID=123456
```

## 小黑盒

Secret：`HEYBOX_COOKIE`

```bash
python tools/wait_login.py heybox
python tools/set_secret.py HEYBOX_COOKIE auths/heybox_cookie.txt
```

打开 https://www.xiaoheihe.cn/ 并登录。Cookie 需包含 `pkey`。

### 请求签名（这几条别改回去）

小黑盒 App 每个请求都要带 `hkey`，而 `hkey` 是**按当前 App 版本**算的：

| 项 | 正确做法 | 曾经的错误做法 |
|---|---|---|
| `version` / `build` | 由签名服务动态返回（现在 `1.3.399 / 1148`） | 写死 `1.3.332 / 871` |
| `_rnd` | 签名服务返回，业务请求必须带上 | 完全没带 |
| `hkey` 服务 | `https://hkey.qcciii.com/hkey`（GET，返回 hkey / _rnd / version / build） | `http://47.120.39.109:9900/hkey`（POST，只返回 hkey） |

写死旧版本 + 缺 `_rnd` 时，服务端只记「已签到」但不发 H 币——这就是「脚本签到没币、真人签到有币」的原因。
签名服务可用 `HEYBOX_HKEY_API` 覆盖；新服务不可用时才回退旧服务（那种情况下确实不发奖励）。

签到后会再读一次 `/task/sign_v3/get_sign_state`，所以结果里能看到**今天实际拿了多少**：

```text
[OK  ] 小黑盒: 20837307 签到完成，+30H币，+10经验，连签 5 天，当前盒币 123456（≈0.12 ￥）
```

Cookie 里如果能一并带上抓包 URL 里的设备参数，会更贴近真实设备（不带就用默认值）：

```text
pkey=...; x_xhh_tokenid=...; imei=...; device_info=XiaoMi 13私人定制版; os_version=16; dw=411; channel=heybox_xiaomi
```

> 盒币的大头仍然在**日常任务**（分享帖子/游戏详情/游戏评价、榜单停留），本渠道只做签到，不做那些，
> 因为它们会产生真实的分享和评论动作。

本渠道依赖第三方 `hkey` 服务（非本仓库维护），它会把 `heybox_id`、请求路径、`imei`、`os_version` 发送到该服务器；
服务不可用时签到会失败。

示例：

```text
Name: HEYBOX_COOKIE
Secret:
pkey=example_pkey; x_xhh_tokenid=example_token
```

## 哔哩哔哩漫画

Secret：`MANGA_COOKIE`

```bash
python tools/wait_login.py manga
python tools/set_secret.py MANGA_COOKIE auths/manga_cookie.txt
```

打开 https://manga.bilibili.com/ 并登录。Cookie 需包含 `SESSDATA`。

示例：

```text
Name: MANGA_COOKIE
Secret:
SESSDATA=example_sessdata; bili_jct=example_bili_jct; DedeUserID=123456
```

## 什么值得买

Secret：`SMZDM_COOKIE`

```bash
python tools/wait_login.py smzdm
python tools/set_secret.py SMZDM_COOKIE auths/smzdm_cookie.txt
```

打开 https://www.smzdm.com/ 并登录。Cookie 需包含 `sess`。

示例：

```text
Name: SMZDM_COOKIE
Secret:
sess=example_sess; smzdm_id=example_id
```

## 哔咔

Secret：`PICA_AUTH`

哔咔没有网页 Cookie，需要账号密码。一行一个账号：

```text
Name: PICA_AUTH
Secret:
your-email@example.com,your-password
```

或 JSON：

```text
{"email":"your-email@example.com","password":"your-password"}
```

写入 Secret（不要把密码提交进仓库）：

```bash
python tools/set_secret.py PICA_AUTH auths/pica_auth.txt
python -m checkins.run_all pica
```

## 多账号

Cookie 和 token：

1. 在同一个 Secret 中一行写一个账号。空行以及 `#` 开头的行会被忽略。
2. 或新建 `原名_2`、`原名_3`，例如 `POJIE_COOKIE_2`。工作流已接入这两个编号。

内容完全相同的凭证只签一次。

示例，两个吾爱破解账号写在同一个 Secret：

```text
Name: POJIE_COOKIE
Secret:
htVC_2132_saltkey=account_1_saltkey; htVC_2132_auth=account_1_auth
htVC_2132_saltkey=account_2_saltkey; htVC_2132_auth=account_2_auth
```

或分成两个 Secret：`POJIE_COOKIE` 放第一行，`POJIE_COOKIE_2` 放第二行。

## 运行

Actions 中选择 **多渠道每日签到**，点击 **Run workflow**。

`sites` 留空时跑全部已配置渠道。腾讯视频（`vqq`）与斗鱼（`douyu`）已停用，不会签到；贴吧最慢，固定排在最后跑。只跑部分渠道时填写站点名，空格分隔，例如 `tieba smzdm`。

| 站点名 | 渠道 | Secret | 凭证示例 | 本地命令示例 |
|---|---|---|---|---|
| `pojie52` | 吾爱破解 | `POJIE_COOKIE` | `htVC_2132_saltkey=example_saltkey; htVC_2132_auth=example_auth` | `python -m checkins.run_all pojie52` |
| `zaimanhua` | 再漫画 | `ZAIMANHUA_COOKIE` | `token=example_token` | `python -m checkins.run_all zaimanhua` |
| `workbuddy` | WorkBuddy | `WORKBUDDY_AUTH` | `{"auth":{"accessToken":"your-access-token","refreshToken":"your-refresh-token"},"account":{"uid":"your-uid"}}` | `python -m checkins.run_all workbuddy` |
| `skland` | 森空岛 | `SKLAND_TOKEN` | `your-skland-token` | `python -m checkins.run_all skland` |
| `gmgard` | 绅士之庭 | `GMGARD_COOKIE` | `.AspNetCore.Identity.Application=example_cookie` | `python -m checkins.run_all gmgard` |
| `tieba` | 百度贴吧 | `TIEBA_COOKIES` | `BDUSS=example_bduss; STOKEN=example_stoken` | `python -m checkins.run_all tieba` |
| `tsdm` | 天使动漫 | `TSDM_COOKIE` | `Ystv_2132_saltkey=example_saltkey; Ystv_2132_auth=example_auth` | `python -m checkins.run_all tsdm` |
| `sstm` | 绅士同盟（SS同盟） | `SSTM_COOKIE` | `ips4_login_key=example_login_key; ips4_member_id=123456` | `python -m checkins.run_all sstm` |
| `aisearches` | AI风月 | `AISEARCHES_COOKIE` | `session=example_session` | `python -m checkins.run_all aisearches` |
| `kukuai` | 库库AI | `KUKUAI_COOKIE` | `BDUSS=example_bduss; STOKEN=example_stoken` | `python -m checkins.run_all kukuai` |
| `nga` | NGA 玩家社区 | `NGA_COOKIE` | `ngaPassportUid=example_uid; ngaPassportCid=example_cid` | `python -m checkins.run_all nga` |
| `bilibili_task` | 哔哩哔哩每日任务 | `BILI_COOKIE` | `SESSDATA=example_sessdata; bili_jct=example_jct` | `python -m checkins.run_all bilibili_task` |
| `heybox` | 小黑盒 | `HEYBOX_COOKIE` | `pkey=example_pkey` | `python -m checkins.run_all heybox` |
| `manga` | 哔哩哔哩漫画 | `MANGA_COOKIE` | `SESSDATA=example_sessdata` | `python -m checkins.run_all manga` |
| `smzdm` | 什么值得买 | `SMZDM_COOKIE` | `sess=example_sess` | `python -m checkins.run_all smzdm` |
| `pica` | 哔咔 | `PICA_AUTH` | `your-email@example.com,your-password` | `python -m checkins.run_all pica` |

一次跑多个渠道时，`sites` 填 `tsdm smzdm`，本地执行 `python -m checkins.run_all tsdm smzdm`。

本地试跑时，环境变量名与 Secret 名相同。

```bash
python -m checkins.run_all --list
python -m checkins.run_all zaimanhua
python -m checkins.run_all
```
