---
name: nano-daily-eval
description: 全自动完成 Nano「AI求解测验」每日打卡（zero2x 平台，每人每天≥5次有效对话）：自动登录、自动出题、自动投喂双盲模型、抓取两份回答、按判分要点裁决、自动投票并揭晓模型、归档统计，可注册 Windows 计划任务每天无人值守运行。触发词：Nano 打卡、AI求解测验、今日题目、出5道题、零人工、无人值守、自动测评、zone2x、021科学基础模型、评测题、自动投票。
---

# Nano「AI求解测验」每日自动打卡（无人值守）

目标：**人不用参与**。每天定时自动开浏览器→登录→出题→投喂→抓两份回答→裁决→投票→归档。

- 平台：https://nano-beta.zero2x.org.cn/ →「AI求解测验」（实际路由 `/model-evaluation`）
- 凭据：`$NANO_EVAL_DIR/key.txt`（账号/密码两行，密码登录）
- 数据：`$NANO_EVAL_DIR`，默认 `~/.nano-eval`

## 平台实测结构（改版时按此重校准）

| 环节 | 事实 |
|---|---|
| 登录 | SSO `auth-cn.zero2x.org`，点「密码登录」→ `请输入邮箱地址或手机号` + `请输入密码` →「登录」 |
| 入口 | 门户首页点「AI求解测验」→ `/model-evaluation` |
| 新题 | 点左侧「新建评测」→ `textarea[placeholder="请输入你想评测的问题"]` → 右侧 rounded-full 发送按钮（或 Enter） |
| 双栏 | `div` 类含 `flex gap-5 mb-2`，**两个子节点 = 模型 A（左）/ B（右）**，`innerText` 保留公式顺序 |
| 投票 | 回答完成后出现 4 个按钮：`A 更好` / `都好` / `都不好` / `B 更好`（y≈794） |
| 失败 | 出现「本轮结果：因失败未判定 该轮因模型请求失败，未进行投票与判断」/「请求超时，请检查网络后重试。」⇒ **直接点「新建评测」重问** |
| 揭晓 | 投票后栏头第一行变成真实模型名（如 `deepseek-v4.1-for-viberesearch-OpenAI`、`nanhu-021-236b-reason_online`） |
| 历史 | 侧栏每轮一条「评测任务 MM-DD HH:MM:SS」，用它在投票阶段回访；题面在双栏容器的 `previousElementSibling`（用户气泡） |

## 命令（脚本目录相对本 skill）

```bash
python scripts/nano_auto.py doctor          # 自检：profile/凭据/题集/playwright
python scripts/nano_auto.py login           # 读 key.txt 自动登录（--manual 才人工）
python scripts/nano_auto.py state           # 登录态 + 输入框 + 侧栏数量
python scripts/nano_auto.py scan          # 先扫描历史任务：建账本 + 复用已答完的（不新提问）
python scripts/nano_auto.py ask --only 1,2  # 投喂并抓取（只对无可用任务/平台明确失败的题提问）
python scripts/nano_auto.py judge         # 用 key.txt 里的模型 API 写 verdicts.json（无需 pi/人工）
python scripts/nano_auto.py vote --dry-run  # 先演练，确认能定位按钮
python scripts/nano_auto.py vote            # 真投票并揭晓模型
python scripts/nano_auto.py report          # 生成 runs/<date>/REPORT.md

python scripts/pick.py                    # 从 300 题题库抽 5 题 → 写今日题集 + 记账（首选）
python scripts/pick.py --dry-run           # 只看抽到哪些题（可换 --seed 重抽）
python scripts/bank/build.py               # 改过 arch_*.py 后重新汇编题库

python scripts/nano_eval.py topics --last 3 # 最近出过的考点（防重复）
python scripts/nano_eval.py new --domain 量子精密测量
python scripts/nano_eval.py check --date today
python scripts/nano_eval.py stats
```

## 无人值守主流程（每次运行）

1. **门禁**：`doctor` + `state`。登录失效则用 `key.txt` 自动重登；仍失败 → 写 `NEED_ATTENTION.txt` + 桌面消息，退出码 3。
2. **取题**（若今日题集缺失/不足 5 题）：
   - **首选**：`python scripts/pick.py` —— 从 300 题题库抽取，自动满足「未用过 → 7 天内不重复考点 → 5 题分散在 5 个方向」，
     直接写出今日 daily md 并记账。抽完看一眼输出是否合适（不合适就 `--dry-run --seed N` 重抽）。
   - **备选**（题库耗尽 / 要换方向）：`nano_eval.py new` 后按 `references/question-design.md` 现场写 5 题；
     方向从 `references/topic-bank.md` 挑最近 3 天未用过的。**新题默认用「单一聚焦版」**（每题只问一个可判定的数值，不设分层小问）——见下方模板。
3. **抓取**（两条铁律：**先复用，后提问**；**平台没明确失败前绝不重复提问**）：
   - `nano_auto.py scan`：遍历侧栏历史任务，按题面匹配回题号，优先级 `ok > generating > fail`，
     已答完的**直接复用**存档（`source=scan`）——这一步不产生任何新提问。
   - `nano_auto.py ask --timeout 600 --retries 1 --cooldown 90`：对每题先查 `runs/<date>/asks.jsonl` 账本，
     有在途任务就**贴上去等**（`generating` → 继续等，绝不新提问）；只有「该题无在途任务」或
     「平台明确判失败」才点「新建评测」提问。
   - 完成判据：两栏正文都 >120 字且字数连续 5 次采样不变。
   - 平台明确失败（`因失败未判定 / 请求超时 / 模型服务暂时出现问题`）→ 冷却 90s 后最多重试 1 次；
     仍失败记 `status=fail`（指引要求标注失败）。
   - 等待到期但两栏仍无结论（典型：一栏答完、另一栏卡在「正在生成…」）→ 记 `status=pending`
     **不重问**，留给下次 `scan` 复核（这类任务往往后来自己出结果了）。
   - **自动补缺模式**（`run_daily.ps1` 走的就是这条；手动加 `--retry-pending`）：
     等待到期仍不成 → 把该任务在 `asks.jsonl` 记 `phase=dead`（不再复用），冷却 `--cooldown` 秒后
     **新开评测重提该题**；对 `fail`/`stalled`/`timeout` 都允许这样补。
     外层 `run_daily.ps1` 会把 抓取→裁决→投票→对账 循环 `-MaxRounds` 轮，直到 5 题全绿
     （轮数上限 4 / 轮间冷却 120s / 总时长 120min，均可参数覆盖）。
   - 还有一种「答完但没法投」：任务被平台判成 `本轮结果：因失败未判定`，投票按钮永远不出现。
     `vote --retry-pending` 会识别它（无投票按钮 + 页面明确失败），把该任务记 `dead`、
     `qN.json` 的 `status` 置为 `dead`、`state.captured=dead`，于是下一轮 `ask --retry-pending`
     会跳过复用、直接新开评测重提该题（而不是无意义地反复点投票）。
   - **平台侧栏条目有两种形态**（2026-12-29 起改版）：旧版 `任务 MM-DD HH:MM:SS`；新版显示
     **题目标题**（跑马灯，DOM 里标题重复两份，且 hover/选中时位移动画）。
     因此：`JS_SIDEBAR` 两种都认并去掉重复标题；点条目改用 `click_sidebar_label()`
     取外框坐标鼠标直点（Playwright 默认 click 会因“元素不稳定”等到超时）；
     `vote` 里旧标签点不到时按题面 `recover_label_by_question()` 重新定位并回填。
   - **任务标签别在刚发完题时抢读**：提交后侧栏新条目先是 `创建中…`，几秒后才变成
     `任务 MM-DD HH:MM:SS`。所以 `ask` 改成轮询等标签（`find_new_label`，最多 ~16s），
     抓完答案若仍为空则按题面回填（`recover_label_by_question`）；`vote` 遇到空标签也会先按题面
     在侧栏匹配回填再投；`scan` 会把「已 ok 但缺 label」的题补全。三者兜底，避免出现
     「抓到了却不知道投哪条任务」。
4. **裁决**：`nano_auto.py judge` —— 读 `key.txt` 的「模型调用」段（url/key/model），把 `qN.json` 的
   `question`/`keys`/`A`/`B` 发给模型，产出 `verdicts.json`（OpenAI 兼容接口，含 429 退避与截断重试）。
   **不需要 pi**；`references/daily-prompt.md` 仅作为「让 pi 代跑」的可选路径保留。
5. **投票**：`vote --dry-run` 通过后 `vote`；投票后自动读栏头记录双方模型名。
6. **归档**：`nano_eval.py stats` + `nano_auto.py report`，输出 ≤5 行简报。

## 凭据文件（key.txt）

`$NANO_EVAL_DIR/key.txt` 两段，脚本自动读取，不在代码里写死：

```
nano账号密码登录
账号：...　密码：...              # 站点自动登录（zero2x），供 ask/vote 用
模型调用
url：http://.../maas/v1           # 裁决用，OpenAI 兼容；可用 NANO_LLM_URL/KEY/MODEL 覆盖
key：sk-...
model：DeepSeek-V4.1-Flash
```

- 裁决调 `POST {url}/chat/completions`，`temperature=0`，只取 `choices[0].message.content`。
- 429（model_concurrency）与超时按 6/12/18…s 退避重试；`finish_reason=length` 时 `max_tokens` 自动加倍重试
  —— reasoning 模型的 reasoning_tokens 也计入 completion_tokens，预算给小了会把正文 JSON 截断。
- 输出要求纯 JSON：`{"winner":"A|B|both-good|both-bad","note":...,"correct_answer":...}`；
  解析容忍代码围栏与截断（字段级正则抢救）。

## 题库（300 题）

- 位置：`$NANO_EVAL_DIR/bank/`：`bank.json`（结构化）、`bank.md`（人读）、`usage.json`（使用记录）。
- 规模：25 类考点 × 12 组参数 = 300 题；5 个方向各 60 题（时间频率 / 原子干涉 / 量子光学 / 自旋传感 / 估计理论）。
- **答案由脚本计算**：公式写在 `scripts/bank/arch_*.py`，改参数即得新题，不存在手写数字出错；改完跑 `scripts/bank/build.py` 重新汇编。
- 抽题：优先未用过 → 7 天内不重复考点 → 5 题尽量落在 5 个方向 → 用尽后按最久未用回收（`--gap` 可调天数）。
- 加考点：在 `arch_*.py` 写一个函数 + 12 组参数，注册进 `ARCHS_*` 列表，跑 `build.py`。

## 出题模板（单一聚焦版，实测最好判分）

每题只考**一个**数值/结论，回答通常 1 分钟内可验算：

```markdown
## 题 N｜<子领域>：<一个明确的可测量>

**题目（可直接粘贴到 Nano）**

> <一段场景 + 全部参数（含单位）>。<一个明确的提问，要求给出数值/表达式>。

**判分要点**

- 正确值：<数值 + 量级>
- 必现环节：<必写的公式链>
- 典型偏差：<漏 2π / 漏 √2 / 单位量级错 分别得到什么错值>

**常见错答**

- <错误 1 + 对应错值>
- <错误 2>

**追问**

- <第二问：换条件后的标度结论>
- <第三问：极限或权衡>
```

硬门槛：①唯一可判定数值 ②必须用上全部给定参数 ③埋 ≥2 个可识别的错值 ④纯文本无 LaTeX ⑤自己先算一遍。

## 投票判据

- 关键数值/标度结论错 ⇒ 判负（行文漂亮不算）。
- 双方都对、一方更精确或给出额外中间量（如绝对频差、参数敏感度）⇒ 投更完整的一方。
- 双方都错/都含糊 ⇒ 投「都不好」，并把 `correct_answer` 写进 `verdicts.json`（该字段会在弹窗里自动填入）。
- 只在回答明显等价时投「都好」。

## 注册每日定时（一次性）

```powershell
powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -At "09:00"
# 无头（锁屏也能跑）：加 -Headless
# 删除：schtasks /Delete /TN NanoDailyEval /F
```

`run_daily.ps1` 做三件事：登录门禁 → `pi -p` 驱动 agent 跑完整流程（prompt 见 `references/daily-prompt.md`）→ 统计归档。

## 故障手册

| 症状 | 处理 |
|---|---|
| `Chrome 启动失败 exit 21` | 上次任务被杀留下僵尸进程；`launch()` 已内置 `kill_stale()` 自动清理 profile 锁 |
| 找不到输入框 | 页面默认打开历史任务；`goto_eval()` 会自动点「新建评测」 |
| `本轮结果：因失败未判定` | 平台明确失败 → 冷却 90s 后最多重试 1 次（`--retries 1`） |
| 一栏答完、另一栏「正在生成…」 | 记 `pending` 不重问；稍后 `scan` 复核（**曾出现 300s 超时误判，实际它随后就答完了**） |
| 侧栏出现大量重复任务 | 说明违反铁律：没先 `scan`/查账本。先 `scan` 复用，再决定是否提问 |
| 两栏被识别成一份 | `suspicious` 标记；不要投票，记 fail |
| 页面改版 | `discover` 打印 pane/vote/composer 定位结果，据表头「平台实测结构」重校准 JS_PANES / JS_VOTE_BTNS |
| 登录过期 | `key.txt` 自动重登；若站点改版或需要短信 → `login --manual`（唯一需要人的环节） |

## 安全与合规

- 凭据只从 `key.txt` 读，输出一律掩码，任何日志/截图中不得出现明文密码。
- 只用本 skill 专用 profile（`$NANO_EVAL_DIR/chrome-profile`），不碰用户日常浏览器。
- 严格走页面（指引禁止 API 模式）；不伪造投喂/投票结果，失败就记 fail。