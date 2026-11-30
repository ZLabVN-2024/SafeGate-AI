# Cài mới từ CSDL trống; không nạp dữ liệu cá nhân từ máy cũ.
# powershell -ExecutionPolicy Bypass -File .\cai_dat.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

foreach ($tool in "uv", "docker") {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        Write-Host "Thiếu '$tool'. Xem CAI_DAT.md mục 1." -ForegroundColor Red
        exit 1
    }
}

if (-not (Test-Path .env)) {
    $jwtSecret = [guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")
    $gatewayKey = [guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")
    $template = Get-Content .env.example -Raw
    $template = $template.Replace("replace-with-a-random-secret-at-least-32-bytes", $jwtSecret)
    $template = $template.Replace("replace-with-a-separate-random-gateway-key", $gatewayKey)
    [System.IO.File]::WriteAllText((Join-Path $PSScriptRoot ".env"), $template)
    Write-Host "Đã tạo .env với khóa ngẫu nhiên riêng."
}

Write-Host "Cài thư viện Python (lần đầu tải PyTorch CUDA, dung lượng vài GB)..."
uv sync --locked --no-dev
if ($LASTEXITCODE -ne 0) { throw "uv sync thất bại" }

Write-Host "Khởi động riêng PostgreSQL..."
docker compose up -d --wait postgres
if ($LASTEXITCODE -ne 0) { throw "Khởi động PostgreSQL thất bại" }

uv run checkin init-db
if ($LASTEXITCODE -ne 0) { throw "Khởi tạo CSDL thất bại" }
uv run checkin models
if ($LASTEXITCODE -ne 0) { throw "Tải model thất bại" }
uv run checkin seed-demo --camera-id lane-1 --source 0
if ($LASTEXITCODE -ne 0) { throw "Tạo camera mẫu thất bại" }

Write-Host ""
Write-Host 'Tạo admin: uv run checkin create-user admin --password "MAT_KHAU_CUA_BAN" --role admin'
Write-Host "Chạy web: uv run checkin api --port 8001 -> http://127.0.0.1:8001" -ForegroundColor Green
Write-Host "Chạy worker và gateway theo CAI_DAT.md."
