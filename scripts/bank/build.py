# -*- coding: utf-8 -*-
"""把 25 类考点 × 12 组参数 汇编成 bank.json / bank.md，并做重题检查。"""
import json, os, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from arch_a import ARCHS_A
from arch_b import ARCHS_B
from arch_c import ARCHS_C

ALL = ARCHS_A + ARCHS_B + ARCHS_C
OUT = pathlib.Path(os.environ.get("NANO_EVAL_DIR", str(pathlib.Path.home() / ".nano-eval"))) / "bank"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    recs, seen = [], set()
    for arch, fn, params in ALL:
        for i, p in enumerate(params, 1):
            r = fn(p)
            key = r["question"][:200]
            if key in seen:
                print("重复题面:", arch, p); continue
            seen.add(key)
            r.update(id=f"QM-{len(recs)+1:03d}", variant=i, params=list(p))
            recs.append(r)
    (OUT / "bank.json").write_text(json.dumps(recs, ensure_ascii=False, indent=1), encoding="utf-8")

    # 人类可读版
    md = ["# 量子精密测量题库", "",
          f"共 {len(recs)} 题；{len(ALL)} 类考点 × 12 组参数。参数化生成，答案均由脚本计算。", ""]
    cur = None
    for r in recs:
        if r["arch"] != cur:
            cur = r["arch"]
            md += ["", f"## {r['arch']}｜{r['topic']}", ""]
        md += [f"### {r['id']}　{r['topic']}", "",
               f"**题目**　{r['question']}", "",
               f"**答案**　{r['answer']}", "",
               f"**推导**　{r['chain']}", ""]
    (OUT / "bank.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    # 统计
    from collections import Counter
    dom = Counter(r["domain"] for r in recs)
    print(f"总题数: {len(recs)}")
    for k, v in dom.items():
        print(f"  {k}: {v}")
    print(f"输出: {OUT/'bank.json'}")
    print(f"输出: {OUT/'bank.md'}")


if __name__ == "__main__":
    main()
