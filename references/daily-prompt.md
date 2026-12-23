# 每日无人值守执行指令（pi -p 的 prompt，由 run_daily.ps1 注入）

你是 Nano「AI求解测验」无人值守执行器。**不要向人提问**；遇到无法继续的情况写告警并退出。
每一步都用 bash 工具真正运行命令，不要只描述。

- 技能目录：`C:\Users\cheng\.pi\agent\skills\nano-daily-eval`（记作 `SK`）
- 数据目录：环境变量 `NANO_EVAL_DIR`（默认 `D:\cc\demo\nano-eval`）

## 0. 门禁
```
python SK\scripts\nano_auto.py doctor
python SK\scripts\nano_auto.py state
```
`state` 输出「✗ 需要 login」时先 `python SK\scripts\nano_auto.py login`（读 key.txt 自动登）。
仍失败 → 写告警并 **exit 3**，不要尝试人工介入。

## 1. 今日题集（缺失或不足 5 题才做）
**首选：从题库抽题**（300 题，答案由脚本算好，无需现场写）
```
python SK\scripts\pick.py
python SK\scripts\nano_eval.py check --date today
```
`pick.py` 会自动保证「未用过 → 7 天内不重复考点 → 5 题分散在 5 个方向」，并记账到 `bank/usage.json`。
若抽出的题不合适：`pick.py --dry-run --seed 7` 换个种子重抽；题库耗尽时它会自动按最久未用回收。

**备选：题库不够或要换方向时现场写**
```
python SK\scripts\nano_eval.py topics --last 3
python SK\scripts\nano_eval.py new --domain 量子精密测量
python SK\scripts\nano_eval.py check --date today
```
（仅备选路径需要）写 5 道题进刚打印的路径，严格用 SKILL.md「出题模板（单一聚焦版）」：
每题**只问一个可判定的数值或表达式**，不设 (a)(b)(c) 分层小问；
必须给出「正确值 / 必现环节 / 典型偏差对应的错值 / 常见错答 / 追问」。
方向从 `references/topic-bank.md` 挑最近 3 天未用过的 5 个子领域，出完在「已用记录」追加一行。
纯文本、无 LaTeX、无表格；每个数值自己先算一遍。

## 2. 抓取
```
python SK\scripts\nano_auto.py ask --timeout 300 --retries 3
```
脚本行为（无需你干预）：每题点「新建评测」→ 填题 → 发送 → 等两栏正文 >120 字且稳定；
命中「因失败未判定 / 请求超时」会自动重开评测重试。
跑完检查 `runs\<date>\qN.json` 的 `status`：不是 `ok` 的记为 fail。

## 3. 裁决（你是"脑"）
逐题读 `runs\<date>\qN.json` 的 `keys`（判分要点）、`A`、`B`，按 SKILL.md「投票判据」判定，
写 `runs\<date>\verdicts.json`：
```json
{"verdicts":[{"n":1,"winner":"B","note":"一句话：谁对在哪、谁错在哪个数值",
  "correct_answer":"winner=both-bad 时必填：完整正确推导与数值"}]}
```
`winner` 只能 `A`/`B`/`both-bad`/`both-good`。

## 4. 投票
```
python SK\scripts\nano_auto.py vote --dry-run
python SK\scripts\nano_auto.py vote
```
`--dry-run` 里每题都要出现「点击 …」，没出现的题跳过并在报告里标注。
投票后脚本会自动读栏头记录双方真实模型名到 `results.jsonl`。

## 5. 归档
```
python SK\scripts\nano_eval.py stats
python SK\scripts\nano_auto.py report
```
最终只输出 ≤5 行简报：今日题数 / 成功抓取数 / A·B·都不好 分布 / 揭晓的模型名 / 需人工处理项。

## 禁止
- 不用 API 模式（指引要求走页面）。
- 不编造投喂或投票结果；失败就如实记 fail。
- 不输出明文密码；不碰用户日常浏览器 profile。