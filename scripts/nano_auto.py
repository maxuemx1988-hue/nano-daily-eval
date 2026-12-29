#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Nano「AI求解测验」无人值守自动化引擎 v3（已按真实 DOM 校准）。

实测页面结构（https://nano-beta.zero2x.org.cn/model-evaluation）
  - 入口：门户首页点「AI求解测验」→ /model-evaluation
  - 新题：点左侧「新建评测」→ 输入框 textarea[placeholder="请输入你想评测的问题"]
          → 发送按钮 button.rounded-full（输入框右侧）
  - 双栏：div.flex.gap-5.mb-2 的 2 个子节点 = 模型 A（左）/ B（右）
  - 投票：回答完成后出现 4 个按钮「A 更好 / 都好 / 都不好 / B 更好」
  - 投票后栏头揭晓模型名（如 deepseek-v4.1-...）
  - 侧栏：每次提交生成「评测任务 MM-DD HH:MM:SS」，用它回访历史任务

分工：脚本=手（投喂/抓取/点击），Agent=脑（对照判分要点裁决）。

子命令
  login / state / discover / doctor   环境与登录
  ask       每道题点「新建评测」投喂，抓取 A/B 回答 → runs/<date>/qN.json
  vote      按 verdicts.json 回访对应任务并投票
  reveal    投票后抓取揭晓的模型名，补写 results
  report    生成日报
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]

URL = "https://nano-beta.zero2x.org.cn/"
EVAL_URL = URL.rstrip("/") + "/model-evaluation"
HERE = pathlib.Path(__file__).resolve().parent

VOTE_LABELS = {"A": "A 更好", "both-good": "都好", "both-bad": "都不好", "B": "B 更好"}

# 平台文案会改版：兼容「新建评测」(旧) 与「新建」(新)
NEW_EVAL_RE = re.compile(r"^新建评测?$")

# 平台在模型超时/失败时展示这类文案；按用户要求：直接新开评测任务重试
# 页面仍在生成时的标志（用于避免把"慢"误判成"死"）
GENERATING_PAT = re.compile(r"正在生成|生成中|思考中|停止生成|Stop generating")
FAIL_PAT = re.compile(r"因失败未判定|请求超时|请求失败|网络错误|服务异常|生成失败|模型异常|模型服务暂时|请稍后重试")
MODEL_PAT = re.compile(r"([a-z][a-z0-9._-]*(?:deepseek|claude|gemini|qwen|glm|gpt|openai|doubao|kimi|minimax|internlm|ernie|hunyuan|vibresearch)[a-z0-9._-]*)", re.I)


# ---------------------------------------------------------------- paths

def data_dir() -> pathlib.Path:
    p = os.environ.get("NANO_EVAL_DIR")
    d = pathlib.Path(p).expanduser() if p else pathlib.Path.home() / ".nano-eval"
    for sub in ("daily", "runs", "shots", "logs"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    return d


def today(s: str | None = None) -> str:
    if not s or s == "today":
        import datetime as dt
        return dt.date.today().isoformat()
    return s


def run_dir(date: str) -> pathlib.Path:
    d = data_dir() / "runs" / date
    d.mkdir(parents=True, exist_ok=True)
    return d


def notify(msg: str, level: str = "warn") -> None:
    print(f"[{level}] {msg}", flush=True)
    d = data_dir()
    if level == "error":
        (d / "NEED_ATTENTION.txt").write_text(
            f"{time.strftime('%Y-%m-%d %H:%M:%S')}\n{msg}\n", encoding="utf-8")
    with (d / "logs" / "auto.log").open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{level}] {msg}\n")
    if level == "error" and sys.platform.startswith("win"):
        try:
            import subprocess
            subprocess.run(["msg", "*", f"[Nano自动打卡] {msg[:180]}"],
                           capture_output=True, timeout=8)
        except Exception:
            pass


# ---------------------------------------------------------------- browser

def kill_stale(prof: pathlib.Path) -> int:
    """杀掉占用本 skill 专用 profile 的僵尸 Chrome（上次任务被杀时会残留）。"""
    if not sys.platform.startswith("win"):
        return 0
    try:
        import subprocess
        ps = ("Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
              f"Where-Object {{ $_.CommandLine -like '*{prof}*' }} | "
              "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, timeout=30)
        for lock in ("SingletonLock", "lockfile", "SingletonCookie", "SingletonSocket"):
            try:
                (prof / lock).unlink()
            except OSError:
                pass
        return 1
    except Exception:
        return 0


def launch(headless: bool = False):
    from playwright.sync_api import sync_playwright
    prof = data_dir() / "chrome-profile"
    prof.mkdir(parents=True, exist_ok=True)
    kill_stale(prof)
    pw = sync_playwright().start()
    ctx = pw.chromium.launch_persistent_context(
        user_data_dir=str(prof), headless=headless, channel="chrome",
        viewport={"width": 1500, "height": 950},
        args=["--no-first-run", "--no-default-browser-check",
              "--disable-blink-features=AutomationControlled",
              "--profile-directory=Default"],
    )
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.set_default_timeout(20000)
    return pw, ctx, page


def shot(page, name: str) -> str:
    p = data_dir() / "shots" / f"{time.strftime('%Y%m%d-%H%M%S')}_{name}.png"
    try:
        page.screenshot(path=str(p))
    except Exception:
        pass
    return str(p)


# ---------------------------------------------------------------- JS

JS_STATE = "() => ({url: location.href, title: document.title, body: (document.body?document.body.innerText:'').slice(0,4000)})"

JS_MARK_COMPOSER = r"""
() => {
  document.querySelectorAll('[data-nano]').forEach(e => e.removeAttribute('data-nano'));
  const cands = [...document.querySelectorAll('textarea,[contenteditable="true"],[role="textbox"]')]
    .filter(el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
      return r.width > 60 && r.height > 12 && s.visibility !== 'hidden' && s.display !== 'none'; });
  if (!cands.length) return null;
  cands.sort((a,b) => { const ra=a.getBoundingClientRect(), rb=b.getBoundingClientRect();
    return rb.width*rb.height - ra.width*ra.height; });
  cands[0].setAttribute('data-nano','composer');
  const r = cands[0].getBoundingClientRect();
  return {ph: cands[0].getAttribute('placeholder')||'', x:Math.round(r.x), y:Math.round(r.y)};
}
"""

# 双栏容器：取最后一轮（最新）的 div.flex.gap-5.mb-2，两个子节点即 A/B
JS_PANES = r"""
() => {
  const ok = el => {
    const c = typeof el.className === 'string' ? el.className : '';
    return el.children.length === 2 && /(^|\s)gap-5(\s|$)/.test(c) && /mb-2/.test(c);
  };
  const boxes = [...document.querySelectorAll('div')].filter(ok);
  if (!boxes.length) return null;
  const box = boxes[boxes.length - 1];
  return [...box.children].map(p => {
    const hdr = p.children[0] ? (p.children[0].innerText || '').trim().replace(/\s+/g,' ') : '';
    const body = p.innerText || '';
    return {header: hdr.slice(0,120), head200: body.trim().slice(0,200), text: body.trim()};
  });
}
"""

JS_VOTE_BTNS = r"""
() => [...document.querySelectorAll('button')]
  .map(b => { const t = (b.innerText||'').trim(); const r = b.getBoundingClientRect();
    return {t, dis: b.disabled, x: Math.round(r.x), y: Math.round(r.y),
            w: Math.round(r.width), h: Math.round(r.height)}; })
  .filter(b => /^(A 更好|都好|都不好|B 更好)$/.test(b.t))
"""

JS_MARK_NEW = r"""
() => {
  // 兼容平台改版：「新建评测」(旧) / 「新建」(新)；选侧栏内、位置最靠上的候选
  const cands = [...document.querySelectorAll('button,a,div[role="button"]')].filter(el => {
    const t = (el.innerText || '').trim();
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    return /^新建/.test(t) && t.length <= 6 && r.width > 8 && r.height > 8 &&
           st.visibility !== 'hidden' && st.display !== 'none' && r.x < 320;
  });
  if (!cands.length) return null;
  cands.sort((a, b) => a.getBoundingClientRect().y - b.getBoundingClientRect().y);
  const el = cands[0];
  el.setAttribute('data-nano', 'new-eval');
  const r = el.getBoundingClientRect();
  return {text: (el.innerText || '').trim(), x: Math.round(r.x), y: Math.round(r.y)};
}
"""

JS_SIDEBAR = r"""
() => {
  const out = [], seen = new Set();
  const clean = (raw) => {
    let t = (raw || '').replace(/\s+/g, ' ').trim();
    // 新版侧栏标题是跑马灯：同一标题在 DOM 里重复两份（可能用空格/换行/无分隔）→ 去重
    if (t.length >= 8 && t.length % 2 === 0) {
      const half = t.slice(0, t.length / 2);
      if (half === t.slice(t.length / 2)) return half;
    }
    for (let i = 1; i < t.length - 1; i++) {
      const left = t.slice(0, i).trim();
      if (left.length >= 6 && left === t.slice(i).trim()) return left;
    }
    return t;
  };
  const add = (t) => { if (t && !seen.has(t)) { seen.add(t); out.push(t); } };
  const oldRe = /^(评测任务|任务)\s*\d{1,2}-\d{1,2}/;
  const skip = new Set(['返回工作台', '新建', '新建评测', 'AI求解', '语料检验', '历史任务', '创建中…', '创建中...']);
  for (const el of document.querySelectorAll('a,button,div[class*="cursor-pointer"]')) {
    const raw = el.innerText || '';
    if (!raw) continue;
    const t = clean(raw);
    if (oldRe.test(t)) { add(t); continue; }
    // 新版：侧栏任务条目 <a class="... rounded-xl ...">，文本=题目标题
    if (el.tagName === 'A') {
      const cls = typeof el.className === 'string' ? el.className : '';
      if (/rounded-xl|session-title/.test(cls) && t.length >= 10 && t.length <= 120 && !skip.has(t)) add(t);
    }
  }
  return out;
}
"""

JS_DIALOG = r"""
() => {
  const d = [...document.querySelectorAll('[role=dialog],div[class*="modal"],div[class*="Dialog"]')]
    .filter(el => (el.innerText||'').length > 10);
  return d.length ? {text: d[d.length-1].innerText.slice(0,600),
                     hasTextarea: !!d[d.length-1].querySelector('textarea,[contenteditable="true"]')} : null;
}
"""

JS_QUESTION = r"""
() => {
  const ok = el => {
    const c = typeof el.className === 'string' ? el.className : '';
    return el.children.length === 2 && /(^|\s)gap-5(\s|$)/.test(c) && /mb-2/.test(c);
  };
  const boxes = [...document.querySelectorAll('div')].filter(ok);
  if (!boxes.length) return '';
  const box = boxes[boxes.length - 1];
  const prev = box.previousElementSibling;
  return prev ? (prev.innerText || '').trim().slice(0, 1200) : '';
}
"""

JS_INPUTS = r"""
() => [...document.querySelectorAll('input,textarea,[contenteditable="true"]')].map(el=>{
  const r = el.getBoundingClientRect();
  return {tag:el.tagName.toLowerCase(), type:el.type||'', ph:el.getAttribute('placeholder')||'',
          vis: r.width>2, x:Math.round(r.x), y:Math.round(r.y)};})
"""


# ---------------------------------------------------------------- 登录

def read_credentials() -> tuple[str, str] | None:
    cand = []
    if os.environ.get("NANO_KEY_FILE"):
        cand.append(pathlib.Path(os.environ["NANO_KEY_FILE"]))
    cand += [data_dir() / "key.txt", HERE.parent / "key.txt", pathlib.Path.cwd() / "key.txt"]
    for fp in cand:
        if not fp.exists():
            continue
        txt = fp.read_text(encoding="utf-8", errors="ignore")

        def grab(*pats):
            for p in pats:
                m = re.search(p, txt, flags=re.M)
                if m:
                    return m.group(1).strip().strip("\"'")
            return ""
        user = grab(r"(?:账号|帐号|用户名|邮箱|account|user)\s*[：:=]\s*(\S+)")
        pwd = grab(r"(?:密码|口令|password|pass|pwd)\s*[：:=]\s*(\S+)")
        if user and pwd:
            return user, pwd
    return None


def read_model_cfg() -> dict:
    """从 key.txt 的「模型调用」段读 url / key / model（也支持环境变量覆盖）。"""
    cfg = {"url": os.environ.get("NANO_LLM_URL", ""),
           "key": os.environ.get("NANO_LLM_KEY", ""),
           "model": os.environ.get("NANO_LLM_MODEL", "")}
    cand = []
    if os.environ.get("NANO_KEY_FILE"):
        cand.append(pathlib.Path(os.environ["NANO_KEY_FILE"]))
    cand += [data_dir() / "key.txt", HERE.parent / "key.txt", pathlib.Path.cwd() / "key.txt"]
    for fp in cand:
        if not fp.exists():
            continue
        txt = fp.read_text(encoding="utf-8", errors="ignore")
        for k, pat in (("url", r"url\s*[：:]\s*(\S+)"),
                       ("key", r"key\s*[：:]\s*(\S+)"),
                       ("model", r"model\s*[：:]\s*(\S+)")):
            if cfg[k]:
                continue
            m = re.search(pat, txt, flags=re.I | re.M)
            if m:
                cfg[k] = m.group(1).strip().strip("\"'")
        if all(cfg.values()):
            break
    return cfg


def llm_chat(cfg: dict, messages: list[dict], timeout: int = 180,
             retries: int = 5, max_tokens: int = 4000) -> str:
    """OpenAI 兼容 /chat/completions；遇 429/超时指数退避重试；被截断则加大预算重来。

    注意 reasoning 模型（如 DeepSeek-V4.1-Flash）的 reasoning_tokens 计入 completion_tokens，
    预算给小了会把正文 JSON 截断，所以默认给 4000 并检测 finish_reason='length'。
    """
    import urllib.error
    import urllib.request
    url = cfg["url"].rstrip("/") + "/chat/completions"
    last = ""
    for i in range(retries):
        body = json.dumps({"model": cfg["model"], "messages": messages,
                           "temperature": 0, "max_tokens": max_tokens}).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + cfg["key"]})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.loads(r.read().decode("utf-8"))
            ch = d["choices"][0]
            content = ch["message"].get("content") or ""
            if ch.get("finish_reason") == "length":
                max_tokens = min(max_tokens * 2, 12000)
                last = f"输出被截断，加到 max_tokens={max_tokens} 重试"
                print(f"    [retry] {last}", flush=True)
                continue
            return content
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "ignore")[:200]
            except Exception:
                pass
            last = f"HTTP {e.code} {detail}"
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(min(6 * (i + 1), 40))
                continue
            break
        except Exception as e:  # 超时/连接
            last = f"{type(e).__name__}: {e}"
            time.sleep(min(6 * (i + 1), 40))
    raise RuntimeError(f"LLM 调用失败：{last}")


def mask(s: str) -> str:
    return s[0] + "*" * max(1, len(s) - 2) + s[-1] if len(s) > 2 else "*" * len(s)


def auto_login(page, user: str, pwd: str, timeout: int = 90) -> bool:
    for t in ("密码登录", "账号密码登录"):
        try:
            page.get_by_text(t, exact=True).first.click(timeout=4000)
            break
        except Exception:
            continue
    page.wait_for_timeout(1200)
    acc = None
    for spec in (r"请输入邮箱地址或手机号", r"邮箱", r"手机号", r"账号"):
        try:
            loc = page.get_by_placeholder(re.compile(spec)).first
            if loc.count() and loc.is_visible():
                acc = loc
                break
        except Exception:
            continue
    if acc is None:
        ins = page.locator("input[type=text]:visible")
        acc = ins.first if ins.count() else None
    pwdloc = page.locator("input[type=password]:visible").first
    if acc is None or pwdloc.count() == 0:
        notify("自动登录：找不到账号/密码框", "error")
        return False
    acc.click(); acc.fill(""); acc.type(user, delay=20)
    pwdloc.click(); pwdloc.fill(""); pwdloc.type(pwd, delay=20)
    page.wait_for_timeout(400)
    for name in ("^登录$", "登录"):
        try:
            page.get_by_role("button", name=re.compile(name)).first.click(timeout=4000)
            break
        except Exception:
            continue
    dl = time.time() + timeout
    while time.time() < dl:
        page.wait_for_timeout(1500)
        try:
            st = page.evaluate(JS_STATE)
        except Exception:
            continue
        if "auth-cn.zero2x.org" not in st["url"]:
            return True
        if re.search(r"密码错误|账号或密码|不存在|锁定|频繁|验证码错误", st["body"]):
            notify("自动登录失败：" + re.sub(r"\s+", " ", st["body"])[:80], "error")
            return False
    return False


def ensure_login(page, creds, timeout=90) -> bool:
    page.goto(URL, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(2000)
    st = page.evaluate(JS_STATE)
    if "auth-cn.zero2x.org" not in st["url"]:
        return True
    if not creds:
        notify("登录态失效且无 key.txt 凭据", "error")
        return False
    notify("登录态失效，用 key.txt 自动重登…", "warn")
    return auto_login(page, *creds, timeout=timeout)


def cmd_login(a) -> None:
    creds = None if a.manual else read_credentials()
    headless = a.headless or (bool(creds) and not a.watch)
    print("=" * 72, flush=True)
    print(f"自动登录：账号 {mask(creds[0])}（密码已隐藏）" if creds else
          "无 key.txt 凭据：请在窗口内手动登录（短信验证码）", flush=True)
    print("=" * 72, flush=True)
    pw, ctx, page = launch(headless=headless)
    ok = False
    try:
        ok = ensure_login(page, creds, a.timeout)
        if ok:
            page.goto(EVAL_URL, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(3000)
            print("✓ 登录成功：", page.url, flush=True)
        shot(page, "login_" + ("ok" if ok else "fail"))
    finally:
        ctx.close(); pw.stop()
    if ok:
        try:
            (data_dir() / "NEED_ATTENTION.txt").unlink()
        except FileNotFoundError:
            pass
    sys.exit(0 if ok else 2)


# ---------------------------------------------------------------- 题集

def parse_questions(path: pathlib.Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"^##\s*题\s*(\d+)\s*[｜|]\s*(.+)$", text, flags=re.M)
    out = []
    for i in range(1, len(parts), 3):
        n, title, body = int(parts[i]), parts[i + 1].strip(), parts[i + 2]
        out.append({"n": n, "title": title,
                    "question": field(body, "题目"), "keys": field(body, "判分要点")})
    return out


def field(body: str, name: str) -> str:
    m = re.search(rf"\*\*{name}[^*]*\*\*\s*\n(.*?)(?=\n\*\*|\Z)", body, flags=re.S)
    if not m:
        return ""
    lines = [re.sub(r"^\s*(>\s?|-\s+)", "", ln).rstrip() for ln in m.group(1).strip("\n").split("\n")]
    return "\n".join(lines).strip()


def find_daily(date: str, domain: str = "") -> pathlib.Path | None:
    cand = sorted((data_dir() / "daily").glob(f"{date}_*.md"))
    if domain:
        cand = [c for c in cand if domain in c.name] or cand
    return cand[0] if cand else None


# ---------------------------------------------------------------- 页面动作

def goto_eval(page, creds) -> bool:
    if not ensure_login(page, creds):
        return False
    page.goto(EVAL_URL, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3500)
    for _ in range(3):
        if page.evaluate(JS_MARK_COMPOSER) is not None:
            return True
        # 页面默认打开历史任务时没有输入框 → 点「新建评测」
        try:
            click_new_eval(page, timeout=6000)
            page.wait_for_timeout(2500)
        except Exception:
            page.wait_for_timeout(2000)
    if page.evaluate(JS_MARK_COMPOSER) is None:
        notify("未找到评测输入框（新建评测也未出现输入区）", "error")
        return False
    return True


def new_eval(page) -> bool:
    try:
        click_new_eval(page, timeout=8000)
        page.wait_for_timeout(2500)
        return page.evaluate(JS_MARK_COMPOSER) is not None
    except Exception as e:
        notify(f"点「新建评测」失败：{e}", "error")
        return False


def click_new_eval(page, timeout: int = 8000) -> bool:
    """点左侧「新建」（旧版为「新建评测」）。返回是否点成功。"""
    info = page.evaluate(JS_MARK_NEW)
    if not info:
        return False
    try:
        page.locator('[data-nano=new-eval]').first.click(timeout=timeout)
        return True
    except Exception:
        try:
            page.mouse.click(info["x"] + 4, info["y"] + 4)
            return True
        except Exception:
            return False


def send_question(page, text: str) -> bool:
    if page.evaluate(JS_MARK_COMPOSER) is None:
        return False
    loc = page.locator("[data-nano=composer]").first
    loc.click(timeout=10000)
    loc.fill(text)
    page.wait_for_timeout(500)
    # 发送按钮：输入框右侧的 rounded-full button
    cand = page.evaluate(r"""() => [...document.querySelectorAll('button')].map(b=>{
        const r=b.getBoundingClientRect();
        return {cls:(typeof b.className==='string'?b.className:''),dis:b.disabled,
                x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),h:Math.round(r.height)}})
        .filter(b=>b.cls.includes('rounded-full') && b.y>500 && !b.dis)""")
    if cand:
        b = max(cand, key=lambda c: c["x"])
        page.mouse.click(b["x"] + b["w"] / 2, b["y"] + b["h"] / 2)
        return True
    page.keyboard.press("Enter")
    return True


def wait_panes(page, deadline_s: int = 480, quiet: int = 5, stall_polls: int = 24):
    """返回 (panes, status)。status: ok / fail / timeout。

    完成：两栏正文都 >120 字且字数 quiet 次采样不变。
    失败：出现「因失败未判定 / 请求超时」等 → 立刻返回 fail（外层直接新开评测重试）。
    """
    t0 = time.time()
    last, stable = -1, 0
    while time.time() - t0 < deadline_s:
        page.wait_for_timeout(2500)
        panes = page.evaluate(JS_PANES) or []
        cur = sum(len(p["text"]) for p in panes)
        stable = stable + 1 if cur == last and cur > 0 else 0
        last = cur
        el = int(time.time() - t0)
        print(f"    …{el:>3}s  len={cur} stable={stable}", flush=True)

        blob = " ".join(p["text"] for p in panes)
        body = page.evaluate("() => document.body.innerText.slice(0,8000)")
        if FAIL_PAT.search(blob) or FAIL_PAT.search(body):
            print("    ✗ 检测到失败/超时（本轮结果因失败未判定）", flush=True)
            return panes, "fail"
        if len(panes) >= 2 and all(len(p["text"]) > 120 for p in panes) and stable >= quiet:
            return panes, "ok"
        # 单侧停滞：一栏已答完，另一栏长期只有占位符。
        # ⚠ 必须排除「仍在生成」：推理模型（DeepSeek-V4.1 等）单侧可能要 5-12 分钟，
        #   盲目判 stalled 会误杀，并把任务白白记为失败。只有页面不再显示生成中才认。
        if len(panes) >= 2 and stable >= stall_polls:
            big = max(len(p["text"]) for p in panes)
            small = min(len(p["text"]) for p in panes)
            generating = bool(GENERATING_PAT.search(body)) or bool(GENERATING_PAT.search(blob))
            if generating:
                if el % 60 < 3:
                    print(f"    …单侧仍慢（{big}/{small} 字），页面显示生成中，继续等", flush=True)
            elif big > 200 and small < 60 and el > 120:
                print(f"    ✗ 单侧停滞（{big} 字 / {small} 字，页面已无生成中标志），判定失败", flush=True)
                return panes, "stalled"
    return page.evaluate(JS_PANES) or [], "timeout"


def sidebar_labels(page) -> list[str]:
    return page.evaluate(JS_SIDEBAR) or []


def find_new_label(page, seen: set[str], tries: int = 8, gap_ms: int = 2000) -> str:
    """提交后侧栏新条目会先渲染成『创建中…』，任务标签要过几秒才出现 → 轮询等它。"""
    for _ in range(max(1, tries)):
        fresh = [x for x in sidebar_labels(page) if x not in seen]
        if fresh:
            return fresh[-1]
        page.wait_for_timeout(gap_ms)
    return ""


JS_SIDEBAR_POINT = r"""
(lab) => {
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  const vis = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const els = [...document.querySelectorAll('a,button,div[class*="cursor-pointer"]')];
  for (const el of els) {
    if (!vis(el)) continue;
    const t = norm(el.innerText);
    if (!t) continue;
    // 条目标题可能是「标题 标题」（跑马灯两份）→ 用 startsWith 容错
    if (t === lab || (t.startsWith(lab) && t.length <= lab.length * 2 + 4)) {
      const r = el.getBoundingClientRect();
      if (r.width < 20 || r.height < 10) continue;
      return {x: Math.round(r.x + Math.min(60, r.width / 2)), y: Math.round(r.y + r.height / 2)};
    }
  }
  return null;
}
"""


def click_sidebar_label(page, label: str, settle_ms: int = 3000) -> bool:
    """点选侧栏任务条目。

    新版侧栏标题是跑马灯动画（hover/选中时位移），Playwright 的 click 会因
    “元素不稳定”一直等到超时 → 改为取条目外框坐标直接鼠标点击。
    """
    pt = page.evaluate(JS_SIDEBAR_POINT, label)
    if not pt:
        print(f"    [warn] 侧栏找不到条目：{label}", flush=True)
        return False
    page.mouse.click(pt["x"], pt["y"])
    page.wait_for_timeout(settle_ms)
    return True


def _norm_qtext(t: str) -> str:
    return re.sub(r"\s+", "", t or "")


def recover_label_by_question(page, question: str, exclude=(), limit: int = 12) -> str:
    """标签不可用时的兜底：拿题面去侧栏条目里比对，命中就回填标签（不新提问）。

    侧栏条目有两种形态：旧版 `任务 MM-DD HH:MM:SS`、新版 `题目标题`（平台自动生成，
    与题集里的 title/question 字面不同），所以先做字符串快配，再逐条点开用 JS_QUESTION 比对。
    """
    qn = _norm_qtext(question)[:40]
    if len(qn) < 12:
        return ""
    labs = [x for x in sidebar_labels(page) if x not in exclude]
    for lab in labs[:limit]:
        ln = _norm_qtext(lab)
        if ln[:20] and ln[:20] in qn:
            return lab
    for lab in labs[:limit]:
        r = read_task(page, lab, settle_ms=1200)
        if qn in _norm_qtext(r.get("question", "")):
            return lab
    return ""


# ---------------------------------------------------------------- ask

def ledger_path(date: str) -> pathlib.Path:
    return run_dir(date) / "asks.jsonl"


def ledger_all(date: str) -> list[dict]:
    fp = ledger_path(date)
    if not fp.exists():
        return []
    out = []
    for ln in fp.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if ln:
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                pass
    return out


def ledger_add(date: str, rec: dict) -> None:
    with ledger_path(date).open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- state 账本
# runs/<date>/state.json 是唯一的"题目状态真相"：
#   q.<n> = {captured: ok|fail|stalled|timeout|"", label, judged, winner, voted, ts}
# 任何脚本只改这里；status / vote / report 都从它派生，杜绝"ok 但没投票"被静默漏掉。

def state_path(date: str) -> pathlib.Path:
    return run_dir(date) / "state.json"


def state_load(date: str) -> dict:
    fp = state_path(date)
    if fp.exists():
        try:
            st = json.loads(fp.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            st = {}
    else:
        st = {}
    st.setdefault("date", date)
    st.setdefault("q", {})
    b = st.setdefault("budget", {})
    b.setdefault("new_tasks_used", 0)
    b.setdefault("max_new_tasks", 12)
    return st


def state_save(date: str, st: dict) -> None:
    state_path(date).write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def state_set(date: str, n: int, **kv) -> dict:
    st = state_load(date)
    rec = st["q"].setdefault(str(n), {})
    rec.update({k: v for k, v in kv.items() if v is not None})
    rec.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%S"))
    state_save(date, st)
    return st


def state_sync(date: str) -> dict:
    """从磁盘事实（qN.json / verdicts.json / results.jsonl）重建状态，幂等。"""
    st = state_load(date)
    rd = run_dir(date)
    # 抓取
    for fp in sorted(rd.glob("q[0-9]*.json")):
        n = int(re.sub(r"\D", "", fp.stem))
        try:
            r = json.loads(fp.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        rec = st["q"].setdefault(str(n), {})
        rec["captured"] = r.get("status", "")
        rec["label"] = r.get("task_label", rec.get("label", ""))
        rec["title"] = r.get("title", rec.get("title", ""))
        rec.setdefault("voted", False)
    # 裁决
    vp = rd / "verdicts.json"
    if vp.exists():
        try:
            raw = json.loads(vp.read_text(encoding="utf-8"))
            vs = raw.get("verdicts", raw) if isinstance(raw, dict) else raw
            for v in vs:
                rec = st["q"].setdefault(str(int(v["n"])), {})
                rec["judged"] = v.get("winner", "")
                rec["note"] = v.get("note", "")
                if v.get("correct_answer"):
                    rec["correct_answer"] = v["correct_answer"]
                rec.setdefault("voted", False)
        except Exception:
            pass
    # 投票回执
    fp = data_dir() / "results.jsonl"
    if fp.exists():
        for ln in fp.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except json.JSONDecodeError:
                continue
            if r.get("date") != date:
                continue
            rec = st["q"].setdefault(str(int(r["q"])), {})
            rec["voted"] = True
            rec["winner"] = r.get("winner", rec.get("judged", ""))
            rec["voted_ts"] = r.get("ts", "")
            rec["A_model"] = r.get("A_model", "")
            rec["B_model"] = r.get("B_model", "")
    state_save(date, st)
    return st


def read_task(page, label: str, settle_ms: int = 4000) -> dict:
    """打开侧栏某条评测任务，读回：用户提问 / 两栏内容。"""
    if not click_sidebar_label(page, label, settle_ms=settle_ms):
        return {}
    q = page.evaluate(JS_QUESTION)
    panes = page.evaluate(JS_PANES) or []
    A = panes[0]["text"] if len(panes) > 0 else ""
    B = panes[1]["text"] if len(panes) > 1 else ""
    blob = (A + " " + B).strip()
    state = "empty"
    if FAIL_PAT.search(blob):
        state = "fail"
    elif len(A) > 120 and len(B) > 120:
        state = "ok"
    elif re.search(r"正在生成|生成中", blob):
        state = "generating"
    return {"label": label, "question": q, "A": A, "B": B, "state": state}


def match_n(question_text: str, qs: list[dict]) -> int | None:
    """把任务里的提问匹配回题集题号（前 60 字归一化后比对）。"""
    def norm(t):
        return re.sub(r"\s+", "", t)[:60]
    qn = norm(question_text)
    if len(qn) < 12:
        return None
    for q in qs:
        if norm(q["question"])[:40] and norm(q["question"])[:40] in qn:
            return q["n"]
    return None


def cmd_scan(a) -> None:
    """扫描侧栏历史任务 → 建 ledger，并把已答完的保存成 qN.json（不产生任何新提问）。"""
    creds = read_credentials()
    date = today(a.date)
    qp = pathlib.Path(a.file) if a.file else find_daily(date, a.domain)
    if not qp:
        notify(f"找不到 {date} 的题集", "error"); sys.exit(2)
    qs = parse_questions(qp)
    pw, ctx, page = launch(headless=a.headless)
    rd = run_dir(date)
    try:
        if not goto_eval(page, creds):
            sys.exit(3)
        labels = sidebar_labels(page)
        print(f"侧栏 {len(labels)} 条任务，开始扫描（不新提问）…", flush=True)
        best: dict[int, dict] = {}
        for lab in labels[: a.limit]:
            r = read_task(page, lab, a.settle)
            n = match_n(r.get("question", ""), qs)
            if n is None:
                print(f"  {lab}: 未匹配到题集", flush=True); continue
            print(f"  {lab} → 题{n}  {r['state']}  A{len(r['A'])}/B{len(r['B'])}", flush=True)
            PRI = {"ok": 3, "generating": 2, "empty": 1, "fail": 0}
            old = best.get(n)
            # 优先用【已答完】的任务；同等级才取更新的（侧栏按时间倒序遍历）
            if old is None or PRI.get(r["state"], 0) > PRI.get(old["state"], 0):
                best[n] = r
        for n, r in sorted(best.items()):
            q = next(x for x in qs if x["n"] == n)
            fp = rd / f"q{n}.json"
            if r["state"] == "ok" and (not fp.exists() or json.loads(
                    fp.read_text(encoding="utf-8")).get("status") != "ok"):
                rec = {"date": date, "n": n, "title": q["title"], "question": q["question"],
                       "keys": q["keys"], "task_label": r["label"], "A": r["A"], "B": r["B"],
                       "A_head": r["A"][:200], "B_head": r["B"][:200],
                       "attempts": 0, "status": "ok", "source": "scan"}
                fp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
                print(f"✓ 题{n} 已用历史任务 {r['label']} 存档（未新提问）", flush=True)
            elif r["state"] == "ok" and fp.exists():
                # 已存档但缺任务标签（提交时侧栏还是“创建中…”）→ 补全，便于后续投票
                try:
                    rec = json.loads(fp.read_text(encoding="utf-8"))
                except Exception:
                    rec = {}
                if rec.get("status") == "ok" and not rec.get("task_label"):
                    rec["task_label"] = r["label"]
                    fp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
                    state_set(date, n, label=r["label"])
                    print(f"↻ 题{n} 补全任务标签：{r['label']}", flush=True)
            ledger_add(date, {"n": n, "label": r["label"], "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                              "phase": r["state"], "src": "scan"})
        report_quick(date)
    finally:
        ctx.close(); pw.stop()


def cmd_ask(a) -> None:
    """提问/等待/抓取。铁律：**平台未明确失败前绝不再提一次**，优先复用已有任务。"""
    creds = read_credentials()
    date = today(a.date)
    qp = pathlib.Path(a.file) if a.file else find_daily(date, a.domain)
    if not qp or not qp.exists():
        notify(f"找不到 {date} 的题集", "error"); sys.exit(2)
    qs = [q for q in parse_questions(qp)
          if not re.search(r"测试题|校准测试", q["question"])]
    if a.only:
        want = {int(x) for x in a.only.split(",")}
        qs = [q for q in qs if q["n"] in want]
    if a.limit:
        qs = qs[:a.limit]

    pw, ctx, page = launch(headless=a.headless)
    rd = run_dir(date)
    try:
        if not goto_eval(page, creds):
            sys.exit(3)
        print(f"✓ 已进入评测页；本批 {len(qs)} 题", flush=True)
        for q in qs:
            n = q["n"]
            fp = rd / f"q{n}.json"
            if fp.exists() and not a.force:
                prev = json.loads(fp.read_text(encoding="utf-8"))
                if prev.get("status") == "ok":
                    print(f"  题{n} 已成功抓取，跳过", flush=True)
                    continue
            print(f"\n▶ 题{n}｜{q['title'][:54]}", flush=True)

            # 1) 先找可复用的历史任务（不新提问）
            reuse = None
            for e in reversed(ledger_all(date)):
                if e.get("n") != n:
                    continue
                if e.get("phase") == "dead":
                    break  # 本题更早的任务已作废（补缺模式），不再复用
                if e.get("phase") in ("generating", "ok", "submitted") and e.get("label"):
                    reuse = e
                    break
            panes, status, label = [], "fail", ""
            if reuse and not a.force:
                print(f"  发现历史提交 {reuse['label']}（{reuse['phase']}），先读它，不重复提问", flush=True)
                r = read_task(page, reuse["label"])
                if r.get("state") == "ok":
                    panes, status, label = [], "ok", reuse["label"]
                    rec = {"date": date, "n": n, "title": q["title"], "question": q["question"],
                           "keys": q["keys"], "task_label": label, "A": r["A"], "B": r["B"],
                           "A_head": r["A"][:200], "B_head": r["B"][:200],
                           "attempts": 0, "status": "ok", "source": "reuse"}
                    fp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
                    print(f"  ✓ 复用成功 A{len(r['A'])}/B{len(r['B'])}", flush=True)
                    continue
                if r.get("state") == "generating":
                    print("  该任务仍在生成，继续等它（不新提问）", flush=True)
                    panes, status = wait_panes(page, a.timeout)
                    label = reuse["label"]
                    if status == "ok":
                        save_ok(rd, date, q, label, panes)
                        continue
                    if not a.retry_pending:
                        print(f"  等待结束，状态 {status}：不再重复提问，标记待复核", flush=True)
                        save_pending(rd, date, q, label, panes, status)
                        continue
                    print(f"  等待结束，状态 {status}：补缺模式 → 该任务作废，冷却后新开评测重提", flush=True)
                    ledger_add(date, {"n": n, "label": label, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                      "phase": "dead", "src": "ask"})
                    save_pending(rd, date, q, label, panes, status)
                    reuse = None
                    time.sleep(a.cooldown)
                elif a.retry_pending:
                    print(f"  历史任务状态 {r.get('state')}（不可复用）：补缺模式 → 冷却后新开评测重提", flush=True)
                    ledger_add(date, {"n": n, "label": reuse["label"], "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                      "phase": "dead", "src": "ask"})
                    reuse = None
                    time.sleep(a.cooldown)
                else:
                    print(f"  历史任务状态 {r.get('state')}：不复用也不重提，标记待复核", flush=True)
                    save_pending(rd, date, q, reuse["label"], panes, status)
                    continue

            # 2) 需要新提问（仅当无在途任务）——受全天花配额约束
            stb = state_load(date)
            if stb["budget"]["new_tasks_used"] >= stb["budget"]["max_new_tasks"]:
                notify(f"题{n} 未提交：今日新评测配额已用完"
                       f"（{stb['budget']['new_tasks_used']}/{stb['budget']['max_new_tasks']}）", "warn")
                save_pending(rd, date, q, "", [], "budget")
                continue
            seen = set(sidebar_labels(page))
            if not new_eval(page):
                notify(f"题{n} 新建评测失败", "error"); continue
            if not send_question(page, q["question"]):
                notify(f"题{n} 提交失败", "error"); continue
            shot(page, f"q{n}_sent")
            label = find_new_label(page, seen)
            ledger_add(date, {"n": n, "label": label, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                              "phase": "generating", "src": "ask"})
            _st = state_load(date)
            _st["budget"]["new_tasks_used"] = _st["budget"].get("new_tasks_used", 0) + 1
            _st["budget"]["max_new_tasks"] = a.max_new_tasks
            state_save(date, _st)
            print(f"  已提交，任务 {label}；等待两款模型作答…", flush=True)
            panes, status = wait_panes(page, a.timeout)

            if not label:
                # 提交时侧栏还显示“创建中…”，此时任务已生成 → 按题面回填标签
                label = recover_label_by_question(page, q["question"], exclude=seen)
                if label:
                    print(f"  ↻ 回填任务标签：{label}", flush=True)

            if status == "ok":
                save_ok(rd, date, q, label, panes)
                continue
            if status != "ok" and a.retries > 0 and (status == "fail" or a.retry_pending):
                # 只有平台**明确**判失败才重开评测，且冷却后再来
                notify(f"题{n} 平台明确失败（因失败未判定），{a.cooldown}s 后新开评测重试", "warn")
                time.sleep(a.cooldown)
                seen = set(sidebar_labels(page))
                if new_eval(page) and send_question(page, q["question"]):
                    label = find_new_label(page, seen) or label
                    ledger_add(date, {"n": n, "label": label,
                                      "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                      "phase": "generating", "src": "retry"})
                    _st = state_load(date)
                    _st["budget"]["new_tasks_used"] = _st["budget"].get("new_tasks_used", 0) + 1
                    state_save(date, _st)
                    print(f"  重试已提交 {label}，等待…", flush=True)
                    panes, status = wait_panes(page, a.timeout)
                    if not label:
                        label = recover_label_by_question(page, q["question"], exclude=seen) or label
                        if label:
                            print(f"  ↻ 回填任务标签：{label}", flush=True)
                    if status == "ok":
                        save_ok(rd, date, q, label, panes)
                        continue
            save_pending(rd, date, q, label, panes, status)
    finally:
        ctx.close(); pw.stop()
    report_quick(date)


def save_ok(rd: pathlib.Path, date: str, q: dict, label: str, panes: list) -> None:
    A = panes[0]["text"] if len(panes) > 0 else ""
    B = panes[1]["text"] if len(panes) > 1 else ""
    rec = {"date": date, "n": q["n"], "title": q["title"], "question": q["question"],
           "keys": q["keys"], "task_label": label, "A": A, "B": B,
           "A_head": A[:200], "B_head": B[:200], "status": "ok"}
    (rd / f"q{q['n']}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    state_set(date, q["n"], captured="ok", label=label, title=q["title"])
    print(f"  ✓ 题{q['n']} 完成  A {len(A)} 字 / B {len(B)} 字 → {label}", flush=True)


def save_pending(rd: pathlib.Path, date: str, q: dict, label: str, panes: list, status: str) -> None:
    A = panes[0]["text"] if len(panes) > 0 else ""
    B = panes[1]["text"] if len(panes) > 1 else ""
    rec = {"date": date, "n": q["n"], "title": q["title"], "question": q["question"],
           "keys": q["keys"], "task_label": label, "A": A, "B": B,
           "A_head": A[:200], "B_head": B[:200], "status": status}
    (rd / f"q{q['n']}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    state_set(date, q["n"], captured=status, label=label, title=q["title"])
    notify(f"题{q['n']} 标记 {status}（{label}）：等待复核，不再重复提问", "warn")


# ---------------------------------------------------------------- vote

def pending_votes(date: str, st: dict | None = None) -> list[dict]:
    """真正待办：已抓到 ok 但还没投票的题（不依赖 verdicts 是否存在）。"""
    st = st or state_sync(date)
    out = []
    for k, r in sorted(st["q"].items(), key=lambda kv: int(kv[0])):
        if r.get("captured") == "ok" and not r.get("voted"):
            out.append({"n": int(k), **r})
    return out


JUDGE_SYS = (
    "你是量子精密测量方向的资深阅卷人。给你一道题、该题的判分要点、以及两个匿名模型 A 与 B 的回答。\n"
    "严格按判分要点判定，口径如下：\n"
    "1) 关键数值或标度结论错 → 错；漏掉判分要点里点名的必现环节 → 不完整，判对方胜。\n"
    "2) 双方的关键数值、标度结论都对、且都给出了必要推导 → 判 both-good（轻微详略差异不算优势，不要因为'A 更啰嗦'判 A）。\n"
    "3) 只有一方数值/结论对，或一方漏了必现环节 → 判对的那一方。\n"
    "4) 双方都错 → both-bad，并在 correct_answer 里给出正确答案与关键推导。\n"
    "只输出一个 JSON 对象，不要任何解释、不要 markdown 代码围栏：\n"
    '{"winner":"A|B|both-good|both-bad","note":"不超过90字的中文理由，点明关键差异","correct_answer":"正确答案与关键推导"}\n'
    "winner 只能取 A / B / both-good / both-bad 四者之一。"
)


def judge_prompt(rec: dict) -> list[dict]:
    def cut(t: str, n: int = 5000) -> str:
        t = re.sub(r"^模型[AB]\s*", "", (t or "").strip())
        return t if len(t) <= n else t[:n] + "…（截断）"
    user = (f"【题目】{rec.get('question','')}\n\n"
            f"【判分要点】{rec.get('keys','')}\n\n"
            f"【模型 A 的回答】\n{cut(rec.get('A',''))}\n\n"
            f"【模型 B 的回答】\n{cut(rec.get('B',''))}\n\n"
            f"请输出裁决 JSON。")
    return [{"role": "system", "content": JUDGE_SYS}, {"role": "user", "content": user}]


def parse_verdict(text: str) -> dict:
    """从模型输出里抠出 JSON（容忍代码围栏、前后废话、以及被截断的 JSON）。"""
    if not text:
        raise ValueError("空输出")
    t = text.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{.*\}", t, flags=re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass
    # 抢救：字段级正则（应对输出被 max_tokens 截断）
    def field(name: str) -> str:
        mm = re.search(rf'"{name}"\s*:\s*"(.*?)(?<!\\\\)"', t, flags=re.S)
        return mm.group(1) if mm else ""
    w = field("winner")
    if w in ("A", "B", "both-good", "both-bad"):
        return {"winner": w, "note": field("note"), "correct_answer": field("correct_answer")}
    raise ValueError(f"找不到 JSON（且字段抢救失败）：{re.sub(chr(10), ' ', t)[:200]}")


def cmd_judge(a) -> None:
    """用模型 API 做裁决，产出 verdicts.json —— 使整条流水线脱离 pi / 人工。"""
    cfg = read_model_cfg()
    if not a.dry_run and not all(cfg.values()):
        notify("judge：key.txt 缺「模型调用」段（url/key/model）", "error")
        sys.exit(10)
    date = today(a.date)
    rd = run_dir(date)
    st = state_sync(date)

    todo = []
    for k, r in sorted(st["q"].items(), key=lambda kv: int(kv[0])):
        if r.get("captured") != "ok":
            continue
        if r.get("judged") and not a.force:
            continue
        if r.get("voted") and not a.force:
            continue
        todo.append(int(k))
    if a.only:
        want = {int(x) for x in a.only.split(",")}
        todo = [n for n in todo if n in want]
    if not todo:
        print("没有需要裁决的题（均已 judged 或未抓取成功）", flush=True)
        return

    vp = rd / "verdicts.json"
    vs = {}
    if vp.exists():
        try:
            raw = json.loads(vp.read_text(encoding="utf-8"))
            for v in (raw.get("verdicts", raw) if isinstance(raw, dict) else raw):
                vs[int(v["n"])] = v
        except Exception:
            pass

    print(f"待裁决 {len(todo)} 题：{todo}（model={cfg.get('model')}）", flush=True)
    bad = []
    for n in todo:
        qf = rd / f"q{n}.json"
        if not qf.exists():
            continue
        rec = json.loads(qf.read_text(encoding="utf-8"))
        msgs = judge_prompt(rec)
        if a.dry_run:
            print(f"\n--- 题{n} prompt（{len(msgs[1]['content'])} 字）---\n{msgs[1]['content'][:400]}…", flush=True)
            continue
        print(f"\n▶ 题{n} 裁决中…", flush=True)
        try:
            out = llm_chat(cfg, msgs, timeout=a.timeout)
            v = parse_verdict(out)
        except Exception as e:
            notify(f"题{n} 裁决失败：{e}", "warn"); bad.append(n); continue
        winner = str(v.get("winner", "")).strip()
        if winner not in ("A", "B", "both-good", "both-bad"):
            notify(f"题{n} 裁决输出非法 winner={winner!r}，原文：{str(v)[:120]}", "warn")
            bad.append(n); continue
        vs[n] = {"n": n, "winner": winner,
                 "note": str(v.get("note", ""))[:400],
                 "correct_answer": str(v.get("correct_answer", ""))[:2000],
                 "task_label": rec.get("task_label", ""),
                 "judge_model": cfg.get("model", ""), "auto_judged": True}
        print(f"  → {winner}：{vs[n]['note'][:100]}", flush=True)
        # 每判完一题就落盘，进程中断不丢
        vp.write_text(json.dumps({"verdicts": [vs[k] for k in sorted(vs)]},
                                 ensure_ascii=False, indent=1), encoding="utf-8")
        state_set(date, n, judged=winner, note=vs[n]["note"])

    if not a.dry_run:
        vp.write_text(json.dumps({"verdicts": [vs[k] for k in sorted(vs)]},
                                 ensure_ascii=False, indent=1), encoding="utf-8")
        state_sync(date)
        print(f"\n裁决完成，verdicts.json 现有题号：{sorted(vs)}", flush=True)
    if bad:
        notify(f"judge 未完成：题 {bad}", "warn")
        sys.exit(6)


def cmd_vote(a) -> None:
    """按 pending 遍历投票：verdicts.json 只当查找表，绝不用它决定投哪些题。"""
    creds = read_credentials()
    date = today(a.date)
    rd = run_dir(date)
    st = state_sync(date)

    # verdicts 作为查找表（可缺项）
    verdicts = {}
    vp = pathlib.Path(a.verdicts) if a.verdicts else rd / "verdicts.json"
    if vp.exists():
        raw = json.loads(vp.read_text(encoding="utf-8"))
        vs = raw.get("verdicts", raw) if isinstance(raw, dict) else raw
        for v in vs:
            verdicts[int(v["n"])] = v

    todo = pending_votes(date, st)
    if a.only:
        want = {int(x) for x in a.only.split(",")}
        todo = [t for t in todo if t["n"] in want]
    if not todo:
        print("没有待投票的题（pending 为空）", flush=True)
        return

    print(f"待投票 {len(todo)} 题：{[t['n'] for t in todo]}", flush=True)
    no_verdict = [t["n"] for t in todo if t["n"] not in verdicts]
    for n in no_verdict:
        notify(f"题{n} 已抓取但缺裁决：先写 verdicts.json 再投票（不允许跳过）", "warn")
    if len(no_verdict) == len(todo):
        notify("全部待投题都缺裁决，本次不投票", "error")
        sys.exit(6)

    pw, ctx, page = launch(headless=a.headless)
    done, failed = 0, []
    try:
        if not goto_eval(page, creds):
            sys.exit(3)
        for t in todo:
            n = t["n"]
            v = verdicts.get(n)
            if not v:
                continue
            winner = v["winner"]
            # 注意：verdicts.json 可能是早期快照（重提过任务后 task_label 会过期），
            # 所以「当前捕获的任务」优先：state.q.n.label > qN.json.task_label > verdicts.task_label
            qf = rd / f"q{n}.json"
            cur = {}
            if qf.exists():
                try:
                    cur = json.loads(qf.read_text(encoding="utf-8"))
                except Exception:
                    cur = {}
            def _click_task(lab: str) -> bool:
                return click_sidebar_label(page, lab, settle_ms=4000)

            def _remember(lab: str) -> None:
                try:
                    if qf.exists():
                        rec = json.loads(qf.read_text(encoding="utf-8"))
                        rec["task_label"] = lab
                        qf.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
                except Exception:
                    pass
                state_set(date, n, label=lab)

            label = cur.get("task_label") or t.get("label") or v.get("task_label") or ""
            print(f"\n▶ 题{n} 裁决={winner} 任务={label or '(未知)'}", flush=True)
            clicked = bool(label) and _click_task(label)
            if not clicked:
                # 标签缺失 / 侧栏已改版（新版条目显示题目标题，旧 `任务 MM-DD` 标签不再存在）
                if label:
                    print(f"  标签「{label}」在侧栏已不存在（平台改版？）→ 按题面重新定位", flush=True)
                newlab = recover_label_by_question(page, cur.get("question") or t.get("question") or "")
                if newlab and newlab != label:
                    label = newlab
                    print(f"  ↻ 按题面回填任务标签：{label}", flush=True)
                    _remember(label)
                    clicked = _click_task(label)
            if not clicked:
                notify(f"题{n} 回访任务失败：{label or '(无标签)'}", "warn"); failed.append(n); continue
            btns = page.evaluate(JS_VOTE_BTNS)
            if not btns:
                # 可能已经投过了：以"栏头已揭晓模型名"为准
                panes = page.evaluate(JS_PANES) or []
                if any(model_name(pp) for pp in panes[:2]):
                    print("  该任务已揭晓模型名，判定此前已投票，补记账", flush=True)
                    log_result(date, n, winner, v.get("note", ""), [model_name(pp) for pp in panes[:2]])
                    state_set(date, n, voted=True, winner=winner, judged=winner)
                    done += 1
                    continue
                # 平台已明确判「因失败未判定」→ 这条任务永远没有投票按钮。
                # 补缺模式下把该题作废（ledger=dead + qN.json status≠ok），下一轮 ask 会新开评测重提。
                body_txt = page.evaluate("() => document.body.innerText.slice(0, 8000)")
                if a.retry_pending and FAIL_PAT.search(body_txt):
                    print("  平台已判该轮失败（无投票按钮）→ 标记该题作废，交由下一轮 ask 重提", flush=True)
                    ledger_add(date, {"n": n, "label": label, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                      "phase": "dead", "src": "vote"})
                    if (cur.get("task_label") or t.get("label")) == label:
                        if qf.exists():
                            try:
                                rec = json.loads(qf.read_text(encoding="utf-8"))
                                rec["status"] = "dead"
                                rec["note"] = "平台判该轮失败，任务无法投票"
                                qf.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
                            except Exception:
                                pass
                        state_set(date, n, captured="dead", voted=False)
                    else:
                        print("  （作废的是旧任务，当前捕获不受影响）", flush=True)
                    notify(f"题{n}：平台该轮判定失败，任务已作废待重提", "warn")
                    failed.append(n)
                    continue
                notify(f"题{n} 投票按钮与揭晓信息都不可见", "warn"); failed.append(n)
                continue
            want = VOTE_LABELS[winner]
            tgt = next((b for b in btns if b["t"] == want), None)
            if not tgt:
                notify(f"题{n} 找不到按钮「{want}」，现有：{[b['t'] for b in btns]}", "warn")
                failed.append(n); continue
            if a.dry_run:
                print(f"  [dry-run] 将点击 {want} @({tgt['x']},{tgt['y']})", flush=True)
                continue
            page.mouse.click(tgt["x"] + tgt["w"] / 2, tgt["y"] + tgt["h"] / 2)
            page.wait_for_timeout(3000)
            dlg = page.evaluate(JS_DIALOG)
            if dlg:
                print(f"  弹窗：{dlg['text'][:120]}", flush=True)
                if winner == "both-bad" and dlg.get("hasTextarea") and v.get("correct_answer"):
                    fill_dialog(page, v["correct_answer"])
                page.wait_for_timeout(1500)
            shot(page, f"q{n}_voted")

            # —— 投票回执校验：按钮消失 或 栏头揭晓模型名，二者其一为成功 ——
            page.wait_for_timeout(1500)
            left = page.evaluate(JS_VOTE_BTNS)
            panes = page.evaluate(JS_PANES) or []
            revealed = [model_name(pp) for pp in panes[:2]]
            if left and not any(revealed):
                notify(f"题{n} 点击后投票按钮仍在、模型名未揭晓 → 判定投票未生效", "warn")
                failed.append(n); continue
            log_result(date, n, winner, v.get("note", ""), revealed)
            state_set(date, n, voted=True, winner=winner, judged=winner,
                      A_model=revealed[0] if revealed else "", B_model=revealed[1] if len(revealed) > 1 else "")
            done += 1
            print(f"  ✓ 已投票并记录（揭晓：{revealed[0] or '?'} / {revealed[1] or '?'}）", flush=True)
            page.wait_for_timeout(2000)
    finally:
        ctx.close(); pw.stop()

    print(f"\n成功 {done} 题；失败 {failed if failed else '无'}", flush=True)
    if failed:
        notify(f"投票未完成的题：{failed}", "warn")
        sys.exit(7)


def model_name(pane: dict) -> str:
    """投票后栏头第一行即模型名；未揭晓时是"模型 A"/"思考过程"之类，返回空串。"""
    first = (pane.get("head200") or pane.get("text") or "").split("\n")[0].strip()
    first = re.sub(r"\s+", "", first)
    if not first or first in ("思考过程", "模型A", "模型B", "模型 A", "模型 B"):
        return ""
    if re.search(r"^(思考|回答|参考)", first):
        return ""
    return first[:60]


def fill_dialog(page, text: str) -> None:
    d = page.locator("[role=dialog]").last
    try:
        ta = d.locator("textarea,[contenteditable=true],input[type=text]").first
        ta.click(timeout=5000)
        ta.fill(text)
        for name in ("提交", "确认", "确定", "保存"):
            try:
                d.get_by_role("button", name=re.compile(name)).first.click(timeout=2500)
                return
            except Exception:
                continue
    except Exception as e:
        notify(f"填写「都不好」正确答案失败：{e}", "warn")


def log_result(date: str, n: int, winner: str, note: str, headers: list[str]) -> None:
    rec = {"date": date, "q": n, "winner": winner, "note": note,
           "A_model": headers[0] if headers else "", "B_model": headers[1] if len(headers) > 1 else "",
           "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "auto": True}
    with (data_dir() / "results.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- report

def report_quick(date: str) -> None:
    """日报只以 state.json + results.jsonl 为准；未完成项显式暴露，不再用 verdicts 冒充结果。"""
    st = state_sync(date)
    qs = dict(st["q"])
    n_all = max([int(k) for k in qs] + [0])
    rows = [qs.get(str(i), {}) for i in range(1, n_all + 1)]

    print(f"\n=== {date} 状态矩阵 ===", flush=True)
    print(f"{'题':<3}{'抓取':<10}{'裁决':<10}{'投票':<6}{'任务'}", flush=True)
    for i, r in enumerate(rows, 1):
        cap = r.get("captured") or "未提交"
        jud = r.get("judged") or "-"
        vot = "✓" if r.get("voted") else "✗"
        print(f"{i:<3}{cap:<10}{jud:<10}{vot:<6}{r.get('label','')}", flush=True)

    md = [f"# Nano 自动打卡日报 {date}", "",
          "| 题 | 考点 | 抓取 | 裁决 | 投票 | 任务 |", "|---|---|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        md.append(f"| {i} | {(r.get('title') or '')[:32]} | {r.get('captured') or '未提交'} | "
                  f"{r.get('judged') or '-'} | {'✓' if r.get('voted') else '未投票'} | {r.get('label','')} |")
    unvoted = [i for i, r in enumerate(rows, 1) if r.get("captured") == "ok" and not r.get("voted")]
    unjudged = [i for i, r in enumerate(rows, 1) if r.get("captured") == "ok" and not r.get("judged")]
    bad = [i for i, r in enumerate(rows, 1) if r.get("captured") not in ("ok", None, "")]
    md += ["", "## 未完成"]
    md += [f"- 待投票：{unvoted or '无'}", f"- 待裁决：{unjudged or '无'}", f"- 抓取失败：{bad or '无'}"]
    (run_dir(date) / "REPORT.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"\n待投票 {unvoted or '无'}／待裁决 {unjudged or '无'}／抓取失败 {bad or '无'}", flush=True)
    print(f"日报：{run_dir(date) / 'REPORT.md'}", flush=True)


def cmd_report(a) -> None:
    report_quick(today(a.date))


def cmd_status(a) -> None:
    """对账门禁：打印三态矩阵；只要存在「已抓取未投票」或「抓取未成功」就非零退出。

    退出码：0 全绿 / 7 有题未投票 / 8 有题抓取失败 / 9 题数不足。
    """
    date = today(a.date)
    st = state_sync(date)
    qp = pathlib.Path(a.file) if a.file else find_daily(date, a.domain)
    need = 0
    if qp and qp.exists():
        need = len(parse_questions(qp))
    qs = st["q"]
    n_all = max([int(k) for k in qs] + [0, need])
    print(f"=== {date} 对账（题集 {need} 题）===")
    print(f"{'题':<3}{'抓取':<10}{'裁决':<10}{'投票':<6}{'任务'}")
    print("-" * 78)
    for i in range(1, n_all + 1):
        r = qs.get(str(i), {})
        cap = r.get("captured") or "未提交"
        jud = r.get("judged") or "-"
        vot = "✓" if r.get("voted") else "✗"
        flag = "  ← 已答完但未投票" if cap == "ok" and not r.get("voted") else ""
        print(f"{i:<3}{cap:<10}{jud:<10}{vot:<6}{r.get('label','')}{flag}")

    ok = [i for i in range(1, n_all + 1) if qs.get(str(i), {}).get("captured") == "ok"]
    unvoted = [i for i in ok if not qs.get(str(i), {}).get("voted")]
    failed = [i for i in range(1, n_all + 1)
              if qs.get(str(i), {}).get("captured") not in (None, "", "ok")]
    missing = [i for i in range(1, need + 1) if not qs.get(str(i), {}).get("captured")]

    print("-" * 78)
    print(f"已答完 {len(ok)} / 需求 {need}；待投票 {unvoted or '无'}；抓取失败 {failed or '无'}；未提交 {missing or '无'}")

    code, msg = 0, []
    if unvoted:
        code = 7
        msg.append(f"题 {unvoted} 已抓取但未投票（verdicts 可能缺项），请补裁决后跑 vote")
    if failed:
        code = code or 8
        msg.append(f"题 {failed} 抓取失败/待复核，需重跑 ask")
    if need and len(ok) < need:
        code = code or 9
        msg.append(f"题数不足：已答完 {len(ok)} < {need}")
    if code:
        notify("对账未通过：" + "；".join(msg), "error")
        if a.strict or not a.no_exit:
            sys.exit(code)
    else:
        print("✓ 全部完成（每道题都答完并已投票）")
        try:
            (data_dir() / "NEED_ATTENTION.txt").unlink()
        except FileNotFoundError:
            pass


# ---------------------------------------------------------------- state/discover/doctor

def cmd_state(a) -> None:
    pw, ctx, page = launch(headless=a.headless)
    creds = read_credentials()
    try:
        ok = ensure_login(page, creds if a.relogin else None)
        print(f"登录态 : {'✓ 已登录' if ok else '✗ 需要 login'}", flush=True)
        if ok:
            page.goto(EVAL_URL, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(3500)
            c = page.evaluate(JS_MARK_COMPOSER)
            print(f"评测页 : {page.url}")
            print(f"输入框 : {c}")
            print(f"侧栏任务: {len(sidebar_labels(page))} 个")
        shot(page, "state")
    finally:
        ctx.close(); pw.stop()


def cmd_discover(a) -> None:
    pw, ctx, page = launch(headless=a.headless)
    try:
        ensure_login(page, read_credentials())
        page.goto(EVAL_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3500)
        print("panes:", json.dumps(page.evaluate(JS_PANES), ensure_ascii=False)[:300])
        print("vote :", page.evaluate(JS_VOTE_BTNS))
        print("composer:", page.evaluate(JS_MARK_COMPOSER))
        print("inputs:", page.evaluate(JS_INPUTS))
        print("sidebar:", sidebar_labels(page)[:6])
        print("shot:", shot(page, "discover"))
    finally:
        ctx.close(); pw.stop()


def cmd_doctor(a) -> None:
    d = data_dir()
    print(f"数据目录 : {d}")
    print(f"profile  : {'✓' if (d/'chrome-profile').exists() else '✗ 需 login'}")
    print(f"凭据     : {'✓ key.txt' if read_credentials() else '✗ 未找到 key.txt'}")
    qp = find_daily(today())
    if qp:
        qs = parse_questions(qp)
        print(f"今日题集 : {qp.name}  {len(qs)} 题")
    else:
        print("今日题集 : ✗ 无")
    try:
        import playwright  # noqa: F401
        print("playwright: ✓")
    except ImportError:
        print("playwright: ✗")
    print(f"告警     : {'有 NEED_ATTENTION.txt' if (d/'NEED_ATTENTION.txt').exists() else '无'}")
    print(f"今日抓取 : {len(list(run_dir(today()).glob('q[0-9]*.json')))} 题")


def main() -> None:
    ap = argparse.ArgumentParser(description="Nano AI求解测验 无人值守引擎")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help="", headless_ok=True):
        p = sub.add_parser(name, help=help)
        if headless_ok:
            p.add_argument("--headless", action="store_true", default=False)
        p.set_defaults(func=fn)
        return p

    p = add("login", cmd_login, "登录（默认 key.txt 自动）")
    p.add_argument("--manual", action="store_true")
    p.add_argument("--watch", action="store_true")
    p.add_argument("--timeout", type=int, default=120)

    p = add("state", cmd_state, "检查登录态")
    p.add_argument("--relogin", action="store_true")

    add("discover", cmd_discover, "探测结构")

    p = add("ask", cmd_ask, "投喂题目并抓取双模型回答")
    p.add_argument("--file", default="")
    p.add_argument("--date", default=None)
    p.add_argument("--domain", default="")
    p.add_argument("--only", default="", help="只跑指定题号，如 2,3")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--timeout", type=int, default=660, help="单题等待上限(秒)")
    p.add_argument("--max-new-tasks", type=int, default=12, help="今日最多新建多少个评测任务")
    p.add_argument("--retries", type=int, default=1, help="平台明确失败后重试次数（默认仅 1 次）")
    p.add_argument("--cooldown", type=int, default=60, help="重试前冷却秒数")
    p.add_argument("--force", action="store_true")
    p.add_argument("--retry-pending", action="store_true",
                   help="补缺模式：上次任务失败/超时/停滞则冷却后新开评测重提该题（默认只等不复提）")

    p = add("scan", cmd_scan, "扫描历史任务建账本并复用已答完结果（不新提问）")
    p.add_argument("--file", default="")
    p.add_argument("--date", default=None)
    p.add_argument("--domain", default="")
    p.add_argument("--limit", type=int, default=12)
    p.add_argument("--settle", type=int, default=4000)

    p = add("status", cmd_status, "对账门禁（未投票即非零退出）")
    p.add_argument("--date", default=None)
    p.add_argument("--file", default="")
    p.add_argument("--domain", default="")
    p.add_argument("--strict", action="store_true")
    p.add_argument("--no-exit", action="store_true")

    p = add("judge", cmd_judge, "用模型 API 写 verdicts.json（无需 pi）")
    p.add_argument("--date", default=None)
    p.add_argument("--only", default="")
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--timeout", type=int, default=180)

    p = add("vote", cmd_vote, "按待办投票（verdicts 仅作查找表）")
    p.add_argument("--verdicts", default="")
    p.add_argument("--date", default=None)
    p.add_argument("--only", default="", help="只投指定题号，如 2,3")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--retry-pending", action="store_true",
                   help="补缺模式：任务被平台判为『因失败未判定』而无投票按钮时，标记该题作废待重提")

    p = add("report", cmd_report, "生成日报")
    p.add_argument("--date", default=None)

    add("doctor", cmd_doctor, "自检", headless_ok=False)

    a = ap.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()