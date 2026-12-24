# nano-daily-eval

> 每日自动完成 Nano「AI求解测验」打卡的 Pi 技能（Skill）。
> 纯脚本流水线：**抽题 → 投喂抓取 → 模型裁决 → 自动投票 → 对账门禁**，不依赖任何交互式 AI 会话。

面向场景：企业内部「全员 AI 应用测评」类平台，要求每人每天提交 ≥N 次有效对话、
对比两款匿名模型并投票。本项目把这件重复劳动完全自动化，并把「出题质量」和「可审计性」当作硬要求。

---

## 它做什么

```
              ┌─ pick.py     从 300 题题库抽 5 题（去重 + 7 天不重复考点 + 方向分散）
              │
计划任务 08:0x ─┼─ nano_auto.py login     key.txt 自动登录（cookie 持久化在独立 Chrome profile）
（随机时刻）    │
              ├─ nano_auto.py ask       点「新建」→ 填题 → 等两栏答完 → 抓 A/B 原文
              │
              ├─ nano_auto.py judge     调模型 API 对照判分要点裁决 → verdicts.json
              │
              ├─ nano_auto.py vote      按「待办」投票（不是按输入文件），并校验回执
              │
              └─ nano_auto.py status    对账门禁：答完未投票 / 抓取失败 / 题数不足 → 非零退出
                                          │
                                          └─ 门禁未过 → 自动补缺轮（ask --retry-pending → judge → vote → status）
                                             直到题集要求的 5 题全绿，或轮数/时长预算用尽
```

**自动补缺（必须答完 5 题）**：`run_daily.ps1` 把 抓取→裁决→投票→对账 包在循环里
（默认 `-MaxRounds 4 -RoundGapSec 120 -DeadlineMin 120`）。某一轮对账非零就等冷却后再来一轮：
已答完并投过票的题自动跳过，只补缺的（`ask --retry-pending` 会把失败/超时/停滞的旧任务在
`asks.jsonl` 里标成 `dead`，冷却后新开评测重提该题）。全部答完并投票才算 `ALL GREEN`。

失败即告警：写 `NEED_ATTENTION.txt` + Windows 桌面消息，并以非零码退出，**绝不"跑完算成功"**。

---

## 核心设计（踩过的坑都在这里）

| 设计 | 解决的真实问题 |
|---|---|
| **唯一状态账本** `runs/<date>/state.json` | 从 `qN.json / verdicts.json / results.jsonl` 幂等重建；杜绝"题后来才答完，却没人再管它" |
| **`vote` 遍历待办，而非 `verdicts.json`** | 曾因 verdicts 是早期快照，导致已答完的题永远不投票 |
| **投票回执校验** | 点完再查：按钮消失 **或** 栏头揭晓模型名，二者其一才算成功 |
| **`status` 非零门禁** | `7` 有题未投票 / `8` 抓取失败 / `9` 题数不足；计划任务据此判定失败 |
| **日报只认 `results.jsonl`** | 曾用 verdicts 渲染日报，出现"看着完成、实际没投"的假绿 |
| **`stalled` 需排除"仍在生成"** | 推理模型单侧可能要 5–12 分钟，盲目判定会把任务白白记为失败 |
| **新评测配额** `--max-new-tasks` | 防止一次失败触发连环重开，烧光平台配额 |
| **运行时 DOM 标记**（`data-nano=*`） | 不硬编码 class；平台把「新建评测」改成「新建」时仍能工作 |

---

## 题库：300 题，答案由脚本计算

- 5 个方向 × 各 60 题：**时间频率 / 原子干涉 / 量子光学 / 自旋传感 / 估计理论**
- 25 类考点 × 12 组参数；`scripts/bank/arch_*.py` 里写的是**公式**，`build.py` 汇编成 `bank.json`
- 每题只有**一个**求解目标（禁止 (a)(b)(c)(d) 分层小问），附判分要点、常见错答、追问
- 抽题规则：未用过 → 7 天内不重复考点 → 5 题落在 5 个方向 → 用尽后 LRU 回收

```bash
python scripts/bank/build.py       # 汇编题库 → $NANO_EVAL_DIR/bank/bank.json
python scripts/pick.py             # 抽今日 5 题 → daily/<date>_*.md
python scripts/pick.py --dry-run --seed 7   # 只预览
```

---

## 快速开始

```bash
# 1) 依赖
pip install playwright && python -m playwright install chrome

# 2) 凭据（脚本自动读取，永不入库）
cp key.txt.example key.txt && vi key.txt

# 3) 环境
export NANO_EVAL_DIR="$HOME/.nano-eval"     # Windows: $env:NANO_EVAL_DIR="D:\nano-eval"

# 4) 自检 + 试跑
python scripts/nano_auto.py doctor
python scripts/bank/build.py
python scripts/pick.py
python scripts/nano_auto.py ask --only 1
python scripts/nano_auto.py judge --only 1 --dry-run
python scripts/nano_auto.py status
```

注册每日随机时刻（8:00 起随机 ≤15 分，脚本再抖 0–5 分 ⇒ 落在 08:00–08:20）：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/register_task.ps1            # 默认 08:00 + 随机
powershell -ExecutionPolicy Bypass -File scripts/register_task.ps1 -Verify    # 查看 RandomDelay / 下次运行
powershell -ExecutionPolicy Bypass -File scripts/register_task.ps1 -Delete
```

---

## 目录

```
SKILL.md                          # Pi 技能主指令（平台结构、流程、判分口径）
README.md
key.txt.example                   # 凭据模板
references/
  question-design.md              # 单一聚焦出题模板 + 7 条硬性门槛 + 反例
  single-focus-examples.md        # 5 道标准样例
  topic-bank.md                   # 35 个子领域（防重复）
  daily-prompt.md                 # 可选：让 pi 代跑时的指令
scripts/
  nano_auto.py                    # 登录/抓取/裁决/投票/对账（主引擎）
  nano_eval.py                    # 题集校验、历史、统计
  pick.py                         # 题库抽题
  bank/{common,arch_a,arch_b,arch_c,build}.py
  run_daily.ps1                   # 每日编排（pick→ask→judge→vote→status）
  register_task.ps1               # 注册计划任务（XML + RandomDelay）
```

数据目录（`$NANO_EVAL_DIR`）与代码分离：`daily/ runs/ shots/ logs/ bank/ chrome-profile/ key.txt`。

---

## 安全

- `key.txt`、`chrome-profile/`、`results.jsonl` 等全部在 `.gitignore` 中，不入库。
- 裁决与登录均只走内网/站点，不做任何外部上报。
- 平台规则要求「不使用 API 模式」出题——本项目提问/投票走页面，`judge` 仅用于**对两份回答做本地判定**，不参与答题。

## License

MIT
