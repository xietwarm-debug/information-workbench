# setup.ps1 —— 首次安装（Windows）
# 用法：powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Write-Host "== Information Workbench 安装 ==" -ForegroundColor Cyan

Write-Host "[1/6] 检查 Python..." -ForegroundColor Yellow
python --version
if ($LASTEXITCODE -ne 0) { throw "未找到 python，请先安装 Python 3.11+" }

Write-Host "[2/6] 安装后端依赖..." -ForegroundColor Yellow
python -m pip install -r "$Root\backend\requirements.txt"

Write-Host "[3/6] 生成 .env（如不存在）..." -ForegroundColor Yellow
if (-not (Test-Path "$Root\.env")) {
    Copy-Item "$Root\.env.example" "$Root\.env"
    Write-Host "  已创建 .env，如需 AI 功能请填写 IW_AI_API_KEY" -ForegroundColor Green
} else {
    Write-Host "  .env 已存在，跳过"
}

Write-Host "[4/6] 初始化数据库并导入 Phase 1 信源库..." -ForegroundColor Yellow
Push-Location "$Root\backend"
python -X utf8 -m app.internal.import_sources
Pop-Location

Write-Host "[5/6] 安装网页适配器并做一次连通性测试..." -ForegroundColor Yellow
python -X utf8 "$Root\scripts\install_html_adapters.py" --test

Write-Host "[6/6] 构建前端..." -ForegroundColor Yellow
Push-Location "$Root\frontend"
if (-not (Test-Path "node_modules")) { npm install --no-audit --no-fund }
npm run build
Pop-Location

Write-Host ""
Write-Host "安装完成。启动： powershell -ExecutionPolicy Bypass -File scripts\start.ps1" -ForegroundColor Green
Write-Host "访问：   http://127.0.0.1:8077" -ForegroundColor Green
