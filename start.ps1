Set-Location -LiteralPath $PSScriptRoot
$OutputEncoding = [System.Text.Encoding]::UTF8
$python = Join-Path $PSScriptRoot "runtime\python\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
  Write-Host "Missing runtime Python: $python"
  Read-Host "Press Enter to exit"
  exit 1
}
Write-Host ""
Write-Host "批量原文改文系统正在启动..."
Write-Host "本机打开: http://127.0.0.1:8121"
$ip = Get-NetIPAddress -AddressFamily IPv4 |
  Where-Object { $_.IPAddress -notlike "127.*" -and $_.PrefixOrigin -ne "WellKnown" } |
  Select-Object -First 1 -ExpandProperty IPAddress
if ($ip) {
  Write-Host "访客登录地址: http://$ip`:8122"
}
Write-Host ""
Write-Host "保持这个窗口打开即可运行系统，关闭窗口会停止服务。"
Write-Host ""
& $python -X utf8 dual_server.py
