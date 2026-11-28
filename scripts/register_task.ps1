# myHRRadar 작업 스케줄러 등록/해제/상태 확인
# 사용법 (PowerShell, 프로젝트 루트에서):
#   powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Action Register   # 등록: 로그온 시 서버 자동 시작
#   powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Action Status     # 상태 확인
#   powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Action Unregister # 해제 (작업 삭제)
#   ... -Action Unregister -StopServer                                                    # 해제 + 실행 중인 서버도 종료
# 등록은 현재 사용자 계정 기준이다(관리자 권한 불필요). 로그온 전(잠금 화면 이전) 시작은 관리자 권한이 필요하다.

param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('Register', 'Unregister', 'Status')]
    [string]$Action,
    [switch]$StopServer
)

$ErrorActionPreference = 'Stop'
$TaskName = 'myHRRadar Server'
$ProjectDir = Split-Path -Parent $PSScriptRoot
$StartScript = Join-Path $PSScriptRoot 'start_server.ps1'
$Port = 8002

function Get-ServerPid {
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($conn) { return $conn.OwningProcess }
    return $null
}

switch ($Action) {
    'Register' {
        if (-not (Test-Path $StartScript)) { throw "시작 스크립트가 없습니다: $StartScript" }
        $user = "$env:USERDOMAIN\$env:USERNAME"

        $taskAction = New-ScheduledTaskAction -Execute 'powershell.exe' `
            -Argument ("-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$StartScript`"") `
            -WorkingDirectory $ProjectDir
        # 로그온 시 시작. PC를 켜고 Windows에 로그인하면 서버가 뜬다.
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
        $settings = New-ScheduledTaskSettingsSet `
            -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -StartWhenAvailable `
            -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -MultipleInstances IgnoreNew `
            -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

        Register-ScheduledTask -TaskName $TaskName -Action $taskAction -Trigger $trigger `
            -Settings $settings -Principal $principal `
            -Description 'myHRRadar HR 브리핑·법령 레이더 서버 (로그온 시 자동 시작, 놓친 작업은 시작 시 보충)' `
            -Force | Out-Null
        Write-Output "[등록 완료] '$TaskName' — 다음 로그온부터 자동 시작됩니다."
        Write-Output "지금 바로 시작하려면: Start-ScheduledTask -TaskName '$TaskName'"
    }

    'Unregister' {
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($task) {
            Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
            Write-Output "[해제 완료] '$TaskName' 작업을 삭제했습니다."
        } else {
            Write-Output "[해제] '$TaskName' 작업이 없습니다."
        }
        if ($StopServer) {
            $pid8002 = Get-ServerPid
            if ($pid8002) {
                $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId=$pid8002").CommandLine
                if ($cmd -and $cmd -match 'backend\.main:app') {
                    Stop-Process -Id $pid8002 -Force
                    Write-Output "[서버 종료] PID $pid8002 (포트 $Port)"
                } else {
                    Write-Output "[서버 종료 건너뜀] 포트 $Port 의 프로세스가 myHRRadar 서버가 아닙니다. 직접 확인하세요."
                }
            } else {
                Write-Output "[서버 종료] 포트 $Port 에서 실행 중인 서버가 없습니다."
            }
        }
    }

    'Status' {
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($task) {
            $info = Get-ScheduledTaskInfo -TaskName $TaskName
            Write-Output ("작업: '{0}' · 상태: {1} · 마지막 실행: {2} · 마지막 결과: {3}" -f $TaskName, $task.State, $info.LastRunTime, $info.LastTaskResult)
        } else {
            Write-Output "작업 '$TaskName' 이 등록되어 있지 않습니다."
        }
        $pid8002 = Get-ServerPid
        if ($pid8002) { Write-Output "서버: 포트 $Port 리스닝 중 (PID $pid8002)" } else { Write-Output "서버: 포트 $Port 에서 실행 중이 아닙니다." }
    }
}
