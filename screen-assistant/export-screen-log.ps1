<#
.SYNOPSIS
  Turns what Screenpipe recorded into one readable text file per day, so a
  Claude scheduled task can review it.

.DESCRIPTION
  - Reads screen text from Screenpipe's local API (http://localhost:3030).
  - Writes screenlog-YYYY-MM-DD.md into the output folder, one file per day.
  - Only finished days are written (not today). Any of the last 7 days that
    has no file yet is filled in, so weekends and days the laptop was off are
    caught up automatically.
  - Removes duplicate text (the same screen is captured many times).
  - Skips audio and keyboard input entirely, and skips the apps listed in
    -ExcludeApps (password managers etc.).
  - Deletes screenlog files older than -KeepDays (default 30).
  - Writes what it did to export-log.txt in the output folder.

.EXAMPLE
  Test run (writes test-screenlog-today.md for today so far):
    powershell -ExecutionPolicy Bypass -File .\export-screen-log.ps1 -Test

.NOTES
  ASCII only on purpose: Windows PowerShell 5.1 misreads non-ASCII characters
  in scripts saved without a byte-order mark.
#>
param(
    [string]$OutputFolder = (Join-Path $env:USERPROFILE "Documents\ScreenLog"),
    [int]$DaysBack = 7,
    [int]$KeepDays = 30,
    [string]$ApiBase = "http://localhost:3030",
    [int]$MaxCharsPerDay = 150000,
    [int]$MaxCharsPerEntry = 400,
    [string[]]$ExcludeApps = @("1Password", "KeePass", "Bitwarden", "LastPass", "Dashlane"),
    [switch]$Test
)

$ErrorActionPreference = "Stop"
$inv = [Globalization.CultureInfo]::InvariantCulture

if (-not (Test-Path $OutputFolder)) {
    New-Item -ItemType Directory -Path $OutputFolder | Out-Null
}
$logFile = Join-Path $OutputFolder "export-log.txt"

function Write-Log([string]$msg) {
    $line = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss", $inv) + "  " + $msg
    Write-Host $line
    Add-Content -Path $logFile -Value $line
}

# Headers for Screenpipe's local API. Newer versions require an API key; if
# you set SCREENPIPE_LOCAL_API_KEY (see README step 3) it is sent along.
$headers = @{
    "X-Screenpipe-Client" = "api"
    "X-Screenpipe-Agent"  = "unknown"
}
if ($env:SCREENPIPE_LOCAL_API_KEY) {
    $headers["Authorization"] = "Bearer " + $env:SCREENPIPE_LOCAL_API_KEY
}

# 1. Is Screenpipe running?
try {
    Invoke-RestMethod -Uri "$ApiBase/health" -TimeoutSec 10 | Out-Null
}
catch {
    Write-Log "ERROR: Screenpipe is not reachable at $ApiBase. Is the Screenpipe app open?"
    exit 1
}

function Format-Utc([datetime]$t) {
    return $t.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", $inv)
}

function Convert-Timestamp($ts) {
    if ($ts -is [datetime]) { return $ts.ToLocalTime() }
    $styles = [Globalization.DateTimeStyles]"AssumeUniversal, AdjustToUniversal"
    return [datetime]::Parse([string]$ts, $inv, $styles).ToLocalTime()
}

# Fetch all screen-text records between two local times, page by page.
function Get-ScreenRecords([datetime]$fromLocal, [datetime]$toLocal) {
    $records = New-Object System.Collections.Generic.List[object]
    $offset = 0
    $pageSize = 20
    while ($true) {
        $url = "$ApiBase/search?content_type=all&limit=$pageSize&offset=$offset" +
               "&start_time=" + [uri]::EscapeDataString((Format-Utc $fromLocal)) +
               "&end_time=" + [uri]::EscapeDataString((Format-Utc $toLocal))
        $resp = Invoke-RestMethod -Uri $url -Headers $headers -TimeoutSec 60
        if (-not $resp.data) { break }
        $page = @($resp.data)
        if ($page.Count -eq 0) { break }
        foreach ($item in $page) { $records.Add($item) }
        $offset += $page.Count
        if ($resp.pagination -and $offset -ge [int]$resp.pagination.total) { break }
        if ($offset -ge 20000) { break }   # safety stop
    }
    return , $records
}

function Test-Excluded([string]$app, [string]$window) {
    foreach ($ex in $ExcludeApps) {
        if ($app -like "*$ex*" -or $window -like "*$ex*") { return $true }
    }
    return $false
}

# Build the markdown for one day (or part of a day).
function New-DayLog([datetime]$dayStart, [datetime]$dayEnd, [string]$title) {
    $all = New-Object System.Collections.Generic.List[object]

    # Query hour by hour to keep each request small.
    $cursor = $dayStart
    while ($cursor -lt $dayEnd) {
        $next = $cursor.AddHours(1)
        if ($next -gt $dayEnd) { $next = $dayEnd }
        try {
            $raw = Get-ScreenRecords $cursor $next
        }
        catch {
            Write-Log ("WARNING: could not read " + $cursor.ToString("yyyy-MM-dd HH:mm", $inv) + ": " + $_.Exception.Message)
            $raw = @()
        }
        foreach ($item in $raw) {
            $type = [string]$item.type
            if ($type -match "audio|input") { continue }   # never keep audio or keystrokes
            $c = $item.content
            if (-not $c -or -not $c.text) { continue }
            $app = [string]$c.app_name
            $win = [string]$c.window_name
            if (-not $app) { $app = "(unknown app)" }
            if (Test-Excluded $app $win) { continue }
            $text = ([string]$c.text -replace "\s+", " ").Trim()
            if ($text.Length -lt 20) { continue }
            try { $t = Convert-Timestamp $c.timestamp } catch { continue }
            $all.Add([pscustomobject]@{ Time = $t; App = $app; Window = $win; Text = $text })
        }
        $cursor = $next
    }

    if ($all.Count -eq 0) { return $null }

    $sorted = @($all | Sort-Object Time)

    # Approximate time per app: gap to the next record, ignoring gaps over 5 min (idle).
    $minutesByApp = @{}
    $activeMinutes = 0.0
    for ($i = 0; $i -lt $sorted.Count - 1; $i++) {
        $gap = ($sorted[$i + 1].Time - $sorted[$i].Time).TotalMinutes
        if ($gap -gt 0 -and $gap -le 5) {
            $a = $sorted[$i].App
            if (-not $minutesByApp.ContainsKey($a)) { $minutesByApp[$a] = 0.0 }
            $minutesByApp[$a] += $gap
            $activeMinutes += $gap
        }
    }

    $sb = New-Object System.Text.StringBuilder
    [void]$sb.AppendLine("# Screen log - $title")
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("Exported from Screenpipe by export-screen-log.ps1. Times and minutes are approximate.")
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("Active: " + $sorted[0].Time.ToString("HH:mm", $inv) + " - " +
        $sorted[-1].Time.ToString("HH:mm", $inv) + " (about " +
        [math]::Round($activeMinutes / 60, 1).ToString($inv) + " h of screen activity)")
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("## Time by app (approx.)")
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("| App | Minutes |")
    [void]$sb.AppendLine("|---|---|")
    foreach ($kv in ($minutesByApp.GetEnumerator() | Sort-Object Value -Descending)) {
        if ($kv.Value -ge 1) {
            [void]$sb.AppendLine("| " + $kv.Key + " | " + [math]::Round($kv.Value).ToString($inv) + " |")
        }
    }
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("## Timeline (screen text, duplicates removed)")

    $seen = New-Object 'System.Collections.Generic.HashSet[string]'
    $lastHeader = ""
    $truncated = $false
    foreach ($r in $sorted) {
        $key = $r.Text.ToLowerInvariant()
        if (-not $seen.Add($key)) { continue }
        $header = $r.App + " | " + $r.Window
        if ($header -ne $lastHeader) {
            [void]$sb.AppendLine("")
            [void]$sb.AppendLine("### " + $r.Time.ToString("HH:mm", $inv) + " - " + $r.App + " - " + $r.Window)
            $lastHeader = $header
        }
        $text = $r.Text
        if ($text.Length -gt $MaxCharsPerEntry) { $text = $text.Substring(0, $MaxCharsPerEntry) + " ..." }
        [void]$sb.AppendLine("- " + $r.Time.ToString("HH:mm", $inv) + " " + $text)
        if ($sb.Length -gt $MaxCharsPerDay) { $truncated = $true; break }
    }
    if ($truncated) {
        [void]$sb.AppendLine("")
        [void]$sb.AppendLine("(Log cut off at $MaxCharsPerDay characters to keep it readable.)")
    }
    return $sb.ToString()
}

$utf8 = New-Object System.Text.UTF8Encoding $false

if ($Test) {
    $start = (Get-Date).Date
    $md = New-DayLog $start (Get-Date) ("TEST, today so far (" + $start.ToString("yyyy-MM-dd", $inv) + ")")
    $path = Join-Path $OutputFolder "test-screenlog-today.md"
    if ($md) {
        [IO.File]::WriteAllText($path, $md, $utf8)
        Write-Log "TEST: wrote $path"
    }
    else {
        Write-Log "TEST: Screenpipe returned no screen text for today yet."
    }
    exit 0
}

# 2. Write any finished day from the last $DaysBack days that has no file yet.
for ($i = $DaysBack; $i -ge 1; $i--) {
    $day = (Get-Date).Date.AddDays(-$i)
    $name = "screenlog-" + $day.ToString("yyyy-MM-dd", $inv) + ".md"
    $path = Join-Path $OutputFolder $name
    if (Test-Path $path) { continue }
    $md = New-DayLog $day $day.AddDays(1) $day.ToString("dddd yyyy-MM-dd", $inv)
    if ($md) {
        [IO.File]::WriteAllText($path, $md, $utf8)
        Write-Log "Wrote $name"
    }
}

# 3. Delete old screen logs (reviews are kept).
$cutoff = (Get-Date).Date.AddDays(-$KeepDays)
Get-ChildItem -Path $OutputFolder -Filter "screenlog-*.md" | Where-Object { $_.LastWriteTime -lt $cutoff } | ForEach-Object {
    Remove-Item $_.FullName
    Write-Log ("Deleted old log " + $_.Name)
}

Write-Log "Done."
