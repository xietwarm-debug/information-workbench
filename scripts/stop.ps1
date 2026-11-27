# stop.ps1 —— 停止占用本端口的后端进程，并清理调度器锁
param([int]$Port = 8077)
$Root = Split-Path -Parent $PSScriptRoot
$conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($conn) {
    foreach ($c in $conn) {
        try {
            Stop-Process -Id $c.OwningProcess -Force
            Write-Host ("已停止进程 " + $c.OwningProcess) -ForegroundColor Green
        } catch {
            Write-Host ("停止失败：" + $_) -ForegroundColor Red
        }
    }
} else {
    Write-Host "端口 $Port 没有监听进程" -ForegroundColor DarkGray
}
$lock = Join-Path $Root "data\runtime\scheduler.lock"
if (Test-Path $lock) {
    Remove-Item $lock -Force
    Write-Host "已清理调度器锁文件" -ForegroundColor Green
}
