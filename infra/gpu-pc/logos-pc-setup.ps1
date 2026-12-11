# logos-pc-setup.ps1: sets up a Windows PC to run the local model for Logos, in one go.
#
# Not run by hand: Logos gives one line to paste into PowerShell on the PC, opened as administrator
# (right-click Start > Terminal (Admin) or Windows PowerShell (Admin)) (Models > Model PC > Link the PC,
# or scripts/logos-models pc link). That line fetches this file from your own Logos and runs it with
# Logos's address and this PC's token. It:
#   1. makes C:\llama and downloads llama.cpp (the build for this PC's graphics card) and llama-swap into
#      it, from their GitHub releases. Skipped when they are there already; -Update downloads them again.
#   2. fetches the watcher (logos-gpu-watch.ps1) from Logos and makes it start when you sign in.
#   3. writes C:\llama\logos-link.json: Logos's address and this PC's token.
#   4. lets the local network reach the model server through Windows Firewall. This is the step that needs
#      an administrator: in a PowerShell not opened as one, Windows asks at this point, and saying no leaves
#      the rest working but Logos unable to reach the model. The watcher itself never runs as administrator.
# Safe to run again: an existing config.yaml and the model files are never touched.
# After it: Logos offers the model that fits this PC once the watcher has said what the PC has, and the watcher
# downloads what Logos asks for. Model files (.gguf) are not downloaded here.
param(
    [Parameter(Mandatory = $true)][string]$Url,
    [Parameter(Mandatory = $true)][string]$Token,
    [switch]$Update
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'            # the progress bar makes downloads many times slower
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$Dir  = 'C:\llama'
$Task = 'Logos GPU watch'
$Rule = 'Logos model server'
$Port = 8080
$Url  = $Url.TrimEnd('/')

function Say($text) { Write-Host "  $text" }

function Get-Asset($repo, $pattern) {
    # The newest release of a GitHub project that has a file matching $pattern: its name and address.
    $releases = Invoke-RestMethod -Uri "https://api.github.com/repos/$repo/releases?per_page=10" -UseBasicParsing
    foreach ($r in $releases) {
        foreach ($a in $r.assets) {
            if ($a.name -match $pattern) { return @{ name = $a.name; url = $a.browser_download_url } }
        }
    }
    throw "No file matching $pattern in the releases of $repo."
}

function Install-Zip($asset) {
    $tmp = Join-Path $env:TEMP $asset.name
    Say "Downloading $($asset.name)..."
    Invoke-WebRequest -Uri $asset.url -OutFile $tmp -UseBasicParsing
    Expand-Archive -Path $tmp -DestinationPath $Dir -Force
    Remove-Item $tmp -ErrorAction SilentlyContinue
}

function Move-Up($exe) {
    # Some archives hold their files in a folder: bring that folder's files up into $Dir.
    if (Test-Path (Join-Path $Dir $exe)) { return }
    $found = Get-ChildItem $Dir -Recurse -Filter $exe -File -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found) { Get-ChildItem $found.DirectoryName -File | Move-Item -Destination $Dir -Force }
}

function Get-Build {
    # Which llama.cpp build suits this PC: CUDA 13 for an NVIDIA card with driver 580 or newer, CUDA 12 for an
    # older driver, Vulkan for any other card.
    $cards = @(Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | ForEach-Object { $_.Name })
    if (-not ($cards -match 'NVIDIA')) { return 'vulkan' }
    $major = 0
    try {
        $line = (& nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>$null | Select-Object -First 1)
        if ($line -match '^\s*(\d+)') { $major = [int]$Matches[1] }
    } catch { }
    if ($major -ge 580) { return 'cuda-13' }
    return 'cuda-12'
}

Write-Host "Setting up this PC to run the local model for Logos ($Url)"
$Admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $Admin) { Say 'This PowerShell was not opened as administrator: Windows will ask once, for the firewall.' }

if (-not ($Url -match '^https?://[^\s''"]+$')) { throw "Not an address: $Url" }
if (-not ($Token -match '^[A-Za-z0-9_\-]{20,200}$')) { throw 'The token does not look right: copy the whole line from Logos again.' }

New-Item -ItemType Directory -Path $Dir -Force | Out-Null

# An older watcher, and the programs it runs, are stopped first so their files can be replaced.
& schtasks /End /TN $Task 2>$null | Out-Null
# Also a watcher running outside the task, or one in the middle of restarting itself after an update (the
# watcher keeps itself current since version 4): only one watcher runs at a time, so one left here would
# keep the new one from starting.
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -and
                   ($_.CommandLine.Contains('logos-gpu-watch.ps1') -or $_.CommandLine.Contains('logos-gpu-restart.ps1')) } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
$have = (Test-Path (Join-Path $Dir 'llama-server.exe')) -and (Test-Path (Join-Path $Dir 'llama-swap.exe'))
if ($Update -or -not $have) {
    Get-Process llama-swap, llama-server -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    $build = Get-Build
    Say "Graphics: the $build build of llama.cpp"
    if ($build -eq 'vulkan') {
        Install-Zip (Get-Asset 'ggml-org/llama.cpp' '^llama-b\d+-bin-win-vulkan-x64\.zip$')
    } else {
        $v = if ($build -eq 'cuda-13') { '13' } else { '12' }
        Install-Zip (Get-Asset 'ggml-org/llama.cpp' "^llama-b\d+-bin-win-cuda-$v\.\d+-x64\.zip$")
        Install-Zip (Get-Asset 'ggml-org/llama.cpp' "^cudart-llama-bin-win-cuda-$v\.\d+-x64\.zip$")
    }
    Move-Up 'llama-server.exe'
    Install-Zip (Get-Asset 'mostlygeek/llama-swap' '^llama-swap_\d+_windows_amd64\.zip$')
    Move-Up 'llama-swap.exe'
    if (-not (Test-Path (Join-Path $Dir 'llama-server.exe'))) { throw "llama-server.exe is not in $Dir after the download." }
    if (-not (Test-Path (Join-Path $Dir 'llama-swap.exe'))) { throw "llama-swap.exe is not in $Dir after the download." }
} else {
    Say 'llama.cpp and llama-swap are here already (run the line with -Update at its end for the newest).'
}

Say 'Fetching the watcher from Logos...'
$watch = Join-Path $Dir 'logos-gpu-watch.ps1'
$new = "$watch.new"
Invoke-WebRequest -Uri "$Url/api/v2/model-pc/watch.ps1" -OutFile $new -UseBasicParsing
if (-not ((Get-Content $new -TotalCount 1) -match 'logos-gpu-watch\.ps1')) { Remove-Item $new; throw 'Logos did not send the watcher: is the address right?' }
Move-Item $new $watch -Force

Set-Content (Join-Path $Dir 'logos-link.json') (@{ url = $Url; token = $Token } | ConvertTo-Json -Compress)

& schtasks /Create /F /TN $Task /SC ONLOGON /RL LIMITED /TR "powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File $watch" | Out-Null
& schtasks /Run /TN $Task | Out-Null
Say 'The watcher is running, and starts when you sign in.'

if (Get-NetFirewallRule -DisplayName $Rule -ErrorAction SilentlyContinue) {
    Say 'Windows Firewall already lets the local network reach the model server.'
} else {
    try {
        if ($Admin) {
            New-NetFirewallRule -DisplayName $Rule -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port -RemoteAddress LocalSubnet | Out-Null
            Say 'Windows Firewall now lets the local network reach the model server (port 8080).'
        } else {
            Say 'Windows will ask to let the local network reach the model server (port 8080)...'
            $cmd = "New-NetFirewallRule -DisplayName '$Rule' -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port -RemoteAddress LocalSubnet"
            Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile', '-Command', $cmd
        }
    } catch {
        Say 'The firewall was not changed: Logos cannot reach the model until this line is run again in a PowerShell opened as administrator.'
    }
}

Write-Host ''
Write-Host 'Done. In Logos, Models > Model PC should say it has heard from this PC within 10 seconds.'
Write-Host 'Next, in Logos: it offers the model that fits this PC, and this PC downloads it. (Or put a .gguf file here and Add a model there.)'
