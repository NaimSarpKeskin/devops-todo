<#
Sends demo traffic to the to-do app. Works in Windows PowerShell 5.1 and PowerShell 7.

Normal traffic:   powershell -ExecutionPolicy Bypass -File .\scripts\generate-traffic.ps1
Fire the alert:   powershell -ExecutionPolicy Bypass -File .\scripts\generate-traffic.ps1 -Seconds 150 -ErrorPercent 30
#>
param(
    [ValidateRange(1, 3600)][int]$Seconds = 60,
    [ValidateRange(0, 100)][int]$ErrorPercent = 2,
    [ValidateRange(0, 100)][int]$SlowPercent = 2,
    [string]$BaseUrl = 'http://127.0.0.1:8000'
)

$ProgressPreference = 'SilentlyContinue'
$counts = @{}

function Send-Request([string]$Method, [string]$Path, [string]$Body) {
    $params = @{ Uri = "$BaseUrl$Path"; Method = $Method; UseBasicParsing = $true; TimeoutSec = 15 }
    if ($Body) { $params.Body = $Body; $params.ContentType = 'application/json' }
    $response = $null
    try {
        $response = Invoke-WebRequest @params
        $status = [int]$response.StatusCode
    } catch {
        # PowerShell throws on 4xx/5xx answers. Those are expected here, so just read the status code.
        if ($_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode } else { $status = 'no answer' }
    }
    $script:counts["$status"] = 1 + $script:counts["$status"]
    return $response
}

if (-not (Send-Request GET '/health')) {
    Write-Host "The app does not answer at $BaseUrl. Start it first: docker compose up -d --build" -ForegroundColor Red
    exit 1
}
$counts.Clear()

Write-Host "Sending traffic for $Seconds s (errors: $ErrorPercent %, slow: $SlowPercent %) ..."
$end = (Get-Date).AddSeconds($Seconds)
while ((Get-Date) -lt $end) {
    $dice = Get-Random -Minimum 0 -Maximum 100
    if ($dice -lt $ErrorPercent) {
        $null = Send-Request GET '/demo/error'                      # 500 -> error log
    } elseif ($dice -lt $ErrorPercent + $SlowPercent) {
        $null = Send-Request GET '/demo/slow?seconds=2'             # slow -> warning log
    } elseif ($dice -ge 97) {
        $null = Send-Request DELETE '/tasks/999999'                 # 404 -> warning log
    } elseif ($dice -ge 70) {
        # Add a task and delete it again, so the list does not grow forever
        $created = Send-Request POST '/tasks' '{"title": "demo task"}'
        if ($created) { $null = Send-Request DELETE "/tasks/$(($created.Content | ConvertFrom-Json).id)" }
    } else {
        $null = Send-Request GET '/tasks'
    }
    Start-Sleep -Milliseconds 150
}

Write-Host 'Done. Answers by HTTP status:'
$counts.GetEnumerator() | Sort-Object Name | ForEach-Object { Write-Host ("  {0}: {1}" -f $_.Name, $_.Value) }
