# 以管理员身份运行此 PowerShell 脚本，一键打通 Windows 8765 端口 -> WSL（用于手机/平板 Wi-Fi 或 Tailscale 访问）
$wslIp = (wsl hostname -I).Trim().Split(" ")[0]
if (-not $wslIp) {
    Write-Host "未获取到 WSL IP，请先确保 WSL 正在运行。" -ForegroundColor Red
    exit 1
}

Write-Host "正在将 Windows 0.0.0.0:8765 转发到 WSL ($wslIp:8765)..." -ForegroundColor Cyan
netsh interface portproxy delete v4tov4 listenport=8765 listenaddress=0.0.0.0 2>$null
netsh interface portproxy add v4tov4 listenport=8765 listenaddress=0.0.0.0 connectport=8765 connectaddress=$wslIp

Write-Host "正在放行 Windows 防火墙 TCP 8765 入站规则..." -ForegroundColor Cyan
New-NetFirewallRule -DisplayName "Paper Wiki 8765" -Direction Inbound -LocalPort 8765 -Protocol TCP -Action Allow -ErrorAction SilentlyContinue | Out-Null

Write-Host "完成！现在手机/平板连同一 Wi-Fi 或 Tailscale 访问 http://<本机IP或TailscaleIP>:8765 即可。" -ForegroundColor Green
Write-Host "提示：建议在 .env 中设置 ACCESS_TOKEN=你的口令 后再开放给局域网/手机访问。" -ForegroundColor Yellow
