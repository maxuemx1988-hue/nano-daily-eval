# -*- coding: utf-8 -*-
"""题库公共件：常数、数字格式化、记录结构。"""
import math

H = 6.62607015e-34
HBAR = 1.054571817e-34
C = 299792458.0
G = 9.80665
OMEGA_E = 7.292115e-5   # 地球自转角速度 rad/s

SUP = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")


def sci(x, nd=2):
    """1.089e-18 -> 1.1×10⁻¹⁸"""
    if x == 0:
        return "0"
    e = int(math.floor(math.log10(abs(x))))
    m = x / 10 ** e
    if round(m, nd - 1) >= 10:
        m, e = m / 10, e + 1
    return f"{m:.{nd - 1}f}×10{str(e).translate(SUP)}"


def num(x, nd=3):
    """nd = 小数位数；只在存在小数点时才去掉尾随零，绝不吃掉整数的零。"""
    s = f"{x:,.{nd}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def rec(arch, domain, topic, question, answer, chain, traps, wrong, followups):
    return {"arch": arch, "domain": domain, "topic": topic, "question": question,
            "answer": answer, "chain": chain, "traps": traps,
            "wrong": list(wrong), "followups": list(followups)}


def db(x):
    """线性倍率 -> dB"""
    return 10 * math.log10(x)


def lin(d):
    return 10 ** (d / 10)
