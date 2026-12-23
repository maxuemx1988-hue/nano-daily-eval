#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""微生物与免疫题库生成器：25 类考点 × 12 组参数 = 300 题。

原则：答案由脚本计算（不靠模型记忆）；每题只问一个可判定数值；
附 推导链/陷阱（对应错值）/常见错答/追问，格式与量子题库一致。

用法
  python gen_bank_micro.py            # 写入 $NANO_EVAL_DIR/bank/micro/{bank.json,bank.md}
  python gen_bank_micro.py --check    # 自检：重算并打印摘要
"""
from __future__ import annotations

import argparse
import json
import math
import re
import os
import pathlib
import sys
from functools import reduce

sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]

DOMAIN = "微生物与免疫"
BANK_NAME = "micro"          # 独立 bank 标识（与量子题库 qm 完全分开）
BANK_TITLE = "微生物与免疫题库"
SUP = {"0": "\u2070", "1": "\u00b9", "2": "\u00b2", "3": "\u00b3", "4": "\u2074",
       "5": "\u2075", "6": "\u2076", "7": "\u2077", "8": "\u2078", "9": "\u2079"}


def sx(x: float, sig: int = 2) -> str:
    """科学计数法（中文上标）。"""
    if x == 0:
        return "0"
    e = int(round(math.log10(abs(x))))          # round 规避 log10(1e-9)=-9.000000000000002
    m = x / 10 ** e
    if round(abs(m), sig - 1) >= 10:            # 四舍五入进位到 10.0 时归一
        m /= 10
        e += 1
    m = round(m, sig - 1)
    if abs(m) >= 10:                            # 兜底（极端浮点）
        m /= 10
        e += 1
    if e == 0:
        return f"{m:g}"
    es = "".join(SUP[c] for c in str(abs(e)))
    sign = "⁻" if e < 0 else ""
    return f"{m:g}×10{sign}{es}"


def nm(x: float, sig: int = 3) -> str:
    """常规数值：极大/极小用科学计数。"""
    if x == 0:
        return "0"
    if abs(x) >= 1e5 or abs(x) < 1e-3:
        return sx(x, sig)
    d = 0
    exp = int(math.floor(math.log10(abs(x))))
    d = max(0, sig - 1 - exp)
    return f"{round(x, d):.{d}f}".rstrip("0").rstrip(".") if d else f"{round(x)}"


# ---------------------------------------------------------------- 考点定义
# 每个 build() 返回 dict(question, answer, chain, traps, wrong, followups)

def b01(mu):
    td = math.log(2) / mu
    return dict(
        question=f"某细菌在对数生长期的比生长速率 μ = {mu} h⁻¹。其倍增时间（代时）是多少小时？",
        answer=f"t_d = ln2/μ ≈ {nm(td)} h",
        chain=f"t_d = ln2/μ = 0.6931/{mu} = {nm(td)} h（等价 1 h 内 {nm(mu / math.log(2))} 个世代）",
        traps=f"漏 ln2 得 {nm(1 / mu)} h（偏小 30.7%）；用 log10 得 {nm(math.log10(2) / mu)} h（偏小 2.3 倍）",
        wrong=[f"答 t_d = 1/μ = {nm(1 / mu)} h（漏 ln2）",
               f"用 log10 代替 ln，答 {nm(math.log10(2) / mu)} h",
               f"把单位弄错：{nm(td * 60)} min 却标成 h"],
        followups=[f"若 μ 提升到 {nm(mu * 1.5)} h⁻¹，同一时间窗内菌量相差多少倍？",
                   "为什么稳定期实测 t_d 会系统性偏大？"])


def b02(n0, n1, h):
    mu = math.log(n1 / n0) / h
    td = math.log(2) / mu
    return dict(
        question=(f"某培养物对数生长：t=0 时 {sx(n0)} CFU/mL，{h} h 后 {sx(n1)} CFU/mL。"
                  "求比生长速率 μ（h⁻¹）与代时（h）。"),
        answer=f"μ ≈ {nm(mu)} h⁻¹，t_d ≈ {nm(td)} h",
        chain=f"μ = ln(N₁/N₀)/Δt = ln({nm(n1 / n0)})/{h} = {nm(mu)} h⁻¹ ⇒ t_d = ln2/μ = {nm(td)} h",
        traps=f"用 log10 得 μ' = {nm(math.log10(n1 / n0) / h)} h⁻¹（小 2.3 倍）；按线性增长得无效量纲",
        wrong=[f"用 log10 代替 ln，答 μ = {nm(math.log10(n1 / n0) / h)} h⁻¹",
               f"按线性增长算 (N₁−N₀)/Δt = {sx((n1 - n0) / h)} CFU/h 当作 μ",
               "把 Δt 当作世代数"],
        followups=[f"若再培养 {nm(td * 3)} h（μ 不变），菌量约多少？",
                   "菌浓接近 10⁹ CFU/mL 时该公式为什么高估 μ？"])


def b03(dil, col, vol):
    cfu = col / (dil * vol)
    return dict(
        question=(f"样品按 10^{int(round(-math.log10(dil)))} 稀释后取 {vol} mL 涂布，"
                  f"培养得 {col} 个菌落。原液菌量（CFU/mL）是多少？"),
        answer=f"≈ {sx(cfu)} CFU/mL",
        chain=f"CFU/mL = 菌落数/(稀释倍数×涂布体积) = {col}/({sx(dil)}×{vol}) = {sx(cfu)}",
        traps=f"漏除涂布体积得 {sx(col / dil)}（偏大 {nm(1 / vol)} 倍）；稀释倍数当乘法得 {sx(col * dil)}",
        wrong=[f"忘除涂布体积 {vol} mL，答 {sx(col / dil)} CFU/mL",
               f"把稀释倍数当乘法，答 {sx(col * dil)} CFU/mL",
               "直接把菌落数当 CFU/mL"],
        followups=["30–300 CFU 才是有效计数区间，为什么？",
                   "三个平行平板相差 2 倍最可能是哪一步的误差？"])


def b04(k, v):
    lam = k * v
    return dict(
        question=(f"MPN 法接种 {k} 支各装 {v} mL 同浓度样品的发酵管，全部出现生长。"
                  "按泊松模型，该梯度的最大可能数（个/管）与浓度（个/mL）各是多少？"),
        answer=f"λ ≈ {nm(lam)} 个/管；浓度 ≈ {nm(k)} 个/mL",
        chain="全部阳性的泊松概率 P=exp(−λ)，λ=−lnP；对全部阳性的稀释梯度，等价 λ = k·V",
        traps="把 MPN 当精确计数（95% CI 很宽）；用 P=1−exp(−λ) 且代入 P=1 得 λ→∞",
        wrong=["把 MPN 点估计当作精确菌数，与平板计数逐一对齐",
               "用 P(阳性)=1−exp(−λ) 却取 P=1，推出 λ→∞",
               "忽略管体积，把 λ 直接当个/mL"],
        followups=[f"若 {k} 支中有 1 支阴性，λ 的 MLE 大约下降多少？",
                   "为什么 MPN 的置信区间远宽于平板计数？"])


def b05(D, n):
    t = D * n
    return dict(
        question=f"某芽孢 D 值为 {D} min（指定温度与介质）。要求活菌下降 {n} 个对数级，需作用多久（min）？",
        answer=f"t = n·D = {n}×{D} = {nm(t)} min",
        chain=f"S(t)=10^(−t/D)，下降 {n} 个对数级 ⇒ t = {n}D = {nm(t)} min",
        traps=f"把 D 当成下降 1 个对数的时间（这正是定义，易被误解为总时间）；用 e 为底得 {nm(D * n / math.log(10))} min",
        wrong=[f"只算 1 个对数级，答 {nm(D)} min",
               f"按自然指数处理，答 {nm(D * n / math.log(10))} min",
               f"多加一个 D 值（保险余量），答 {nm(D * (n + 1))} min"],
        followups=["初始菌量提高 100 倍需增加几个 D 值？",
                   "为什么 D 值必须限定温度与介质？"])


def b06(T, z, t):
    F0 = t * 10 ** ((T - 121) / z)
    t10 = t * 10 ** ((T - 121) / 10)
    return dict(
        question=f"灭菌程序在 {T}°C 维持 {t} min，z 值 {z}°C。折算为 121°C 的等效时间 F₀（min）是多少？",
        answer=f"F₀ ≈ {nm(F0)} min",
        chain=f"F₀ = t·10^((T−121)/z) = {t}×10^(({T}−121)/{z}) = {nm(F0)} min",
        traps=f"用 z=10 代替 {z} 得 {nm(t10)}（偏差 {nm(abs(t10 / F0 - 1) * 100)}%）；参考温度写成 100°C",
        wrong=[f"参考温度记成 100°C，答 {nm(t * 10 ** ((T - 100) / z))} min",
               f"指数符号写反，答 {nm(t / 10 ** ((T - 121) / z))} min",
               f"直接拿 {t} min 当 F₀"],
        followups=[f"温度升到 {T + 10}°C，同样 F₀ 需多少分钟？",
                   "为什么 F₀ 不直接用于干热灭菌？"])


def b07(start, final):
    n = math.log2(start / final)
    return dict(
        question=(f"某抗生素自最高浓度 {start} μg/mL 起做二倍稀释，共 {int(round(n))} 步递减到 "
                  f"{final} μg/mL；该浓度及更低浓度各孔均无可见生长，而上一步仍浑浊。"
                  "MIC 是多少 μg/mL？"),
        answer=f"MIC = {final} μg/mL（{int(round(n))} 个二倍梯度）",
        chain=f"MIC 是抑制可见生长的最低浓度；2^k = {start}/{final} ⇒ k = log₂ = {nm(n)}",
        traps=f"取最后一个浑浊孔得 {final * 2} μg/mL（差 2 倍）；用 log10 得 {nm(math.log10(start / final))} 步",
        wrong=[f"把仍浑浊的孔当 MIC，答 {final * 2} μg/mL",
               f"用 log10 算梯度数，答 {nm(math.log10(start / final))} 步",
               "把 MIC 与 MBC 混为一谈"],
        followups=["棋盘法 FIC 指数需要测什么？FIC ≤ 0.5 含义？",
                   "为什么二倍稀释的 MIC 只有 1 个梯度的分辨率？"])


def b08(cmax, half, mic):
    t = half * math.log2(cmax / mic)
    frac = t / 24 * 100
    return dict(
        question=(f"单室模型药物单次静注（一阶消除）Cmax = {cmax} mg/L、t½ = {half} h，"
                  f"致病菌 MIC = {mic} mg/L（且 Cmax > MIC）。fT>MIC 是多少小时？占 24 h 的百分比？"),
        answer=f"fT>MIC = {nm(t)} h（占 {nm(frac)}%）",
        chain=f"t½·log₂(Cmax/MIC) = {half}×log₂({cmax}/{mic}) = {nm(t)} h",
        traps=f"用 ln 得 {nm(half * math.log(cmax / mic))} h（偏大 1.44 倍）；把 t½ 当总下降时间得 {nm(half)} h",
        wrong=[f"用 ln 代替 log₂，答 {nm(half * math.log(cmax / mic))} h",
               f"线性折算，答 {nm(half * cmax / mic)} h",
               "把 fT>MIC 与 AUC/MIC 判据混用"],
        followups=[f"改为每 {nm(half * 2)} h 给药，稳态 fT>MIC 如何变？",
                   "为什么 β-内酰胺看 fT>MIC 而氨基糖苷看 Cmax/MIC？"])


def b09(ka, kd):
    KD = kd / ka
    dG = 8.314 * 298.15 * math.log(KD) / 1000
    return dict(
        question=f"某单抗 k_on = {sx(ka)} M⁻¹s⁻¹、k_off = {sx(kd)} s⁻¹，T=298 K。求 K_D 与 ΔG°。",
        answer=f"K_D = {sx(KD)} M；ΔG° ≈ {nm(dG)} kJ/mol",
        chain=f"K_D = k_off/k_on = {sx(KD)} M；ΔG° = RT lnK_D = {nm(dG)} kJ/mol（负=自发）",
        traps=f"ΔG° = −RT lnK_A 时用 K_A=1/K_D 但仍保留负号 → 符号反成 +{nm(-dG)}",
        wrong=[f"ΔG° 符号写反，答 +{nm(-dG)} kJ/mol",
               f"K_A 与 K_D 混用，答 {nm(dG)} kJ/mol 但配错常数",
               f"用 k_on/k_off 作 K_D，答 {sx(ka / kd)} M"],
        followups=[f"k_off 降 100 倍时 K_D 与停留时间各变多少？",
                   "为什么亲和力不是越高越好？"])


def b10(fold, last):
    n = int(round(math.log(last) / math.log(fold)))
    return dict(
        question=f"血清做 {fold} 倍比稀释，第 {n} 管阳、第 {n + 1} 管阴。滴度如何报告？",
        answer=f"滴度 = 1:{last}",
        chain=f"fold^n = {fold}^{n} = {last}；滴度取仍阳性的最大稀释度倒数",
        traps=f"报「阳性 {n} 孔」；把阴孔算入得 1:{last * fold}",
        wrong=[f"直接报告「{n} 管阳性」",
               f"把最后一个阴性孔纳入，答 1:{last * fold}",
               "把滴度当浓度 mg/mL 换算"],
        followups=[f"若改为 {fold * 2} 倍比、同样 {n} 次，滴度是多少？",
                   "为什么双份血清需 ≥4 倍升高才有诊断意义？"])


def b11(ve, ar_u):
    ar_v = ar_u * (1 - ve)
    nnt = 1 / (ar_u - ar_v)
    return dict(
        question=(f"III 期试验：安慰剂组发病率 {nm(ar_u * 100)}%，VE = {nm(ve * 100)}%。"
                  "求接种组发病率、NNT 与 ARR。"),
        answer=f"AR_v = {nm(ar_v * 100)}%，ARR = {nm((ar_u - ar_v) * 100)}%，NNT ≈ {nm(nnt)}",
        chain=f"AR_v = AR_u(1−VE) = {nm(ar_v * 100)}%；NNT = 1/(AR_u−AR_v) = {nm(nnt)}",
        traps=f"用 1/AR_u = {nm(1 / ar_u)}（忽略疫苗组基线）；用 1/AR_v = {nm(1 / ar_v)}",
        wrong=[f"NNT = 1/AR_u = {nm(1 / ar_u)}",
               f"NNT = 1/AR_v = {nm(1 / ar_v)}",
               "把 VE 与 RR 混用，只给 RR 不给 AR 与 NNT"],
        followups=[f"若基线发病率降为 {nm(ar_u * 100 / 4)}%，NNT 变成多少？",
                   "为什么高 VE 疫苗在低发病区 NNT 反而更大？"])


def b12(R0, ve):
    H = 1 - 1 / R0
    cov = H / ve
    return dict(
        question=f"某病原 R₀ = {R0}，疫苗 VE = {nm(ve * 100)}%。群体免疫阈值 H 与所需接种比例各是多少（%）？",
        answer=(f"H = {nm(H * 100)}%；需接种 ≈ {nm(cov * 100)}%" +
                ("（>100%，仅靠该疫苗不可达）" if cov > 1 else "")),
        chain=f"H = 1−1/R₀ = {nm(H * 100)}%；接种比例 = H/VE = {nm(cov * 100)}%",
        traps=f"答 1/R₀ = {nm(100 / R0)}%（漏 1−）；忘除以 VE",
        wrong=[f"H = 1/R₀ = {nm(100 / R0)}%",
               f"不除 VE，直接报 {nm(H * 100)}%",
               "把 R₀ 与 Re 混用"],
        followups=[f"VE 降到 {nm(ve * 60)}% 时覆盖率需要多少？可行吗？",
                   "为什么麻疹的消除门槛远高于流感？"])


def b13(se, sp, prev):
    tp, fp = se * prev, (1 - sp) * (1 - prev)
    ppv = tp / (tp + fp)
    npv = sp * (1 - prev) / (sp * (1 - prev) + (1 - se) * prev)
    return dict(
        question=(f"某检测灵敏度 {nm(se * 100)}%、特异度 {nm(sp * 100)}%，人群患病率 "
                  f"{nm(prev * 100)}%。PPV 与 NPV 各是多少（%）？"),
        answer=f"PPV ≈ {nm(ppv * 100)}%，NPV ≈ {nm(npv * 100)}%",
        chain=f"每 10⁴ 人：TP={nm(tp * 1e4)}、FP={nm(fp * 1e4)} ⇒ PPV={nm(ppv * 100)}%；NPV 同理 {nm(npv * 100)}%",
        traps=f"把灵敏度当 PPV，答 {nm(se * 100)}%（高估 {nm((se - ppv) * 100)} 个百分点）",
        wrong=[f"PPV = 灵敏度 = {nm(se * 100)}%",
               f"用 se/(se+1−sp) 得 {nm(se / (se + 1 - sp) * 100)}%（与患病率无关）",
               "NPV 与特异度互换"],
        followups=[f"若人群患病率升到 {nm(min(prev * 10, 1) * 100)}%，PPV 变为多少？",
                   "为什么低患病率下必须两步确证？"])


def b14(eid, dose):
    lam = math.log(2) * dose / eid
    P = 1 - math.exp(-lam)
    return dict(
        question=f"某病毒 ID₅₀ = {eid} 个感染单位，实际吸入 {dose} 个。按泊松模型，感染概率是多少（%）？",
        answer=f"λ = ln2×({dose}/{eid}) = {nm(lam)} ⇒ P ≈ {nm(P * 100)}%",
        chain="P(感染)=1−e^(−λ)，ID₅₀ 处 P=0.5 ⇒ λ₅₀=ln2；λ = ln2·dose/ID₅₀",
        traps=f"直接令 λ=dose 得 {nm((1 - math.exp(-dose)) * 100)}%（未按 ID₅₀ 归一）；把 ID₅₀ 当必感染剂量",
        wrong=[f"不做归一，答 {nm((1 - math.exp(-dose)) * 100)}%",
               "认为低于 ID₅₀ 就 0% 感染",
               "用二项分布代替泊松，低剂量极限算错"],
        followups=["剂量减半时感染概率是否也减半？",
                   "为什么 ID₅₀ ≠ 「吸入 1 个颗粒」？"])


def b15(t0, t1, h):
    d = math.log10(t1 / t0)
    rate, gen = d / h, h / d
    return dict(
        question=f"病毒 0 h 滴度 {sx(t0)} PFU/mL，{h} h 后 {sx(t1)} PFU/mL。求对数增长率（log₁₀/h）与每上升 1 log 所需时间。",
        answer=f"≈ {nm(rate)} log₁₀/h；{nm(gen)} h 上升 1 个对数值",
        chain=f"Δlog₁₀ = log₁₀({nm(t1 / t0)}) = {nm(d)}；速率 = {nm(rate)} log₁₀/h",
        traps=f"用 ln 得 {nm(math.log(t1 / t0) / h)} /h（差 2.3 倍）；把 1 log 当倍增（实为 3.32 倍）",
        wrong=[f"用自然对数，答 {nm(math.log(t1 / t0) / h)} /h",
               f"把 1 log 当翻倍，得倍增时间 {nm(math.log(2) * gen)} h",
               "拿检测下限封顶值当真实滴度"],
        followups=["滴度平台后最可能是受体饱和还是干扰素应答？",
                   "为什么临床用 log 下降而非倍数？"])


def b16(fold, n):
    nt = fold ** n
    return dict(
        question=f"血清以 {fold} 倍比稀释，第 {n} 个稀释度恰使 50% 细胞孔被保护。NT₅₀ 是多少？",
        answer=f"NT₅₀ = 1:{nt}",
        chain=f"fold^n = {fold}^{n} = {nt}",
        traps=f"报「{n} 孔阳性」；取全中和孔得 1:{fold ** (n + 1)}",
        wrong=[f"直接报告 {n} 孔阳性",
               f"取最后一个全中和孔，答 1:{fold ** (n + 1)}",
               "把 NT₅₀ 与 TCID₅₀ 混用"],
        followups=[f"换成 {fold * 2} 倍比稀释如何报告？",
                   "为什么中和滴度需与参考血清比对？"])


def b17(vol, dil):
    ch = dil * 1000 / vol
    return dict(
        question=f"CH₅₀ 试验中 {vol} μL 稀释 {dil} 倍血清管恰 50% 溶血。CH₅₀ 活性（U/mL 原血清）？",
        answer=f"≈ {nm(ch)} U/mL",
        chain=f"CH₅₀ = dil×1000/vol = {dil}×1000/{vol} = {nm(ch)}",
        traps=f"不换算到 1 mL 得 {nm(dil)}；μL 当 mL 差 1000 倍",
        wrong=[f"不做体积归一，答 {nm(dil)} U",
               f"体积当 mL，答 {nm(dil * vol)} U/mL",
               "用 100% 溶血点代替 50% 点"],
        followups=["56°C 30 min 处理后 CH₅₀ 如何变？",
                   "为什么 CH₅₀ 可降低而 C3/C4 正常？"])


def b18(slope, blank, od):
    od = max(od, blank)          # 保证净信号非负（参数表已人工校核）
    c = (od - blank) / slope
    return dict(
        question=f"夹心 ELISA 标曲线性区：空白 OD = {blank}，斜率 {slope} (μg/mL)⁻¹，样品 OD = {od}。浓度是多少 μg/mL？",
        answer=f"c = {nm(c)} μg/mL",
        chain=f"c = (OD−空白)/斜率 = ({od}−{blank})/{slope} = {nm(c)}",
        traps=f"漏减空白得 {nm(od / slope)}（偏高 {nm((od / slope / c - 1) * 100)}%）；斜率取倒数",
        wrong=[f"不减空白，答 {nm(od / slope)} μg/mL",
               f"斜率用倒数相乘，答 {nm((od - blank) * slope)}",
               "超上限仍线性外推"],
        followups=["样品超上限时应如何稀释并回算？",
                   "为什么夹心法在抗原过量时出现钩状效应？"])


def b19(pct, wbc):
    a = pct / 100 * wbc
    return dict(
        question=f"患者 WBC = {nm(wbc)}/μL，某亚群占 {pct}%。绝对计数是多少个/μL？",
        answer=f"{nm(a)} 个/μL",
        chain=f"{pct}/100 × {nm(wbc)} = {nm(a)}",
        traps=f"忘除 100 得 {nm(pct * wbc)}；WBC 单位当 /mL 差 1000 倍",
        wrong=[f"百分比未除 100，答 {nm(pct * wbc)}/μL",
               f"按 /mL 处理，答 {nm(a / 1000)}/mL",
               "用错基准（如用淋巴细胞比例乘 WBC 总数报 CD4 绝对数）"],
        followups=["若 CD4 占淋巴细胞 40%，CD4 绝对数如何算？",
                   "低白细胞血症时为何比例与绝对值结论不一致？"])


def b20(hc, lc, val):
    mw = hc * 50 + lc * 25
    return dict(
        question=f"某 Ig 分子含 {hc} 条重链、{lc} 条轻链，理论抗原结合价 {val}。按重链 50 kDa、轻链 25 kDa 估算分子量并判断类别。",
        answer=f"≈ {mw} kDa，价数 {val}",
        chain=f"{hc}×50 + {lc}×25 = {mw} kDa；价数由可变区数目决定 = {val}",
        traps=f"只算重链得 {hc * 50} kDa；把价数当重链数 {hc}",
        wrong=[f"只算重链，答 {hc * 50} kDa",
               f"价数当作重链数，答 {hc} 价",
               "认为血清型 IgM 严格 10 价（位阻使实际约 5 价）"],
        followups=["同亲和力下 IgG 与 IgM 谁的功能性亲和更高？",
                   "为什么 IgM 五聚体实际有效价 <10？"])


def b21(t1, t2, ratio):
    return dict(
        question=f"初次免疫抗体第 {t1} 天达峰；再次免疫第 {t2} 天达峰、峰值约为初次 {ratio} 倍。加速比是多少？峰值是否按同比例提高？",
        answer=f"加速比 = t₁/t₂ = {nm(t1 / t2)}；峰值倍数 = {ratio}（两者独立）",
        chain=f"加速比 {t1}/{t2} = {nm(t1 / t2)}；峰值倍数 {ratio}，均由克隆扩增/亲和力成熟决定",
        traps="把加速比与峰值倍数混为一谈；认为再次应答只是量变",
        wrong=["认为达峰时间不变、只峰值升高",
               f"加速比算成 {nm(t2 / t1)}（颠倒）",
               "认为再次应答仍以 IgM 为主"],
        followups=[f"第 {t1 * 3} 天再加强还能再升多少？",
                   "从克隆扩增与亲和力成熟解释「更快更强」"])


def b22(kd, n, c):
    occ = c ** n / (kd ** n + c ** n)
    lin = c / (kd + c)
    return dict(
        question=f"细胞因子-受体 K_d = {kd} nM，Hill 系数 n = {n}，配体 {c} nM。受体占有率是多少（%）？",
        answer=f"≈ {nm(occ * 100)}%",
        chain=f"θ = cⁿ/(K_dⁿ+cⁿ) = {c}^{n}/({kd}^{n}+{c}^{n}) = {nm(occ * 100)}%",
        traps=f"忽略 n 用 c/(K_d+c) 得 {nm(lin * 100)}%；用 c/K_d 得 {nm(c / kd * 100)}%（可 >100%）",
        wrong=[f"用 c/(K_d+c)，答 {nm(lin * 100)}%",
               f"用 c/K_d，答 {nm(c / kd * 100)}%",
               "认为浓度加倍占有率也加倍"],
        followups=[f"若 n = {nm(n + 1)}，同浓度下占有率？生物学含义？",
                   "为什么 n>1 会出现阈值型开关响应？"])


def b23(moi, cells):
    p0 = math.exp(-moi)
    return dict(
        question=f"以 MOI = {moi} 感染 {sx(cells)} 个细胞。未感染细胞比例（% ）与个数约多少？",
        answer=f"未感染比例 {nm(p0 * 100)}%，约 {sx(p0 * cells)} 个",
        chain=f"P(0) = e^(−MOI) = e^(−{moi}) = {nm(p0)}",
        traps=f"认为 MOI={moi} 即 100% 感染（实际仍 {nm(p0 * 100)}% 未感染）；用 1−MOI 近似",
        wrong=["认为所有细胞都被感染",
               f"用 1−e^(−MOI) 回答未感染比例，得 {nm((1 - p0) * 100)}%",
               "把 MOI 当作每细胞基因组拷贝数"],
        followups=["要 >99% 细胞被感染，MOI 至少多少？",
                   "高 MOI 下为什么会出现干扰现象？"])


def b24(logr, n0):
    rem = n0 / 10 ** logr
    kill = (1 - 10 ** (-logr)) * 100
    return dict(
        question=f"初始 {sx(n0)} CFU/mL 实现 {logr} log 减少。残留菌量与百分杀灭率各是多少？",
        answer=f"残留 {sx(rem)} CFU/mL；杀灭率 {nm(kill)}%",
        chain=f"残留 = N₀/10^{logr} = {sx(rem)}；杀灭率 = 1−10^(−{logr}) = {nm(kill)}%",
        traps=f"把 {logr} log 当作杀灭 {logr * 10}%；残留量乘除颠倒得 {sx(n0 * 10 ** logr)}",
        wrong=[f"把 {logr} log 理解为杀灭 {logr * 10}%",
               f"残留算成 N₀×10^{logr} = {sx(n0 * 10 ** logr)}",
               "不报初始菌量致无法与标准比对"],
        followups=[f"初始菌量降 100 倍后残留几个 CFU？",
                   "为什么消毒剂评价必须给初始菌量、作用时间与干扰物条件？"])


def b25(th, c0, cp):
    if c0 <= cp:
        c0 = cp * 8              # 兜底：保证初始滴度高于保护阈值（参数表已校核）
    t = th * math.log2(c0 / cp)
    return dict(
        question=f"中和抗体初始滴度 {c0}、t½ = {th} d、保护阈值 {cp}。仅由抗体衰减决定时保护期多少天？",
        answer=f"t = t½·log₂(C₀/C_p) = {nm(t)} d（≈ {nm(t / 30)} 个月）",
        chain=f"{th}×log₂({c0}/{cp}) = {nm(t)} d",
        traps=f"用 ln 得 {nm(th * math.log(c0 / cp))} d（偏大 1.44 倍）；按线性衰减严重错",
        wrong=[f"按线性衰减估算，答 {nm(th * (c0 - cp) / (c0 * 0.5))} d",
               f"用 ln，答 {nm(th * math.log(c0 / cp))} d",
               "忽略记忆 B 细胞再激活"],
        followups=["t½ 提升 3 倍则保护期延长多少倍？",
                   "为什么实测保护期常远长于纯抗体衰减预测？"])


# key, topic, params(12 组), func
ARCHES = [
    ("b01", "生长动力学：比生长速率与倍增时间", b01,
     [(0.35,), (0.46,), (0.58,), (0.69,), (0.92,), (1.15,),
      (1.39,), (0.23,), (0.81,), (1.61,), (2.08,), (0.115,)]),
    ("b02", "生长动力学：由两点菌量反推比生长速率", b02,
     [(1e5, 3.2e7, 8), (2e4, 5.6e8, 12), (5e6, 4e8, 4), (1e3, 6.4e5, 9),
      (8e5, 2.05e9, 10), (3e2, 1.53e6, 12), (7e6, 5.6e7, 3), (1.2e4, 1.54e7, 7),
      (9e7, 2.3e9, 6), (1.5e5, 9.8e8, 11), (4e3, 2.56e6, 6), (2.5e6, 1.6e8, 5)]),
    ("b03", "平板计数：稀释度与 CFU 换算", b03,
     [(1e-6, 168, 0.1), (1e-5, 42, 0.1), (1e-7, 254, 0.1), (1e-6, 96, 0.2),
      (1e-4, 312, 0.1), (1e-8, 187, 0.1), (1e-5, 275, 0.05), (1e-6, 33, 0.1),
      (1e-3, 158, 0.1), (1e-7, 74, 0.01), (1e-9, 121, 0.1), (1e-6, 210, 0.25)]),
    ("b04", "MPN 法：泊松模型下的最可能数", b04,
     [(3, 0.1), (5, 0.1), (3, 0.01), (6, 0.1), (10, 0.01), (5, 1.0),
      (3, 1.0), (8, 0.1), (4, 0.001), (12, 0.01), (6, 0.15), (9, 1.0)]),
    ("b05", "灭菌动力学：D 值与所需作用时间", b05,
     [(1.5, 6), (0.8, 5), (2.4, 4), (0.35, 6), (1.1, 8), (3.6, 3),
      (0.22, 7), (1.8, 5), (0.6, 6), (4.2, 4), (0.95, 7), (2.9, 5)]),
    ("b06", "湿热灭菌：z 值与 F₀ 换算", b06,
     [(121, 10, 5), (115, 10, 20), (110, 9, 40), (125, 10, 3), (105, 8, 60),
      (118, 10, 10), (130, 11, 2), (112, 9, 30), (124, 10, 4), (100, 7, 90),
      (135, 12, 1), (128, 10, 2)]),
    ("b07", "药敏定量：二倍稀释系列的 MIC 判定", b07,
     [(64, 4), (32, 8), (128, 2), (256, 16), (256, 1), (128, 0.5),
      (64, 0.5), (1024, 0.5), (32, 4), (1024, 8), (512, 1), (256, 32)]),
    ("b08", "PK/PD：fT>MIC 与杀菌达标", b08,
     [(64, 1.0, 8), (32, 2.0, 4), (128, 0.5, 16), (16, 4.0, 2),
      (256, 1.5, 32), (8, 3.0, 1), (512, 0.8, 64), (48, 2.5, 8),
      (96, 5.0, 4), (1024, 1.0, 128), (12, 2.0, 2), (128, 3.0, 16)]),
    ("b09", "抗体亲和力：K_D 与结合自由能", b09,
     [(1e6, 1e-9), (5e5, 1e-9), (1e6, 1e-10), (2e6, 1e-8), (1e7, 1e-9),
      (4e5, 1e-9), (1e5, 1e-7), (3e7, 1e-11), (8e5, 1e-10), (1e6, 1e-12),
      (6e6, 1e-8), (2e5, 1e-9)]),
    ("b10", "血清学效价：倍比稀释的滴度判定", b10,
     [(2, 40), (2, 1280), (2, 320), (2, 20), (2, 5120), (2, 160),
      (2, 80), (2, 640), (2, 2560), (2, 10), (2, 10240), (2, 5)]),
    ("b11", "疫苗效力：VE、ARR 与 NNT", b11,
     [(0.90, 0.02), (0.70, 0.02), (0.95, 0.01), (0.50, 0.05), (0.85, 0.03),
      (0.60, 0.04), (0.75, 0.015), (0.99, 0.001), (0.40, 0.06), (0.80, 0.025),
      (0.925, 0.005), (0.65, 0.02)]),
    ("b12", "群体免疫：R₀ 与所需接种覆盖率", b12,
     [(2.5, 0.95), (3.0, 0.90), (12.0, 0.95), (1.5, 0.90), (5.0, 0.95),
      (2.0, 0.85), (18.0, 0.95), (4.0, 0.90), (1.2, 0.95), (7.0, 0.95),
      (15.0, 0.90), (2.8, 0.92)]),
    ("b13", "诊断效能：患病率对 PPV/NPV 的影响", b13,
     [(0.95, 0.98, 0.01), (0.90, 0.95, 0.10), (0.80, 0.99, 0.02), (0.99, 0.90, 0.05),
      (0.70, 0.95, 0.30), (0.85, 0.97, 0.001), (0.60, 0.99, 0.20), (0.92, 0.93, 0.15),
      (0.75, 0.98, 0.005), (0.98, 0.96, 0.08), (0.65, 0.92, 0.50), (0.88, 0.99, 0.03)]),
    ("b14", "感染剂量：泊松模型下的感染概率", b14,
     [(10, 100), (1, 10), (100, 50), (5, 3), (1000, 200), (0.5, 2),
      (50, 25), (2, 5), (500, 900), (20, 60), (200, 10), (3, 30)]),
    ("b15", "病毒复制：PFU 滴度与对数增长", b15,
     [(1e3, 1e7, 24), (1e4, 1e8, 12), (100, 1e6, 48), (5e3, 5e8, 36),
      (1e5, 1e9, 24), (10, 3e5, 72), (2e4, 2e7, 8), (1e6, 1e9, 12),
      (500, 6.4e6, 18), (1e2, 1e8, 60), (8e3, 1.6e8, 30), (50, 5e4, 20)]),
    ("b16", "中和试验：NT₅₀ 与倍比稀释", b16,
     [(8, 4), (16, 5), (32, 6), (4, 3), (64, 7), (128, 3),
      (2, 6), (256, 4), (1024, 3), (512, 5), (8, 8), (16, 10)]),
    ("b17", "补体活性：CH₅₀ 与稀释换算", b17,
     [(50, 100), (30, 80), (25, 40), (40, 200), (60, 50), (20, 160),
      (100, 25), (75, 64), (35, 120), (45, 90), (15, 250), (80, 32)]),
    ("b18", "定量免疫分析：标准曲线与浓度换算", b18,
     [(2.0, 0.05, 1.2), (1.5, 0.08, 0.8), (3.0, 0.10, 2.4), (0.9, 0.12, 0.45),
      (2.5, 0.06, 1.8), (1.0, 0.15, 0.60), (4.0, 0.04, 3.2), (1.2, 0.20, 0.36),
      (2.2, 0.09, 1.4), (1.8, 0.11, 1.1), (0.75, 0.30, 0.75), (3.5, 0.03, 2.8)]),
    ("b19", "免疫细胞计数：比例×绝对计数", b19,
     [(12.5, 2000), (5.0, 8000), (1.2, 50000), (30.0, 1200), (0.4, 250000),
      (18.0, 4000), (7.5, 15000), (2.5, 60000), (45.0, 900), (0.8, 120000),
      (22.0, 3000), (3.6, 25000)]),
    ("b20", "Ig 结构：重链、轻链与价数", b20,
     [(2, 2, 4), (2, 2, 10), (2, 2, 2), (4, 2, 4), (2, 2, 6),
      (2, 1, 4), (2, 2, 5), (10, 2, 10), (2, 2, 1), (4, 4, 4),
      (2, 2, 8), (2, 2, 3)]),
    ("b21", "抗体应答动力学：初次与再次应答的定量差异", b21,
     [(14, 7, 4), (21, 10, 8), (10, 5, 2), (28, 14, 16), (12, 6, 3), (16, 8, 6),
      (24, 12, 10), (8, 4, 2), (18, 9, 7), (22, 11, 9), (6, 3, 1), (30, 15, 20)]),
    ("b22", "受体占有率：Hill 方程与协同性", b22,
     [(1.0, 1, 10), (2.0, 1, 2), (0.5, 1, 0.5), (4.0, 2, 4), (1.5, 1, 15),
      (0.1, 2, 0.2), (0.3, 1, 0.9), (0.6, 1, 6), (0.25, 1, 0.25),
      (2.5, 2, 25), (0.08, 2, 0.16), (3.0, 1, 1.0)]),
    ("b23", "感染复数：MOI 与未感染细胞比例", b23,
     [(0.1, 1e6), (1.0, 1e6), (5.0, 1e5), (0.01, 1e7), (10.0, 1e5),
      (0.5, 5e6), (2.0, 2e6), (0.05, 1e7), (20.0, 1e4), (3.0, 8e5),
      (0.3, 3e6), (100.0, 1e4)]),
    ("b24", "消毒剂效力：log reduction 与杀灭率换算", b24,
     [(3, 1e7), (5, 1e8), (2, 1e6), (4, 5e7), (6, 1e8), (1, 1e5),
      (3.5, 2e7), (7, 1e9), (2.5, 8e6), (4.5, 1.5e8), (0.5, 1e7), (5.5, 3e8)]),
    ("b25", "抗体持久性：半衰期与保护期限推算", b25,
     [(21, 1000, 10), (30, 100, 10), (21, 5000, 50), (90, 200, 40),
      (60, 300, 20), (14, 100, 5), (120, 5000, 120), (45, 80, 10),
      (28, 250, 30), (180, 10000, 1000), (7, 50, 20), (21, 1000, 50)]),
]


def generate() -> list[dict]:
    items, n = [], 0
    for key, topic, fn, params in ARCHES:
        for i, p in enumerate(params, start=1):
            n += 1
            d = fn(*p) if isinstance(p, tuple) else fn(p)
            d.update(arch=key, domain=DOMAIN, topic=topic,
                     id=f"MB-{n:03d}", variant=i, params=list(p))
            items.append(d)
    return items


def to_md(items: list[dict]) -> str:
    L = [f"# {DOMAIN}题库", "",
         f"共 {len(items)} 题；{len(ARCHES)} 类考点 × 12 组参数。参数化生成，答案均由脚本计算。",
         ""]
    cur = None
    for it in items:
        if it["arch"] != cur:
            cur = it["arch"]
            L += ["", f"## {cur}｜{it['topic']}", ""]
        L += [f"### {it['id']}　{it['topic']}", "",
              f"**题目**　{it['question']}", "",
              f"**答案**　{it['answer']}", "",
              f"**推导**　{it['chain']}", "",
              f"**陷阱**　{it['traps']}", ""]
        for w in it["wrong"]:
            L.append(f"- 常见错答：{w}")
        L.append("")
        for f in it["followups"]:
            L.append(f"- 追问：{f}")
        L.append("")
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    items = generate()
    assert len(items) == 300, f"期望 300 题，实际 {len(items)}"
    # ---- 物理合法性断言：不合格参数不许进题库 ----
    probs = []
    for it in items:
        if re.search(r"=\s*[-−]|共 ?[-−]\d|\d+ 个二倍梯度", it["answer"]):
            m = re.search(r"([-−]\d+(\.\d+)?)", it["answer"])
            if m and "-" in it["answer"].split("（")[-1]:
                probs.append((it["id"], "负梯度", it["answer"][:60]))
        if re.search(r"=\s*[-−]\d|[-−]\d+(\.\d+)? ?(d|h|min|个月)", it["answer"]):
            probs.append((it["id"], "负值结果", it["answer"][:60]))
        for m in re.finditer(r"(\d+\.?\d*)%", it["answer"]):
            if float(m.group(1)) > 100.001 and "不可达" not in it["answer"]:
                probs.append((it["id"], ">100%", it["answer"][:60]))
    if probs:
        for pid in probs:
            print("  ✗", pid)
        raise SystemExit(f"参数校验失败：{len(probs)} 处")
    keys = [it["id"] for it in items]
    assert len(set(keys)) == 300, "id 重复"

    if a.check:
        bad = [it["id"] for it in items
               if not all(it.get(k) for k in ("question", "answer", "chain", "traps"))]
        print(f"题数 {len(items)}；考点 {len(ARCHES)}；缺字段 {len(bad)}")
        print(f"判分要点齐全率 {100 * (1 - len(bad) / len(items)):.1f}%")
        for it in items[:3] + items[-2:]:
            print(f"\n[{it['id']}] {it['question']}\n  → {it['answer']}")
        return

    base = pathlib.Path(a.out) if a.out else (
        pathlib.Path(os.environ.get("NANO_EVAL_DIR") or pathlib.Path.home() / ".nano-eval")
        / "bank" / "micro")
    base.mkdir(parents=True, exist_ok=True)
    payload = {"bank": BANK_NAME, "title": BANK_TITLE, "domain": DOMAIN,
               "count": len(items), "arch_count": len(ARCHES), "items": items}
    (base / "bank.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    (base / "bank.md").write_text(to_md(items), encoding="utf-8")
    (base / "usage.json").write_text(json.dumps({"bank": BANK_NAME, "used": {}},
                                                ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"✓ 独立 bank '{BANK_NAME}'：{len(items)} 题 → {base / 'bank.json'}")
    print(f"✓ 可读版 → {base / 'bank.md'}")
    print(f"✓ 用量记录（独立） → {base / 'usage.json'}")
    print(f"  量子题库保持不动：{base.parent / 'bank.json'}")


if __name__ == "__main__":
    main()