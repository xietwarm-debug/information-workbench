# setup.ps1 —— Information Workbench 标准安装 / 升级（Windows，v0.6.2）
#
# 用法：
#   全新安装： powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
#   升级已装： powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Mode upgrade
#   只看计划： powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -DryRun
#   只跑后端： powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -SkipFrontend
#
# 为什么 init 与 upgrade 是**同一套命令**（只有 -Mode 一个参数不同）：
# v0.6.1 审计 DEP-01 的根因是"标准安装与升级走的不是同一条路径"——新装只跑 Phase-1
# 导入，注册中心（390 条审定来源 + 机构/分组身份关系）只存在于研究脚本和那台机器的运行库。
# 现在两步数据动作都是版本化、幂等、可回滚的脚本，新装与升级调用**同样的命令**，
# 区别只有 import_registry 的 --mode：
#   init    : 空库首次安装（注册中心已有数据时拒绝执行，防止误用）
#   upgrade : 已装库升级（只补缺失来源与空字段，绝不覆盖运行时探测/质量/身份修复成果）
#
# 回滚见 docs\v0.6.2\07_DEPLOYMENT_AND_MIGRATION.md：
#   1) 单步回滚：python scripts\migrate_v062.py --rollback identity_rekey
#                python research\v0.6.2\scripts\domain_migration.py --rollback --apply
#   2) 整库回滚：python scripts\migrate_v062.py --rollback-from-backup <备份.db>
#   3) 校验：    python scripts\migrate_v062.py --verify-backup <备份.db>

param(
    [ValidateSet('init', 'upgrade')]
    [string]$Mode = 'init',
    [string]$DbPath = '',
    [switch]$SkipFrontend,
    [switch]$SkipProbe,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

function Step([string]$Text) { Write-Host $Text -ForegroundColor Yellow }
function Ok([string]$Text)   { Write-Host $Text -ForegroundColor Green }
function Fail([string]$Text) { Write-Host $Text -ForegroundColor Red }

# 每条外部命令都显式检查退出码：v0.6.1 审计指出 setup 只在 python 版本检查后核验
# LASTEXITCODE，pip/导入/npm 失败时会继续往下跑，最后打印"安装完成"（假成功）。
function Invoke-Checked([string]$Label, [string]$Exe, [string[]]$CmdArgs, [string]$WorkDir) {
    $pushed = $false
    if ($WorkDir) { Push-Location $WorkDir; $pushed = $true }
    try {
        & $Exe @CmdArgs
        if ($LASTEXITCODE -ne 0) { throw "$Label 失败（退出码 $LASTEXITCODE）" }
    } finally {
        if ($pushed) { Pop-Location }
    }
}

Write-Host "== Information Workbench 安装（v0.6.2，模式 $Mode）==" -ForegroundColor Cyan
if ($DbPath) { $env:IW_DB_PATH = $DbPath }
if (-not $env:IW_DB_PATH) { $env:IW_DB_PATH = Join-Path $Root "data\runtime\workbench.db" }
Write-Host "目标数据库：$env:IW_DB_PATH" -ForegroundColor Cyan
if ($DryRun) { Write-Host "== DRY-RUN：只计算不写库 ==" -ForegroundColor Magenta }

# ---------------------------------------------------------------- 1/8 Python
Step "[1/8] 检查 Python（需 3.11+）..."
$pyExe = "python"
$pyOut = (& $pyExe --version 2>&1 | Out-String)
if ($LASTEXITCODE -ne 0) { throw "未找到 python，请先安装 Python 3.11+" }
$m = [regex]::Match($pyOut, '(\d+)\.(\d+)')
if (-not $m.Success) { throw "无法识别 Python 版本输出：$pyOut" }
$pyMajor = [int]$m.Groups[1].Value
$pyMinor = [int]$m.Groups[2].Value
if ($pyMajor -lt 3 -or ($pyMajor -eq 3 -and $pyMinor -lt 11)) {
    throw "Python 版本过低：$($pyOut.Trim())（需 3.11+）"
}
Ok "  $($pyOut.Trim())"

# ---------------------------------------------------------------- 2/8 依赖
Step "[2/8] 安装后端依赖（requirements.txt）..."
Invoke-Checked "pip install" $pyExe @("-m", "pip", "install", "-r", "$Root\backend\requirements.txt") $Root

# ---------------------------------------------------------------- 3/8 .env
Step "[3/8] 生成 .env（如不存在）..."
if (-not (Test-Path "$Root\.env")) {
    Copy-Item "$Root\.env.example" "$Root\.env"
    Ok "  已创建 .env，如需 AI 功能请填写 IW_AI_API_KEY"
} else {
    Ok "  .env 已存在，跳过"
}

# ---------------------------------------------------------------- 4/8 Phase 1 信源库
Step "[4/8] 初始化数据库并导入 Phase 1 信源库（幂等）..."
Invoke-Checked "Phase-1 导入" $pyExe @("-X", "utf8", "-m", "app.internal.import_sources") "$Root\backend"

# ---------------------------------------------------------------- 5/8 注册中心
Step "[5/8] 导入审定的来源注册中心（390 条；默认全部 enabled=false）..."
$registryArgs = @("-X", "utf8", "$Root\scripts\import_registry.py", "--mode", $Mode,
                  "--db", $env:IW_DB_PATH)
if ($DryRun) { $registryArgs += "--dry-run" } else { $registryArgs += "--apply" }
Invoke-Checked "注册中心导入" $pyExe $registryArgs $Root

# ---------------------------------------------------------------- 6/8 数据迁移
Step "[6/8] 应用 v0.6.2 数据迁移（身份关系 / 领域修复 / 正文钩子）..."
$migrateArgs = @("-X", "utf8", "$Root\scripts\migrate_v062.py",
                 "--steps", "schema,identity_rekey,domain,fulltext",
                 "--db", $env:IW_DB_PATH)
if ($DryRun) { $migrateArgs += "--dry-run" } else { $migrateArgs += "--apply" }
Invoke-Checked "数据迁移" $pyExe $migrateArgs $Root

# ---------------------------------------------------------------- 7/8 适配器 + 连通性
Step "[7/8] 安装网页适配器并做一次连通性测试..."
if ($SkipProbe) {
    Ok "  已跳过（-SkipProbe）"
} else {
    Invoke-Checked "网页适配器" $pyExe @("-X", "utf8", "$Root\scripts\install_html_adapters.py", "--test") $Root
}

# ---------------------------------------------------------------- 8/8 前端
Step "[8/8] 构建前端..."
if ($SkipFrontend) {
    Ok "  已跳过（-SkipFrontend）"
} else {
    Push-Location "$Root\frontend"
    try {
        if (-not (Test-Path "node_modules")) {
            & npm install --no-audit --no-fund
            if ($LASTEXITCODE -ne 0) { throw "npm install 失败（退出码 $LASTEXITCODE）" }
        }
        & npm run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build 失败（退出码 $LASTEXITCODE）" }
    } finally {
        Pop-Location
    }
}

Write-Host ""
Ok "安装完成（模式 $Mode，数据库 $env:IW_DB_PATH）。"
if ($DryRun) {
    Write-Host "本次是 DRY-RUN：没有写库。去掉 -DryRun 重跑才会真正写。" -ForegroundColor Magenta
}
Write-Host ""
Write-Host "启动： powershell -ExecutionPolicy Bypass -File scripts\start.ps1" -ForegroundColor Green
Write-Host "访问： http://127.0.0.1:8077" -ForegroundColor Green
Write-Host ""
Write-Host "校验（应全部为 0 改动 / 无非法值）：" -ForegroundColor Cyan
Write-Host "  python scripts\import_registry.py --mode upgrade --db `"$env:IW_DB_PATH`" --dry-run"
Write-Host "  python scripts\migrate_v062.py --steps schema,identity_rekey,domain,fulltext --db `"$env:IW_DB_PATH`" --dry-run"
Write-Host "回滚：见 docs\v0.6.2\07_DEPLOYMENT_AND_MIGRATION.md" -ForegroundColor Cyan

exit 0
