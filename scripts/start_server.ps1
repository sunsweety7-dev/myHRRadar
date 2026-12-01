# myHRRadar 서버 시작 스크립트 (작업 스케줄러가 호출)
# - 8002 포트에 이미 서버가 있으면 중복 실행하지 않고 종료한다.
# - 서버는 포그라운드로 돈다. 스케줄러 작업이 이 스크립트를 붙잡고 있는 동안 서버가 살아 있는 것이다.
# - 로그는 logs\server_YYYYMMDD.log 에 쌓인다 (.gitignore 대상).

$ErrorActionPreference = 'Stop'
$ProjectDir = Split-Path -Parent $PSScriptRoot
$Port = 8002
$LogDir = Join-Path $ProjectDir 'logs'
$LogFile = Join-Path $LogDir ("server_" + (Get-Date -Format 'yyyyMMdd') + ".log")

if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    Write-Output "[myHRRadar] 포트 $Port 에서 이미 서버가 실행 중입니다. 중복 실행하지 않습니다."
    exit 0
}

if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }

Set-Location -Path $ProjectDir
$env:PYTHONUTF8 = '1'

# 실제 python.exe를 찾는다. WindowsApps의 python.exe는 스토어 연결용 스텁이라
# 작업 스케줄러(숨김 창)에서 실행하면 아무 출력 없이 실패한다. HR_PYTHON 환경변수로 직접 지정할 수도 있다.
$Python = $env:HR_PYTHON
if (-not $Python) {
    $Python = Get-Command python -All -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -notlike '*\WindowsApps\*' } |
        Select-Object -First 1 -ExpandProperty Source
}
if (-not $Python) {
    "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] python.exe를 찾지 못했습니다 (HR_PYTHON 환경변수로 경로 지정)" | Out-File -FilePath $LogFile -Append -Encoding utf8
    exit 1
}
"[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] python: $Python" | Out-File -FilePath $LogFile -Append -Encoding utf8
"[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] 서버 시작 요청 (port $Port)" | Out-File -FilePath $LogFile -Append -Encoding utf8

# --reload 는 감시 프로세스가 하나 더 뜨므로 상시 실행에서는 쓰지 않는다 (run.bat 의 개발용 실행과 다름)
# uvicorn은 INFO 로그를 stderr로 쓴다. Windows PowerShell 5.1에서 'Stop' 상태로 stderr를 리디렉션하면
# 첫 로그 줄에서 종료 오류가 나므로, 서버 실행 구간은 'Continue'로 둔다.
$ErrorActionPreference = 'Continue'
& $Python -m uvicorn backend.main:app --host 127.0.0.1 --port $Port *>> $LogFile
exit $LASTEXITCODE
