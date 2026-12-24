# 每日无人值守：纯脚本流水线（pick → ask → judge → vote → status），不依赖 pi

# 特性：随机启动（任务原生 RandomDelay + 本脚本再抖 0~JitterMaxSec 秒）

param(

  [string]$SkillDir   = "$env:USERPROFILE\.pi\agent\skills\nano-daily-eval",

  [string]$DataDir    = "$env:USERPROFILE\.nano-eval",

  [string]$WorkDir    = "D:\cc\demo",

  [string]$Date       = "today",

  [int]$Timeout       = 900,

  [int]$Retries       = 2,

  [int]$MaxNewTasks   = 12,

  [int]$JitterMaxSec  = 0,

  [int]$MaxRounds     = 4,        # 自动补缺轮数上限（每轮 ask→judge→vote→status）

  [int]$RoundGapSec   = 120,      # 两轮补缺之间的冷却秒数

  [int]$DeadlineMin   = 120,      # 整个补缺循环的总时长预算（分钟）

  [switch]$Headless,

  [switch]$SkipAsk

)



$ErrorActionPreference = "Continue"

try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$env:PYTHONIOENCODING = "utf-8"

$env:PYTHONUTF8 = "1"

$env:NANO_EVAL_DIR = $DataDir



$logDir = Join-Path $DataDir "logs"

New-Item -ItemType Directory -Force -Path $DataDir, $logDir | Out-Null

$log = Join-Path $logDir ("daily-{0}.log" -f (Get-Date -Format "yyyyMMdd"))



function Say($m) {

  $line = "[{0}] {1}" -f (Get-Date -Format "HH:mm:ss"), $m

  Write-Host $line

  Add-Content -Path $log -Value $line -Encoding UTF8

}



function Run-Logged([scriptblock]$sb) {

  # 控制台显示 + utf8 日志；返回子进程退出码（不依赖 $LASTEXITCODE 被覆盖）

  $out  = & $sb 2>&1 | Out-String

  $code = $LASTEXITCODE

  Write-Host $out -NoNewline

  if ($out.Trim()) { Add-Content -Path $log -Value $out -Encoding UTF8 }

  return $code

}



function Fail($code, $msg) {

  Say ("FAIL: " + $msg)

  $flag = Join-Path $DataDir "NEED_ATTENTION.txt"

  $body = ("{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm"), $msg)

  Set-Content -Path $flag -Value $body -Encoding UTF8

  Say "=== Nano daily aborted (exit $code) ==="

  exit $code

}



$py   = "python"

$auto = Join-Path $SkillDir "scripts\nano_auto.py"

$quiz = Join-Path $SkillDir "scripts\nano_eval.py"

$pick = Join-Path $SkillDir "scripts\pick.py"

# 注意：PS5.1 里单元素数组 splat 到原生命令会被逐字符拆开，故用 @() 数组 + @splat



# ---- 随机启动抖动：确保不从整分整秒开始

if ($JitterMaxSec -gt 0) {

  $j = Get-Random -Minimum 0 -Maximum ($JitterMaxSec + 1)

  $target = (Get-Date).AddSeconds($j)

  Say ("jitter: 随机等待 {0}s，预计 {1} 开始" -f $j, $target.ToString("HH:mm:ss"))

  Start-Sleep -Seconds $j

}

Say ("=== Nano daily start ===  实际启动 {0}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"))



Push-Location $WorkDir

try {

  # ---------- 1. 门禁：登录态 ----------

  Say "step 1/6 doctor + state"

  $null = Run-Logged { & $py $auto doctor }



  $stArgs = @("state"); if ($Headless) { $stArgs += "--headless" }
  $st = (& $py $auto @stArgs 2>&1 | Out-String)

  if ($st.Trim()) { Add-Content -Path $log -Value $st -Encoding UTF8 }

  if ($st -match "需要 login") {

    Say "登录失效，尝试用 key.txt 自动重登"

    $null = Run-Logged { & $py $auto login }

    $st2 = (& $py $auto @stArgs 2>&1 | Out-String)

    if ($st2 -match "需要 login") { Fail 3 "登录失败：key.txt 账号密码可能失效" }

  }

  Say "login OK"



  # ---------- 2. 取题 ----------

  Say "step 2/6 ensure daily questions"

  $chkCode = Run-Logged { & $py $quiz check --date $Date }

  if ($chkCode -ne 0) {

    Say "题集不足，从题库抽题"

    $null = Run-Logged { & $py $pick }

    $chkCode = Run-Logged { & $py $quiz check --date $Date }

    if ($chkCode -ne 0) { Fail 9 "取题失败：题库或 daily md 异常" }

  }

  Say "questions OK"



  # ---------- 3~6. 抓取 → 裁决 → 投票 → 对账（自动补缺：没答完 5 题就一直补） ----------

  $round = 0

  $gate  = 1

  $t0    = Get-Date

  while ($true) {

    $round++

    Say ("===== round {0}/{1} =====" -f $round, $MaxRounds)

    # ---------- 3. 抓取 ----------

    if (-not $SkipAsk) {

      Say "step 3/6 ask (capture both models)"

      $askArgs = @("ask", "--date", $Date, "--timeout", "$Timeout", "--retries", "$Retries", "--max-new-tasks", "$MaxNewTasks", "--retry-pending")

      if ($Headless) { $askArgs += "--headless" }

      $null = Run-Logged { & $py $auto @askArgs }

    } else {

      Say "step 3/6 ask SKIPPED"

    }

    # ---------- 4. 裁决（模型 API，无需 pi） ----------

    Say "step 4/6 judge (LLM API)"

    $jc = Run-Logged { & $py $auto judge --date $Date }

    if ($jc -ne 0) { Say "judge 有未完成项（exit $jc），继续尝试投已判部分" }

    # ---------- 5. 投票 ----------

    Say "step 5/6 vote"

    $voteArgs = @("vote", "--date", $Date, "--retry-pending"); if ($Headless) { $voteArgs += "--headless" }

    $vc = Run-Logged { & $py $auto @voteArgs }

    if ($vc -ne 0) { Say "vote 有未完成项（exit $vc）" }

    # ---------- 6. 对账门禁 ----------

    Say "step 6/6 reconcile gate"

    $gate = Run-Logged { & $py $auto status --date $Date }

    if ($gate -eq 0) { break }

    $elapsed = [int]((Get-Date) - $t0).TotalMinutes

    if ($round -ge $MaxRounds) { Say ("补缺轮数用尽（{0} 轮，已用 {1} 分钟），仍有缺项" -f $MaxRounds, $elapsed); break }

    if ($elapsed -ge $DeadlineMin) { Say ("总时长预算用尽（{0} 分钟），仍有缺项" -f $DeadlineMin); break }

    Say ("对账未通过(exit {0})：{1}s 后开始第 {2} 轮自动补缺（哪题缺就补哪题）" -f $gate, $RoundGapSec, ($round + 1))

    Start-Sleep -Seconds $RoundGapSec

  }

  # 收尾：刷新日报（循环中间的 report 只是快照，投票完可能过期）

  $null = Run-Logged { & $py $auto report --date $Date }

  $null = Run-Logged { & $py $quiz stats }

  if ($gate -ne 0) { Fail $gate ("对账未通过(exit {0})：见 runs/<date>/state.json 与 status 输出" -f $gate) }

  Say "=== Nano daily done: ALL GREEN ==="

  exit 0

}

finally { Pop-Location }

