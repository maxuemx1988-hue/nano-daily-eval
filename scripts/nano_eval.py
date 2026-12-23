#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Nano「AI求解测验」每日打卡辅助脚本。

子命令：
  open    在新浏览器窗口打开平台
  new     创建今日题集文件（daily/YYYY-MM-DD_<domain>.md）
  topics  列出历史出过的题目（默认最近 3 天 + 全部方向）
  check   校验题集文件：题数 >= 5，每题含判分要点
  log     记录一次投票结果到 results.jsonl
  stats   汇总生成 STATS.md
  guide   打印《021科学基础模型工作指引》docx 全文
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import pathlib
import re
import subprocess
import sys
import zipfile

URL = "https://nano-beta.zero2x.org.cn/"
DEFAULT_GUIDE = r"D:\cc\demo\021科学基础模型工作指引20261222.docx"

TEMPLATE = """# Nano「AI求解测验」每日题集 — {date}

- 方向：{domain}
- 题数：{n}（每人每天需 ≥5 次有效对话）
- 平台：{url}

> 每题单独开一次对话粘贴「题目」块；两模型作答后按「判分要点」投票；
> 投票后记 `python scripts/nano_eval.py log --q N --winner A|B|both-bad`。

"""

BLOCK = """## 题 {i}｜{title}

**题目（可直接粘贴到 Nano）**

> {question}

**判分要点**

{keys}

**常见错答（投票依据）**

{wrong}

**追问（第二轮）**

{follow}

"""


def out(msg: str = "") -> None:
    print(msg)


def data_dir() -> pathlib.Path:
    p = os.environ.get("NANO_EVAL_DIR")
    d = pathlib.Path(p).expanduser() if p else pathlib.Path.home() / ".nano-eval"
    (d / "daily").mkdir(parents=True, exist_ok=True)
    return d


def slug(s: str) -> str:
    s = re.sub(r"[\s/\\:*?\"<>|]+", "-", s.strip())
    return s or "general"


def today(s: str | None) -> str:
    if not s or s == "today":
        return dt.date.today().isoformat()
    return s


# ---------------------------------------------------------------- open


def cmd_open(a) -> None:
    out(f"打开：{a.url}")
    try:
        if sys.platform.startswith("win"):
            if a.browser:
                subprocess.Popen(["cmd", "/c", "start", "", a.browser, a.url])
            else:
                os.startfile(a.url)  # noqa: S606 - 默认浏览器
        elif sys.platform == "darwin":
            subprocess.Popen(["open", a.url])
        else:
            subprocess.Popen(["xdg-open", a.url])
        out("已在新窗口尝试打开（未登录请先登录，再点「AI求解测验」）")
    except Exception as e:  # pragma: no cover
        out(f"打开失败：{e}\n请手动访问 {a.url}")


# ---------------------------------------------------------------- new


def cmd_new(a) -> None:
    d = data_dir() / "daily"
    path = d / f"{today(a.date)}_{slug(a.domain)}.md"
    if path.exists() and not a.force:
        out(f"已存在：{path}\n（如需覆盖加 --force）")
        return
    path.write_text(
        TEMPLATE.format(date=today(a.date), domain=a.domain, n=a.n, url=URL),
        encoding="utf-8",
    )
    out(str(path))


# ---------------------------------------------------------------- topics


TITLE_RE = re.compile(r"^##\s*题\s*\d+\s*[｜|]\s*(.+?)\s*$", re.M)


def cmd_topics(a) -> None:
    d = data_dir() / "daily"
    files = sorted(d.glob("*.md"), reverse=True)
    if not files:
        out("（无历史题集）")
        return
    cutoff = None
    if a.last:
        cutoff = dt.date.today() - dt.timedelta(days=a.last)
    for f in files:
        try:
            fdate = dt.date.fromisoformat(f.name[:10])
        except ValueError:
            fdate = None
        if cutoff and fdate and fdate < cutoff:
            continue
        titles = TITLE_RE.findall(f.read_text(encoding="utf-8"))
        out(f"== {f.name}  ({len(titles)} 题)")
        for t in titles:
            out(f"   - {t}")
    if not a.last:
        out("\n提示：--last 3 只看最近 3 天")


# ---------------------------------------------------------------- check


def cmd_check(a) -> None:
    d = data_dir() / "daily"
    date = today(a.date)
    cand = sorted(d.glob(f"{date}_*.md"))
    if not cand:
        out(f"✗ 未找到 {date} 的题集，先运行：new --domain <方向>")
        sys.exit(1)
    ok_all = True
    for f in cand:
        text = f.read_text(encoding="utf-8")
        n = len(TITLE_RE.findall(text))
        blocks = text.split("\n## 题 ")[1:]
        missing = [
            i + 1
            for i, b in enumerate(blocks)
            if "判分要点" not in b or len(b.split("判分要点", 1)[1].strip()) < 40
        ]
        status = "✓" if (n >= a.n and not missing) else "✗"
        ok_all &= status == "✓"
        out(f"{status} {f.name}: {n} 题（要求 ≥{a.n}）")
        if missing:
            out(f"   判分要点缺失/过短：第 {missing} 题")
        if n < a.n:
            out(f"   还差 {a.n - n} 题")
    sys.exit(0 if ok_all else 1)


# ---------------------------------------------------------------- log


def cmd_log(a) -> None:
    rec = {
        "date": today(a.date),
        "q": a.q,
        "domain": a.domain,
        "winner": a.winner,
        "note": a.note or "",
        "ts": dt.datetime.now().isoformat(timespec="seconds"),
    }
    with (data_dir() / "results.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    out(f"已记录：{rec['date']} 题{a.q} → {a.winner}")


# ---------------------------------------------------------------- stats


def cmd_stats(a) -> None:
    d = data_dir()
    rows = []
    fp = d / "results.jsonl"
    if fp.exists():
        for line in fp.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    by_winner: dict[str, int] = {}
    by_domain: dict[str, dict[str, int]] = {}
    by_date: dict[str, int] = {}
    for r in rows:
        w = r.get("winner", "?")
        by_winner[w] = by_winner.get(w, 0) + 1
        dm = r.get("domain", "?")
        by_domain.setdefault(dm, {}).setdefault(w, 0)
        by_domain[dm][w] += 1
        by_date[r.get("date", "?")] = by_date.get(r.get("date", "?"), 0) + 1

    lines = ["# Nano 评测统计", ""]
    valid_days = [k for k, v in by_date.items() if v >= 5]
    lines += [
        f"- 记录总数：{len(rows)}",
        f"- 达标天数（≥5 题/天）：{len(valid_days)}",
        f"- 覆盖日期：{min(by_date) if by_date else '-'} → {max(by_date) if by_date else '-'}",
        "",
        "## 胜者分布",
        "",
    ]
    for w, c in sorted(by_winner.items(), key=lambda kv: -kv[1]):
        lines.append(f"- {w}: {c}")
    lines += ["", "## 按方向", ""]
    for dm, wc in sorted(by_domain.items()):
        tot = sum(wc.values())
        detail = "，".join(f"{k} {v}" for k, v in sorted(wc.items()))
        bad = wc.get("both-bad", 0)
        flag = "  ← 高频双模型皆错，值得深耕/做语料" if tot and bad / tot >= 0.4 else ""
        lines.append(f"- {dm}（{tot}）：{detail}{flag}")
    lines += ["", "## 按日期（题数）", ""]
    for k in sorted(by_date, reverse=True):
        mark = "✓" if by_date[k] >= 5 else "✗"
        lines.append(f"- {k}: {by_date[k]} {mark}")

    text = "\n".join(lines) + "\n"
    (d / "STATS.md").write_text(text, encoding="utf-8")
    out(text)


# ---------------------------------------------------------------- guide


def docx_text(path: str) -> str:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab[^>]*/>", "\t", xml)
    return html.unescape(re.sub(r"<[^>]+>", "", xml))


def cmd_guide(a) -> None:
    p = pathlib.Path(a.file)
    if not p.exists():
        out(f"✗ 找不到 {p}\n用 --file 指定新版工作指引")
        sys.exit(1)
    out(docx_text(str(p)))


# ---------------------------------------------------------------- main


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Nano AI求解测验每日打卡助手")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("open", help="新窗口打开平台")
    p.add_argument("--url", default=URL)
    p.add_argument("--browser", default="", help="如 msedge / chrome；留空用默认浏览器")
    p.set_defaults(func=cmd_open)

    p = sub.add_parser("new", help="创建今日题集文件")
    p.add_argument("--domain", default="量子精密测量")
    p.add_argument("--n", type=int, default=5)
    p.add_argument("--date", default=None)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("topics", help="列出历史题目")
    p.add_argument("--last", type=int, default=3, help="只看最近 N 天，0=全部")
    p.set_defaults(func=cmd_topics)

    p = sub.add_parser("check", help="校验题集完整性")
    p.add_argument("--date", default=None)
    p.add_argument("--n", type=int, default=5)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("log", help="记录投票结果")
    p.add_argument("--q", type=int, required=True)
    p.add_argument("--winner", required=True, choices=["A", "B", "both-bad", "both-good", "fail"])
    p.add_argument("--domain", default="量子精密测量")
    p.add_argument("--date", default=None)
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_log)

    sub.add_parser("stats", help="汇总统计").set_defaults(func=cmd_stats)

    p = sub.add_parser("guide", help="打印工作指引全文")
    p.add_argument("--file", default=DEFAULT_GUIDE)
    p.set_defaults(func=cmd_guide)

    a = ap.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()