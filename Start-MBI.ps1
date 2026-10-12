<#
.SYNOPSIS
    Khởi động MBI Platform trên Windows với Admin Console và Realtime Engine.

.DESCRIPTION
    Script khởi động hệ thống MBI native trên Windows:
    - Nạp cấu hình từ .env
    - Khởi chạy Admin Console tại http://127.0.0.1:8501
    - Chạy ngầm Realtime Engine để bắt tin và phân tích ngay trong phiên làm việc
    - Tự động mở trình duyệt web (có thể tắt bằng -NoBrowser)

.PARAMETER Profile
    Profile cần kích hoạt realtime (mặc định: mti). Có thể truyền nhiều profile cách nhau bởi dấu phẩy (ví dụ: mti,sni).

.PARAMETER NoBrowser
    Không tự động mở trình duyệt web.

.PARAMETER NoRealtime
    Chỉ khởi động Admin Console, không bật Realtime Engine.
#>
param(
    [string]$Profile = "mti",
    [switch]$NoBrowser,
    [switch]$NoRealtime
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSCommandPath
Push-Location $root

try {
    # Đảm bảo console hiển thị đúng tiếng Việt UTF-8
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8

    Write-Host ""
    Write-Host "=======================================================" -ForegroundColor Cyan
    Write-Host "     MBI - MB Intelligence Platform (Windows Native)   " -ForegroundColor Cyan
    Write-Host "=======================================================" -ForegroundColor Cyan
    Write-Host ""

    # Kiểm tra tệp .env
    if (-not (Test-Path "$root\.env")) {
        Write-Warning "Chưa tìm thấy tệp .env! Vui lòng copy .env.example sang .env và điền thông tin xác thực."
    }

    if ($NoRealtime) {
        $env:MBI_SESSION_REALTIME = "0"
        Write-Host "Chế độ: Chỉ chạy Admin Console (Realtime: TẮT)" -ForegroundColor Yellow
    } else {
        $env:MBI_SESSION_REALTIME = "1"
        $env:MBI_REALTIME_PROFILES = $Profile
        Write-Host "Chế độ: Admin Console + Realtime Engine cho [$Profile]" -ForegroundColor Green
    }

    # Resolve dotenv port using the same environment precedence as start.py.
    if (-not $env:MBI_PORT -and (Test-Path "$root\.env")) {
        $portLine = Get-Content "$root\.env" | Where-Object { $_ -match '^\s*MBI_PORT\s*=' } | Select-Object -First 1
        if ($portLine) { $env:MBI_PORT = ($portLine -split '=', 2)[1].Trim() }
    }
    $consolePort = 8501
    if ($env:MBI_PORT) {
        if (-not [int]::TryParse($env:MBI_PORT, [ref]$consolePort) -or $consolePort -lt 1 -or $consolePort -gt 65535) {
            throw 'MBI_PORT must be an integer between 1 and 65535'
        }
    }
    $browserJob = $null
    if (-not $NoBrowser) {
        $browserJob = Start-Job -ArgumentList $consolePort -ScriptBlock {
            param($port)
            $url = "http://127.0.0.1:$port"
            for ($attempt = 0; $attempt -lt 30; $attempt++) {
                try {
                    $health = Invoke-RestMethod "$url/health" -TimeoutSec 1
                    if ($health.service -eq 'mbi-admin-api') { Start-Process $url; return }
                } catch { }
                Start-Sleep -Seconds 1
            }
            Write-Warning "Console did not become ready at $url within 60 seconds."
        }
    }

    # Chọn Python runner thích hợp (ưu tiên .venv nếu có, fallback uv run hoặc python)
    $pythonBin = "$root\.venv\Scripts\python.exe"
    if (Test-Path $pythonBin) {
        & $pythonBin "$root\start.py"
    } elseif (Get-Command uv -ErrorAction SilentlyContinue) {
        uv run python "$root\start.py"
    } else {
        python "$root\start.py"
    }
}
finally {
    if ($browserJob) {
        Receive-Job $browserJob
        Stop-Job $browserJob
        Remove-Job $browserJob
    }
    Pop-Location
}
