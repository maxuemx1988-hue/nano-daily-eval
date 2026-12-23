#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从题库抽 5 道题，写成 nano_eval 能解析的 daily md。

用法：
  python pick.py                      # 今天，5 题，写入 daily/YYYY-MM-DD_量子精密测量.md
  python pick.py --n 5 --date 2026-12-23
  python pick.py --dry-run            # 只显示将抽到哪些题，不写文件、不记账
  python pick.py --reset              # 清空使用记录

抽题规则
  1) 只用未用过的题；题库用完则按最久未用（LRU）回收。
  2) 同一考点（arch）在最近 --gap 天内不重复出现。
  3) 尽量覆盖不同 domain（5 题尽量落在 5 个方向）。
  4) 结果记账到 bank/usage.json，可追溯哪天用了哪道。
"""
from __future__ import annotations
import argparse, datetime as dt, json, os, pathlib, random, sys

sys.stdout.reconfigure(encoding="utf-8")  # type: ignore


def root() -> pathlib.Path:
    p = os.environ.get("NANO_EVAL_DIR")
    return pathlib.Path(p).expanduser() if p else pathlib.Path.home() / ".nano-eval"


def load_bank() -> list[dict]:
    fp = root() / "bank" / "bank.json"
    if not fp.exists():
        sys.exit(f"题库不存在：{fp}\n先运行 scripts/bank/build.py")
    return json.loads(fp.read_text(encoding="utf-8"))


def load_usage() -> dict:
    fp = root() / "bank" / "usage.json"
    if fp.exists():
        return json.loads(fp.read_text(encoding="utf-8"))
    return {"used": {}, "history": []}


def save_usage(u: dict) -> None:
    fp = root() / "bank" / "usage.json"
    fp.parent.mkdir(parents=True, exist_ok=True)
    fp.write_text(json.dumps(u, ensure_ascii=False, indent=1), encoding="utf-8")


def pick(bank: list[dict], usage: dict, n: int, date: str, gap_days: int, seed: int | None = None):
    rng = random.Random(seed if seed is not None else date)
    used = usage.get("used", {})
    d0 = dt.date.fromisoformat(date)
    # 近期出现过的 arch
    recent = set()
    for qid, info in used.items():
        try:
            d = dt.date.fromisoformat(info["date"])
        except Exception:
            continue
        if (d0 - d).days < gap_days:
            recent.add(info["arch"])

    fresh = [r for r in bank if r["id"] not in used]
    pool_ok = [r for r in fresh if r["arch"] not in recent]
    if len(pool_ok) < n:                      # 放宽：允许近期考点，但优先未用过
        pool_ok = fresh + [r for r in pool_ok if r not in fresh]
    if len(pool_ok) < n:                      # 再用完 → LRU 回收
        by_date = sorted(bank, key=lambda r: used.get(r["id"], {}).get("date", "0000"))
        pool_ok += [r for r in by_date if r not in pool_ok]

    chosen, doms = [], set()
    # 第一轮：每个 domain 先取 1 道，保证方向分散
    for r in rng.sample(pool_ok, len(pool_ok)):
        if len(chosen) >= n:
            break
        if r["domain"] not in doms:
            chosen.append(r); doms.add(r["domain"])
    # 第二轮：补满，再允许同 domain
    for r in rng.sample(pool_ok, len(pool_ok)):
        if len(chosen) >= n:
            break
        if r not in chosen:
            chosen.append(r)
    return chosen[:n]


def to_md(qs: list[dict], date: str) -> str:
    head = (f"# Nano「AI求解测验」每日题集 — {date}\n\n"
            f"- 方向：量子精密测量\n- 题数：{len(qs)}（每人每天需 ≥5 次有效对话）\n"
            f"- 平台：https://nano-beta.zero2x.org.cn/\n"
            f"- 来源：题库 bank.json（单一聚焦版，一题一目标）\n\n"
            f"> 每题只问一个目标；每题单独开一次对话粘贴「题目」块；\n"
            f"> 两模型作答后按「判分要点」投票；\n"
            f"> 投票后记 `python scripts/nano_eval.py log --q N --winner A|B|both-bad`。\n\n")
    body = []
    for i, r in enumerate(qs, 1):
        body += [
            f"## 题 {i}｜{r['topic']}",
            "", "**题目（可直接粘贴到 Nano）**", "",
            f"> {r['question']}", "",
            "**判分要点**", "",
            f"- 正确值：{r['answer']}",
            f"- 必现环节：{r['chain']}",
            f"- 典型偏差：{r['traps']}", "",
            "**常见错答（投票依据）**", "",
            *[f"- {w}" for w in r["wrong"]], "",
            "**追问（第二轮）**", "",
            *[f"- {f}" for f in r["followups"]], "",
            f"<!-- bank-id: {r['id']} | arch: {r['arch']} | {r['domain']} -->", "",
        ]
    return head + "\n".join(body)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--date", default="today")
    ap.add_argument("--domain-name", default="量子精密测量")
    ap.add_argument("--gap", type=int, default=7, help="同一考点多少天内不重复")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()

    if a.reset:
        save_usage({"used": {}, "history": []})
        print("使用记录已清空"); return

    date = dt.date.today().isoformat() if a.date == "today" else a.date
    bank, usage = load_bank(), load_usage()
    qs = pick(bank, usage, a.n, date, a.gap, a.seed)

    for i, r in enumerate(qs, 1):
        print(f"{i}. [{r['id']}] {r['domain']:<6} {r['topic']}")
        print(f"   答案：{r['answer']}")
    if a.dry_run:
        return

    daily = root() / "daily"
    daily.mkdir(parents=True, exist_ok=True)
    fp = daily / f"{date}_{a.domain_name}.md"
    fp.write_text(to_md(qs, date), encoding="utf-8")

    u = usage
    for r in qs:
        u["used"][r["id"]] = {"date": date, "arch": r["arch"], "topic": r["topic"]}
    u.setdefault("history", []).append({"date": date, "ids": [r["id"] for r in qs]})
    save_usage(u)

    left = len(bank) - len(u["used"])
    print(f"\n写入：{fp}")
    print(f"题库剩余未用：{left} / {len(bank)}")


if __name__ == "__main__":
    main()
