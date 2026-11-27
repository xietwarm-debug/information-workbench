# start.ps1 —— 启动服务（后端 + 已构建的前端静态文件）
# 用法：powershell -ExecutionPolicy Bypass -File scripts\start.ps1 [-Port 8077] [-NoScheduler]
param(
    [int]$Port = 8077,
    [switch]$NoScheduler,
    [switch]$Reload
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
$env:IW_PORT = $Port
if ($NoScheduler) { $env:IW_SCHEDULER = "false" }

if (-not (Test-Path "$Root\data\runtime\workbench.db")) {
    Write-Host "未找到数据库，先执行导入（只做一次）..." -ForegroundColor Yellow
    Push-Location "$Root\backend"
    python -X utf8 -m app.internal.import_sources
    Pop-Location
}
if (-not (Test-Path "$Root\frontend\dist\index.html")) {
    Write-Host "前端尚未构建，正在构建..." -ForegroundColor Yellow
    Push-Location "$Root\frontend"
    if (-not (Test-Path "node_modules")) { npm install --no-audit --no-fund }
    npm run build
    Pop-Location
}

Write-Host "启动后端： http://127.0.0.1:$Port" -ForegroundColor Green
Write-Host "API 文档： http://127.0.0.1:$Port/api/docs" -ForegroundColor Green
Write-Host "按 Ctrl+C 停止" -ForegroundColor DarkGray

Push-Location "$Root\backend"
$args = @("-X", "utf8", "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$Port")
if ($Reload) { $args += "--reload" }
python @args
Pop-Location
