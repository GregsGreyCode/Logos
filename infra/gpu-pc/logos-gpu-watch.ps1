# logos-gpu-watch.ps1: runs the local model (llama-swap) on this PC for Logos.
#
# On the PC that runs the model. Every 10 seconds it:
#   1. asks Logos which models llama-swap should serve and with which settings (when this PC is linked,
#      below), writes config.yaml from the answer and restarts llama-swap when the settings changed or
#      someone pressed "Restart the model server" in Logos. So models are added, changed and restarted
#      from Logos (Models page, or scripts/logos-models pc) and nothing is typed here. A model Logos asks for
#      is downloaded from huggingface.co into C:\llama\models, in the background, going on where it stopped.
#   2. looks for a running game:
#      - a game starts      -> llama-swap and llama-server are stopped (the GPU memory is freed at once);
#      - no game for 2 min  -> llama-swap is started again, hidden; the model loads on the next request.
# It also starts llama-swap at logon, so it doubles as the launcher.
# Logos handles a gap by itself: messages wait and are answered when the model is back
# (docs/model-downtime.md).
#
# What Logos can and cannot do here. Logos sends settings (a model file, a window, a thinking level...),
# never a command. This script builds llama-server's command line itself, only from those fields, only
# for .gguf files that exist on this PC, and always for llama-server.exe in $Dir. Until Logos holds at
# least one model, config.yaml is left as it is (the first one written keeps a copy, config.yaml.before-logos).
#
# Install (once, as yourself, no admin needed):
#   schtasks /Create /TN "Logos GPU watch" /SC ONLOGON /RL LIMITED /TR "powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File C:\llama\logos-gpu-watch.ps1"
#   schtasks /Run /TN "Logos GPU watch"
# Link this PC to Logos (once): in Logos, Models > Model PC > Link (or scripts/logos-models pc link) gives
# one line to paste into PowerShell here. It writes C:\llama\logos-link.json (Logos's address and this
# PC's token); the running watcher picks it up within 10 seconds. Delete the file to unlink.
# Pause it (model stays off):  schtasks /End /TN "Logos GPU watch"  then stop llama-swap.
# Its log: C:\llama\gpu-watch.log
# After copying a new version of this file:
#   schtasks /End /TN "Logos GPU watch"
#   schtasks /Run /TN "Logos GPU watch"

$Version  = '3'                              # told to Logos, so the Models page can say the script is old
$Dir      = 'C:\llama'                       # llama-swap.exe, llama-server.exe and config.yaml
$Listen   = '0.0.0.0:8080'
$QuietFor = 120                              # seconds with no game before the model comes back

# A game is a process run from one of these folders...
$GameDirs = @('\steamapps\common\', '\Epic Games\', '\XboxGames\', '\GOG Galaxy\Games\', '\EA Games\')
# ...except these (launchers, crash reporters, helpers that live in the same folders).
$NotGames = @('EpicGamesLauncher', 'EpicWebHelper', 'UnrealCEFSubProcess', 'steamwebhelper', 'GalaxyClient',
              'EADesktop', 'start_protected_game', 'EasyAntiCheat', 'EasyAntiCheat_EOS', 'QtWebEngineProcess')
# ...and anything whose name looks like a crash reporter or a helper (they can outlive the game).
$NotGameLike = @('*crash*', '*helper*', '*updater*', '*report*', '*cefsub*', '*webview*')
# Games installed anywhere else, by process name without .exe (e.g. 'javaw' for Minecraft).
$Extra    = @()

$Log = Join-Path $Dir 'gpu-watch.log'
function Say($text) { Add-Content $Log ("{0:yyyy-MM-dd HH:mm:ss}  {1}" -f (Get-Date), $text) }

function Find-Game {
    Get-Process | Where-Object {
        $path = $_.Path
        $name = $_.Name
        ($NotGames -notcontains $name) -and -not ($NotGameLike | Where-Object { $name -like $_ }) -and (
            ($Extra -contains $_.Name) -or
            ($path -and ($GameDirs | Where-Object { $path -like "*$_*" })))
    } | Select-Object -First 1
}

function Start-Model {
    if (-not (Get-Process llama-swap -ErrorAction SilentlyContinue)) {
        Start-Process (Join-Path $Dir 'llama-swap.exe') -WorkingDirectory $Dir -WindowStyle Hidden `
            -ArgumentList '--config', 'config.yaml', '--listen', $Listen, '-watch-config'
        Say 'model on (llama-swap started)'
    }
}

function Stop-Model($why) {
    Stop-Process -Name llama-server, llama-swap -Force -ErrorAction SilentlyContinue
    Say "model off: $why"
}

# ── Logos's settings ─────────────────────────────────────────────────────────────────────────

$LinkFile  = Join-Path $Dir 'logos-link.json'      # {"url": "http://<logos>:8091", "token": "..."}
$StateFile = Join-Path $Dir 'logos-applied.json'   # what was last applied: {"revision": "...", "restart": 0}
$Config    = Join-Path $Dir 'config.yaml'
# Where model files are looked for, to offer them in Logos (a model anywhere else still works by its path).
$ModelDirs = @($Dir, (Join-Path $env:USERPROFILE '.lmstudio\models'), (Join-Path $env:USERPROFILE 'models'))
$Thinking  = @('default', 'off', 'low', 'high', 'xhigh')
$KvCache   = @('f16', 'q8_0', 'q4_0')
$script:Files = @(); $script:FilesAt = [datetime]::MinValue

function Read-Json($file) {
    try { if (Test-Path $file) { return (Get-Content $file -Raw | ConvertFrom-Json) } } catch { }
    return $null
}

function Find-Files {                               # the .gguf files on this PC, looked up every 5 minutes
    if (((Get-Date) - $script:FilesAt).TotalSeconds -lt 300) { return $script:Files }
    $found = @()
    foreach ($d in $ModelDirs) {
        if (Test-Path $d) {
            $found += Get-ChildItem $d -Recurse -Filter *.gguf -File -ErrorAction SilentlyContinue |
                ForEach-Object { @{ path = $_.FullName; size = $_.Length } }
        }
    }
    $script:Files = @($found | Select-Object -First 400); $script:FilesAt = Get-Date
    return $script:Files
}

function Test-Gguf($path) {                         # a plain path to a .gguf file that exists here
    return ($path -is [string]) -and ($path -match '^[A-Za-z]:\\[^"''`%$<>|&^*?\r\n\t]+\.gguf$') -and
           (Test-Path -LiteralPath $path -PathType Leaf)
}

function Get-Int($value, $low, $high, $name) {
    $n = 0
    if (-not [int]::TryParse([string]$value, [ref]$n) -or $n -lt $low -or $n -gt $high) { throw "${name}: not a number from $low to $high" }
    return $n
}

function Build-Entry($m) {                          # one model's lines of config.yaml, or an error (throw)
    $id = [string]$m.id
    if ($id -notmatch '^[A-Za-z0-9][A-Za-z0-9._/-]{0,79}$') { throw 'a model id with other than letters, digits and . _ / -' }
    if (-not (Test-Gguf $m.model)) { throw "${id}: the model file is not on this PC: $($m.model)" }
    $window   = Get-Int $m.window 2048 1048576 "$id window"
    $parallel = Get-Int $m.parallel 1 8 "$id parallel"
    $layers   = Get-Int $m.gpu_layers 0 999 "$id gpu_layers"
    $kv = [string]$m.kv_cache;  if ($KvCache -notcontains $kv) { throw "${id}: unknown kv_cache" }
    $th = [string]$m.thinking;  if ($Thinking -notcontains $th) { throw "${id}: unknown thinking level" }
    $gpu = "-ngl $layers"
    if ($null -ne $m.n_cpu_moe -and [string]$m.n_cpu_moe -ne '') { $gpu += " --n-cpu-moe $(Get-Int $m.n_cpu_moe 0 999 "$id n_cpu_moe")" }
    $last = '--jinja --metrics'
    if ($th -eq 'off') { $last += ' --reasoning-budget 0' }
    elseif ($th -ne 'default') { $last += ' --chat-template-kwargs "{\"reasoning_effort\":\"' + $th + '\"}"' }
    $lines = @("  `"$id`":", '    cmd: >',
               ('      ' + (Join-Path $Dir 'llama-server.exe') + ' --port ${PORT}'),
               "      -m `"$($m.model)`"")
    if ([string]$m.mmproj -ne '') {
        if (-not (Test-Gguf $m.mmproj)) { throw "${id}: the mmproj file is not on this PC: $($m.mmproj)" }
        $lines += "      --mmproj `"$($m.mmproj)`""
    }
    $lines += @("      -c $window --parallel $parallel --kv-unified",
                "      $gpu -b 2048 -ub 2048 --load-mode none",
                "      -fa on -ctk $kv -ctv $kv",
                "      $last", '    ttl: 0', '')
    return $lines
}

# Asks Logos; writes config.yaml when its settings changed. Returns $true when llama-swap must restart.
# ── downloads Logos asked for ───────────────────────────────────────────────

$ModelsDir = Join-Path $Dir 'models'
$script:Downloads = @()

function Sync-Downloads($wanted) {
    # Logos names files on huggingface.co: a project, a file name and the file's exact size, each checked here.
    # curl.exe (part of Windows) fetches each into $ModelsDir as <file>.part, hidden, going on where it stopped,
    # and the file gets its name when it has its full size. What is here is told to Logos on the next call.
    $report = @(); $keep = @()
    foreach ($w in @($wanted)) {
        if (-not $w) { continue }
        $repo = [string]$w.repo; $file = [string]$w.file; $size = 0
        try { $size = [long]$w.size } catch { }
        if (($repo -notmatch '^[A-Za-z0-9][A-Za-z0-9._\-]{0,95}/[A-Za-z0-9][A-Za-z0-9._\-]{0,95}$') -or
            ($file -notmatch '^[A-Za-z0-9][A-Za-z0-9._\-]{0,150}\.gguf$') -or ($size -le 0)) {
            if ($file -match '^[A-Za-z0-9][A-Za-z0-9._\-]{0,150}\.gguf$') { $report += @{ file = $file; got = 0; state = 'refused' } }
            continue
        }
        $dest = Join-Path $ModelsDir $file; $part = "$dest.part"; $keep += $part
        if (Test-Path $dest) { $report += @{ file = $file; got = (Get-Item $dest).Length; state = 'done' }; continue }
        New-Item -ItemType Directory -Path $ModelsDir -Force | Out-Null
        $got = 0
        if (Test-Path $part) { $got = (Get-Item $part).Length }
        $busy = @(Get-CimInstance Win32_Process -Filter "Name='curl.exe'" -ErrorAction SilentlyContinue |
                  Where-Object { $_.CommandLine -and $_.CommandLine.Contains($part) }).Count -gt 0
        $state = 'downloading'
        if (-not $busy) {
            if ($got -eq $size) {
                Move-Item $part $dest -Force
                $script:FilesAt = [datetime]::MinValue           # the files are looked up again at once
                Say "downloaded $file"
                $state = 'done'
            } elseif ($got -gt $size) {
                $state = 'wrong size'                            # not the file Logos expected: left for a person to look at
            } elseif ((Get-Item $Dir).PSDrive.Free -lt ($size - $got + 2GB)) {
                $state = 'no room'
            } else {
                Start-Process curl.exe -WindowStyle Hidden -ArgumentList '-L', '--fail', '--silent', '--retry', '5',
                    '-C', '-', '-o', $part, "https://huggingface.co/$repo/resolve/main/$file"
                Say "downloading $file ($([Math]::Round($got / 1GB, 1)) of $([Math]::Round($size / 1GB, 1)) GB here)"
            }
        }
        $report += @{ file = $file; got = $got; state = $state }
    }
    # A download Logos no longer asks for is stopped; what it fetched stays, so asking again goes on from there.
    Get-CimInstance Win32_Process -Filter "Name='curl.exe'" -ErrorAction SilentlyContinue | ForEach-Object {
        $line = [string]$_.CommandLine
        if ($line.Contains($ModelsDir) -and -not ($keep | Where-Object { $line.Contains($_) })) {
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
            Say 'a download no longer asked for was stopped'
        }
    }
    $script:Downloads = $report
}

function Sync-Logos($gameName) {
    $link = Read-Json $LinkFile
    if (-not $link -or -not $link.url -or -not $link.token) { return $false }
    $state = Read-Json $StateFile
    $applied = ''; $restart = -1
    if ($state) { $applied = [string]$state.revision; $restart = [int]$state.restart }
    $body = @{ watcher = $Version; applied = $applied; restart = [Math]::Max($restart, 0); game = [string]$gameName
               running = [bool](Get-Process llama-swap -ErrorAction SilentlyContinue)
               files = @(Find-Files); downloads = @($script:Downloads); error = [string]$script:SyncError } | ConvertTo-Json -Depth 4 -Compress
    try {
        $want = Invoke-RestMethod -Method Post -Uri ($link.url.TrimEnd('/') + '/api/v2/model-pc/sync') -TimeoutSec 5 `
            -Headers @{ Authorization = "Bearer $($link.token)" } -ContentType 'application/json' `
            -Body ([Text.Encoding]::UTF8.GetBytes($body))
    } catch {
        if (-not $script:Unreached) { Say "Logos not reached: $($_.Exception.Message)"; $script:Unreached = $true }
        return $false
    }
    if ($script:Unreached) { Say 'Logos reached again'; $script:Unreached = $false }
    try { Sync-Downloads $want.downloads } catch { Say "downloads: $($_.Exception.Message)" }   # never in the model's way
    $changed = $false
    $newRestart = [int]$want.restart
    if ($restart -lt 0) { $restart = $newRestart }             # first contact: an old request is not replayed
    elseif ($newRestart -gt $restart) { $changed = $true; $restart = $newRestart; Say 'restart asked for in Logos' }
    $models = @($want.models)
    if ($models.Count -gt 0 -and [string]$want.revision -ne $applied) {
        $errors = @()
        $text = @('# Written by logos-gpu-watch.ps1 from the settings kept in Logos (Models page).',
                  '# Changes made here are overwritten: change the settings in Logos.', 'models:')
        $good = 0
        foreach ($m in $models) {
            try { $text += Build-Entry $m; $good++ } catch { $errors += $_.Exception.Message }
        }
        $script:SyncError = ($errors -join '; ')
        foreach ($e in $errors) { Say "left out: $e" }
        if ($good -gt 0) {
            $backup = "$Config.before-logos"
            if ((Test-Path $Config) -and -not (Test-Path $backup)) { Copy-Item $Config $backup }
            [IO.File]::WriteAllText($Config, ($text -join "`r`n"), (New-Object Text.UTF8Encoding($false)))
            Say "config.yaml written from Logos: $good model(s)"
            $changed = $true
        }
        $applied = [string]$want.revision                      # also when nothing was usable: not retried every 10 s
    }
    $new = @{ revision = $applied; restart = $restart } | ConvertTo-Json -Compress
    if (-not $state -or $state.revision -ne $applied -or [int]$state.restart -ne $restart) {
        [IO.File]::WriteAllText($StateFile, $new, (New-Object Text.UTF8Encoding($false)))
    }
    return $changed
}

$lastGame = [datetime]::MinValue
$off = $false
$script:SyncError = ''; $script:Unreached = $false
Say "watch started (version $Version)"
while ($true) {
    $game = Find-Game
    $restart = $false
    try { $restart = Sync-Logos $(if ($game) { $game.Name } else { '' }) } catch { Say "sync failed: $($_.Exception.Message)" }
    if ($game) {
        $lastGame = Get-Date
        if (-not $off) { Stop-Model "$($game.Name) is running"; $off = $true }
    } elseif (((Get-Date) - $lastGame).TotalSeconds -ge $QuietFor) {
        if ($restart) { Stop-Model 'restarting with the settings from Logos'; Start-Sleep -Seconds 1 }
        Start-Model                               # after a game, at logon, after a restart, or if it was closed
        $off = $false
    }
    Start-Sleep -Seconds 10
}
