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
#      A game is a program run from a games folder ($GameDirs below), or one whose process name Logos lists as a
#      game (Models > Model PC > Games); a name Logos lists as never a game is not one. Downloads pause while a
#      game runs (the part fetched stays) and go on after the same 2 minutes.
# It also starts llama-swap at logon, so it doubles as the launcher.
# To help fill the games list it tells Logos, every 5 minutes or when asked (Look now), the process names of the
# 8 largest programs with a window, and (since version 7) of those it counts as games: names only, never paths,
# window titles or user names.
# So Logos can say which models fit this PC it also tells, when it starts and once an hour, what the machine has
# (version 8): the graphics cards' names and memory, the system memory, the free space on the models' drive and
# the number of processor threads. Read from nvidia-smi, else from Windows itself; nothing is measured and no
# model is loaded for it.
# Notices (version 9): when the model stops for a game, and when it comes back, this PC shows a short notice
# (a Windows notification from "Logos"; a tray balloon if that fails). Only when the model was running, only
# when it came back after such a stop, and not when Logos' switch (Models > Pause the model) is off. A notice
# that could not be shown is told to Logos (notice_error) and appears on its page. Nothing waits for a notice.
# Staying alive (version 10): every pass of the main loop is wrapped, so an error in one pass is logged ("pass failed:
# message, line", the same message at most once a minute) and the watcher goes on. The scheduled task also runs every
# 5 minutes with no time limit, so Windows brings the watcher back if it ever ends; a second copy that finds the first
# one alive stops without a word in the log (it would be 288 lines a day; since version 11 only a stuck one is replaced). The watcher repairs its own task at start
# when it lacks that (a line "task repaired" in the log). Ended from outside (killed, power cut) nothing can be logged.
# Honest and not stuck (version 11): the repair of the task is only reported when it worked (a task made as
# administrator cannot be changed by the watcher, and Windows says so with an error that used to go unseen: the log
# said "task repaired" and nothing changed). It is also checked that the task may run beside itself
# (MultipleInstances Parallel), so a copy is started every 5 minutes even while one is stuck. When it cannot be
# repaired the reason goes to Logos (task_error) and shows on the Models page. Every pass writes the time to
# watch-alive.txt; a copy that finds the mutex held and that file older than 3 minutes ends the stuck watcher
# and takes its place ("replaced a stuck watcher"). Every WMI call has a 15 second limit, and a pass that took
# over 30 seconds is logged with the step that took longest ("slow pass").
# Models in several files (version 12): Logos may name a file in a folder of its project ("UD-IQ3_XXS/x-00001-of-00002.gguf");
# it is kept in C:\llama\models under its own name without the folder, so a split model's parts are side by side and
# llama-server, given the first, finds the rest. A file is done only when it has the size Logos gave; another size is
# "wrong size". The free space is counted for all the downloads at once, not one by one.
# Logos handles a gap by itself: messages wait and are answered when the model is back
# (docs/model-downtime.md).
#
# What Logos can and cannot do here. Logos sends settings (a model file, a window, a thinking level...),
# never a command. This script builds llama-server's command line itself, only from those fields, only
# for .gguf files that exist on this PC, and always for llama-server.exe in $Dir. Until Logos holds at
# least one model, config.yaml is left as it is (the first one written keeps a copy, config.yaml.before-logos).
#
# Install (once, as yourself, no admin needed):
#   run logos-pc-setup.ps1 (Logos gives the line), which makes the task "Logos GPU watch" (at log-on and every 5 minutes),
#   or by hand, see the task definition in Repair-Task below, then  schtasks /Run /TN "Logos GPU watch"
# Link this PC to Logos (once): in Logos, Models > Model PC > Link (or scripts/logos-models pc link) gives
# one line to paste into PowerShell here. It writes C:\llama\logos-link.json (Logos's address and this
# PC's token); the running watcher picks it up within 10 seconds. Delete the file to unlink.
# Pause it (model stays off):  schtasks /End /TN "Logos GPU watch"  then stop llama-swap.
# Its log: C:\llama\gpu-watch.log
#
# Keeping this file current (since version 4). Logos's answer names the version of the watcher it serves and
# that file's sha256. When the version is not this one, this script fetches the file from the same Logos,
# checks it against the hash, keeps this file as logos-gpu-watch.ps1.previous, puts the new one in its place
# and starts the scheduled task again. Logos never sends script text in its answer: the only file that can
# arrive is the one Logos serves at setup too, and only with the hash the answer (asked with this PC's token)
# named. A try that failed, or one for the same file, is not made again for an hour.
# To go back by hand:
#   schtasks /End /TN "Logos GPU watch"
#   Copy-Item C:\llama\logos-gpu-watch.ps1.previous C:\llama\logos-gpu-watch.ps1
#   schtasks /Run /TN "Logos GPU watch"
# (while Logos serves another version, the watcher then updates itself again, an hour after its last try).

$Version  = '12'                           # told to Logos, so the Models page can say the script is old
$Dir      = 'C:\llama'                       # llama-swap.exe, llama-server.exe and config.yaml
$Listen   = '0.0.0.0:8080'
$QuietFor = 120                              # seconds with no game before the model comes back

# A game is a process run from one of these folders...
# 7 Dec (version 6): Riot's too (Valorant, League of Legends), its launchers and helpers left out below.
$GameDirs = @('\steamapps\common\', '\Epic Games\', '\XboxGames\', '\GOG Galaxy\Games\', '\EA Games\', '\Riot Games\')
# ...except these (launchers, crash reporters, helpers that live in the same folders).
$NotGames = @('EpicGamesLauncher', 'EpicWebHelper', 'UnrealCEFSubProcess', 'steamwebhelper', 'GalaxyClient',
              'EADesktop', 'start_protected_game', 'EasyAntiCheat', 'EasyAntiCheat_EOS', 'QtWebEngineProcess',
              'RiotClientServices', 'Riot Client', 'RiotClientUx', 'RiotClientUxRender', 'LeagueClient', 'LeagueClientUx',
              'LeagueClientUxRender')
# ...and anything whose name looks like a crash reporter or a helper (they can outlive the game).
$NotGameLike = @('*crash*', '*helper*', '*updater*', '*report*', '*cefsub*', '*webview*')
# Games installed anywhere else, by process name without .exe (e.g. 'javaw' for Minecraft). Better kept in Logos
# (Models > Model PC > Games): those names come with every answer and are added to these.
$Extra    = @()
# From Logos (version 5): process names that are games, and names that are never one. Checked as names only.
$NameRule = '^[A-Za-z0-9][A-Za-z0-9 ._\-]{0,59}$'
$script:Games = @(); $script:NeverGames = @()

$Log = Join-Path $Dir 'gpu-watch.log'
function Say($text) { Add-Content $Log ("{0:yyyy-MM-dd HH:mm:ss}  {1}" -f (Get-Date), $text) }

function Find-Games {
    # Every process counted as a game now. A name given (here or in Logos) is a game even when it looks like a
    # helper; a never-a-game name never is. -contains compares without regard to case, as Windows does.
    $named = @($Extra) + @($script:Games)
    $never = @($NotGames) + @($script:NeverGames)
    Get-Process | Where-Object {
        $path = $_.Path
        $name = $_.Name
        ($never -notcontains $name) -and (
            ($named -contains $name) -or
            (-not ($NotGameLike | Where-Object { $name -like $_ }) -and $path -and ($GameDirs | Where-Object { $path -like "*$_*" })))
    }
}

function Find-Game { Find-Games | Select-Object -First 1 }      # the first one is enough to stop the model

function Get-Names($list) {                         # names from Logos's answer, checked; at most 50
    return @(@($list) | Where-Object { ($_ -is [string]) -and ($_ -match $NameRule) } | Select-Object -First 50)
}

# The process names of the largest programs with a window, at most 8: what Logos offers to add as games.
# Names only: no path, window title or user name leaves this PC.
function Get-RunningNow {
    $names = @()
    $big = Get-Process | Where-Object { $_.MainWindowHandle -ne 0 } | Sort-Object WorkingSet64 -Descending
    foreach ($p in $big) {
        $n = [string]$p.Name
        if (($n -match $NameRule) -and ($names -notcontains $n)) { $names += $n }
        if ($names.Count -ge 8) { break }
    }
    return $names
}

# 7 Dec (version 7): the process names it counts as games now, by the rules above, at most 8, sent beside
# running_now so Logos can show games found by folder too. Names only, as there.
function Get-RunningGames {
    $names = @()
    foreach ($p in @(Find-Games)) {
        $n = [string]$p.Name
        if (($n -match $NameRule) -and ($names -notcontains $n)) { $names += $n }
        if ($names.Count -ge 8) { break }
    }
    return $names
}

# ── what this PC has (version 8) ─────────────────────────────────────────────────────────────
$script:HardwareSent = [datetime]::MinValue         # when Logos last took it (told at start and hourly)

# The graphics cards and their memory in bytes, at most 4. nvidia-smi when it is there (it also says how much
# is free). Otherwise Windows' own list of display adapters: their memory is read from the registry
# (HardwareInformation.qwMemorySize, a 64-bit figure; Win32_VideoController's AdapterRAM stops at 4 GB), and a
# card whose memory is not found there is listed by name only, so Logos says "not known".
function Get-GraphicsCards {
    $cards = @()
    # nvidia-smi.exe where NVIDIA's driver puts it (Windows' own folder; an older driver's own): a fixed program,
    # with fixed arguments.
    $smi = @((Join-Path $env:SystemRoot 'System32\nvidia-smi.exe'), (Join-Path $env:ProgramFiles 'NVIDIA Corporation\NVSMI\nvidia-smi.exe')) |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    if ($smi) {
        try {
            $lines = & $smi '--query-gpu=name,memory.total,memory.free' '--format=csv,noheader,nounits' 2>$null
            foreach ($line in @($lines)) {
                $parts = @(([string]$line).Split(',') | ForEach-Object { $_.Trim() })
                $total = [long]0; $free = [long]0
                if ($parts.Count -ge 2 -and [long]::TryParse($parts[1], [ref]$total) -and $total -gt 0) {
                    $card = @{ name = [string]$parts[0]; memory = $total * 1MB }
                    if ($parts.Count -ge 3 -and [long]::TryParse($parts[2], [ref]$free)) { $card.free = $free * 1MB }
                    $cards += $card
                }
            }
        } catch { }
    }
    if ($cards.Count -eq 0) {
        $byName = @{}
        try {
            $class = 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
            Get-ChildItem $class -ErrorAction SilentlyContinue | ForEach-Object {
                $p = Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue
                if ($p -and $p.DriverDesc -and $null -ne $p.'HardwareInformation.qwMemorySize') {
                    $size = [long]0
                    $raw = $p.'HardwareInformation.qwMemorySize'       # a number, or with some drivers its 8 bytes
                    try { if ($raw -is [byte[]]) { if ($raw.Length -ge 8) { $size = [BitConverter]::ToInt64($raw, 0) } } else { $size = [long]$raw } } catch { }
                    if ($size -gt 0) { $byName[[string]$p.DriverDesc] = $size }
                }
            }
        } catch { }
        try {
            Get-CimInstance Win32_VideoController -OperationTimeoutSec 15 -ErrorAction Stop | ForEach-Object {
                $name = [string]$_.Name
                # Not a card: Windows' stand-in driver, remote desktop and virtual screens.
                if ($name -and $name -notmatch 'Basic Display|Basic Render|Remote Display|Virtual|Mirror|Indirect') {
                    $card = @{ name = $name }
                    if ($byName.ContainsKey($name)) { $card.memory = $byName[$name] }
                    $cards += $card
                }
            }
        } catch { }
    }
    return @($cards | Select-Object -First 4)
}

function Get-Hardware {
    $out = @{ gpus = @(Get-GraphicsCards) }
    try { $out.memory = [long](Get-CimInstance Win32_ComputerSystem -OperationTimeoutSec 15 -ErrorAction Stop).TotalPhysicalMemory } catch { }
    try { $out.disk_free = [long](Get-Item $Dir).PSDrive.Free } catch { }
    try { $out.threads = [int][Environment]::ProcessorCount } catch { }
    return $out
}

# -- notices on this PC (version 9) --
$NoticeApp   = 'Logos.ModelPC'
$NoticeWhere = 'Change what pauses it in Logos: Models > Pause the model.'
$script:Notify = $true; $script:NoticeError = ''; $script:Told = $false
$script:Balloon = $null; $script:BalloonAt = [datetime]::MinValue

function Register-NoticeApp {        # "Logos" as the sender; listed in Settings > System > Notifications (a local off switch too)
    $key = "HKCU:\Software\Classes\AppUserModelId\$NoticeApp"
    if (-not (Test-Path $key)) { New-Item -Path $key -Force | Out-Null }
    Set-ItemProperty -Path $key -Name DisplayName -Value 'Logos'
    Set-ItemProperty -Path $key -Name ShowInSettings -Value 1 -Type DWord
}

function Show-Notice($title, $text) {   # never waits, never throws
    if (-not $script:Notify) { return }
    try {
        if ([Diagnostics.Process]::GetCurrentProcess().SessionId -eq 0) {
            $script:NoticeError = 'the watcher does not run on the signed-in desktop'; return }
    } catch { }
    $why = ''
    try {
        $e = { param($s) [Security.SecurityElement]::Escape([string]$s) }
        $xml = '<toast><visual><binding template="ToastGeneric"><text>' + (& $e $title) + '</text><text>' + (& $e $text) +
               '</text><text placement="attribution">' + (& $e $NoticeWhere) + '</text></binding></visual></toast>'
        Register-NoticeApp
        [void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
        [void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
        $doc = New-Object Windows.Data.Xml.Dom.XmlDocument
        $doc.LoadXml($xml)
        $toast = New-Object Windows.UI.Notifications.ToastNotification $doc
        $toast.Tag = 'model'; $toast.Group = 'logos'          # "back" replaces "paused" in the notification centre
        [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($NoticeApp).Show($toast)
        $script:NoticeError = ''; return
    } catch { $why = $_.Exception.Message }
    try {                                                     # fallback: the tray balloon (Windows makes it a notification)
        Add-Type -AssemblyName System.Windows.Forms, System.Drawing
        if ($script:Balloon) { $script:Balloon.Dispose() }
        $b = New-Object System.Windows.Forms.NotifyIcon
        $b.Icon = [System.Drawing.SystemIcons]::Information; $b.Text = 'Logos'; $b.Visible = $true
        $b.ShowBalloonTip(10000, $title, "$text $NoticeWhere", [System.Windows.Forms.ToolTipIcon]::Info)
        $script:Balloon = $b; $script:BalloonAt = Get-Date   # taken away on a later round: never slept on here
        $script:NoticeError = ''
    } catch {
        $msg = "no notice could be shown: $why"
        $script:NoticeError = $msg.Substring(0, [Math]::Min(150, $msg.Length)); Say "notice: $($script:NoticeError)"
    }
}

function Start-Model {                 # true when it started llama-swap, false when it was already running (or could not start)
    if (-not (Get-Process llama-swap -ErrorAction SilentlyContinue)) {
        Start-Process (Join-Path $Dir 'llama-swap.exe') -WorkingDirectory $Dir -WindowStyle Hidden `
            -ArgumentList '--config', 'config.yaml', '--listen', $Listen, '-watch-config'
        Say 'model on (llama-swap started)'
        return $true
    }
    return $false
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
$script:PausedFor = ''                              # the game downloads wait for ('' when they may run)

# While a game runs, and for $QuietFor after it, no download runs (version 5): every curl.exe fetching into
# $ModelsDir is stopped. Its .part file stays, so the download goes on from there afterwards (curl -C -).
function Stop-Downloads($why) {
    $stopped = 0
    Get-CimInstance Win32_Process -OperationTimeoutSec 15 -Filter "Name='curl.exe'" -ErrorAction SilentlyContinue | ForEach-Object {
        $line = [string]$_.CommandLine
        if ($line.Contains($ModelsDir)) {
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
            $stopped++
        }
    }
    if ($stopped -gt 0) { Say "downloads paused: $why" }
}

function Sync-Downloads($wanted, $pausedFor) {
    # Logos names files on huggingface.co: a project, a file name and the file's exact size, each checked here.
    # curl.exe (part of Windows) fetches each into $ModelsDir as <file>.part, hidden, going on where it stopped,
    # and the file gets its name when it has its full size. What is here is told to Logos on the next call.
    # While $pausedFor names a game, none is started and each not yet whole is reported 'paused'.
    $report = @(); $keep = @()
    $ahead = [long]0                                             # what the downloads before this one still need (version 12)
    foreach ($w in @($wanted)) {
        if (-not $w) { continue }
        $repo = [string]$w.repo; $file = [string]$w.file; $size = 0
        try { $size = [long]$w.size } catch { }
        # A file may be in one or two folders of the project (version 12): each a plain name, never . or ..
        $leaf = ($file -split '/')[-1]
        if (($repo -notmatch '^[A-Za-z0-9][A-Za-z0-9._\-]{0,95}/[A-Za-z0-9][A-Za-z0-9._\-]{0,95}$') -or
            ($file -notmatch '^([A-Za-z0-9][A-Za-z0-9._\-]{0,95}/){0,2}[A-Za-z0-9][A-Za-z0-9._\-]{0,150}\.gguf$') -or ($size -le 0)) {
            if ($leaf -match '^[A-Za-z0-9][A-Za-z0-9._\-]{0,150}\.gguf$') { $report += @{ file = $leaf; got = 0; state = 'refused' } }
            continue
        }
        # Kept under another name when Logos gives one ("as", version 8): many projects call their picture part
        # just "mmproj-BF16.gguf". The address is still made from the project's own file name (with its folder).
        $kept = $leaf
        if ($w.as) { $kept = [string]$w.as }
        if ($kept -notmatch '^[A-Za-z0-9][A-Za-z0-9._\-]{0,150}\.gguf$') { $report += @{ file = $file; got = 0; state = 'refused' }; continue }
        $dest = Join-Path $ModelsDir $kept; $part = "$dest.part"; $keep += $part
        if (Test-Path $dest) {
            $have = (Get-Item $dest).Length; $done = 'done'
            if ($have -ne $size) { $done = 'wrong size' }       # not the file Logos asked for: left for a person to look at
            $report += @{ file = $kept; got = $have; state = $done }; continue
        }
        New-Item -ItemType Directory -Path $ModelsDir -Force | Out-Null
        $got = 0
        if (Test-Path $part) { $got = (Get-Item $part).Length }
        $busy = @(Get-CimInstance Win32_Process -OperationTimeoutSec 15 -Filter "Name='curl.exe'" -ErrorAction SilentlyContinue |
                  Where-Object { $_.CommandLine -and $_.CommandLine.Contains($part) }).Count -gt 0
        $state = 'downloading'
        if ($pausedFor) { $state = 'paused' }                    # a curl stopped a moment ago may still be ending
        if (-not $busy) {
            if ($got -eq $size) {
                Move-Item $part $dest -Force
                $script:FilesAt = [datetime]::MinValue           # the files are looked up again at once
                $script:HardwareSent = [datetime]::MinValue      # and the free space is told again
                Say "downloaded $kept"
                $state = 'done'
            } elseif ($got -gt $size) {
                $state = 'wrong size'                            # not the file Logos expected: left for a person to look at
            } elseif ($pausedFor) {
                $state = 'paused'                                # a game runs: started again after it
            } elseif ((Get-Item $Dir).PSDrive.Free -lt ($ahead + $size - $got + 2GB)) {
                $state = 'no room'
            } else {
                Start-Process curl.exe -WindowStyle Hidden -ArgumentList '-L', '--fail', '--silent', '--retry', '5',
                    '-C', '-', '-o', $part, "https://huggingface.co/$repo/resolve/main/$file"
                Say "downloading $file ($([Math]::Round($got / 1GB, 1)) of $([Math]::Round($size / 1GB, 1)) GB here)"
                $ahead += $size - $got
            }
        } elseif ($got -lt $size) {
            $ahead += $size - $got                               # one fetching now takes its room as it goes
        }
        $report += @{ file = $kept; got = $got; state = $state }
    }
    # A download Logos no longer asks for is stopped; what it fetched stays, so asking again goes on from there.
    # (A paused one is still asked for: its .part is in $keep, so it is not counted here; Stop-Downloads stopped it.)
    Get-CimInstance Win32_Process -OperationTimeoutSec 15 -Filter "Name='curl.exe'" -ErrorAction SilentlyContinue | ForEach-Object {
        $line = [string]$_.CommandLine
        if ($line.Contains($ModelsDir) -and -not ($keep | Where-Object { $line.Contains($_) })) {
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
            Say 'a download no longer asked for was stopped'
        }
    }
    $script:Downloads = $report
}

# ── the scheduled task ───────────────────────────────────────────────────────

$Task = 'Logos GPU watch'
$script:TaskNote = ''

# At start the watcher looks at its own task and makes it right when it is not: it must also run every 5 minutes (so
# Windows brings the watcher back when it ended) and have no time limit (the default of schtasks /Create is 72 hours,
# after which Windows ends the task). The task is this user's, at limited run level, so no administrator is needed. Register-ScheduledTask fails
# with an error that does not stop the script unless -ErrorAction Stop says so (a task made as administrator cannot be
# changed from here): without it the log said "task repaired" and nothing had changed.
# The lines between BEGIN and END are the same in logos-pc-setup.ps1 (a unit test holds them equal): change both.
function Repair-Task {
    $script:TaskNote = ''
    $watch = $PSCommandPath
    $t = Get-ScheduledTask -TaskName $Task -ErrorAction Stop
    $every = @($t.Triggers | Where-Object { $_.Repetition -and $_.Repetition.Interval -eq 'PT5M' }).Count -gt 0
    $limit = [string]$t.Settings.ExecutionTimeLimit
    $parallel = ([string]$t.Settings.MultipleInstances -eq 'Parallel')     # else Windows starts no copy while one runs
    if ($every -and $parallel -and ($limit -eq 'PT0S' -or $limit -eq '')) { return }
    # conhost --headless: no window at all (Windows Terminal, the default console on Windows 11, opens one and minimises it
    # even for -WindowStyle Hidden, a flash every 5 minutes).
    # BEGIN task definition
    $act = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$watch`""
    $trg = @((New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"), (New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)))
    $pri = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
    $set = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances Parallel -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable
    Register-ScheduledTask -TaskName $Task -Action $act -Trigger $trg -Principal $pri -Settings $set -Force -ErrorAction Stop | Out-Null
    # END task definition
    Say 'task repaired: runs every 5 minutes, no time limit, copies may run side by side'
}

# Anything that ends the script (a terminating error outside the loop's own try) is logged first.
trap { try { Say "watcher stopping: $($_.Exception.Message) (line $($_.InvocationInfo.ScriptLineNumber))" } catch { }; break }

# ── keeping this file current ───────────────────────────────────────────────

$Self        = $PSCommandPath
$OnlyOne     = 'Global\LogosGpuWatch'               # a mutex held for as long as a watcher runs: never a second one
$UpdateFile  = Join-Path $Dir 'logos-update.json'   # the last try: {"at": <seconds>, "sha256": "...", "ok": true, "error": ""}
$RestartFile = Join-Path $Dir 'logos-gpu-restart.ps1'
$script:Served = $null; $script:LogosUrl = ''; $script:UpdateError = ''; $script:UpdateTried = [datetime]::MinValue

# The restart, as its own small script: a watcher cannot start its own task again (schtasks /End would stop the one
# asking, and schtasks /Run, with the task set to run copies side by side since version 11, would start a copy
# that waits for the mutex while this one still runs). It is started outside the task, waits for this watcher to
# stop, and then starts the task. Whatever the task does, one watcher results: a copy only runs on once it holds
# the mutex, and this script only ever starts one when nobody holds it.
$RestartScript = @'
# logos-gpu-restart.ps1: written and started by logos-gpu-watch.ps1 after it replaced itself with a newer
# version. Waits for that watcher to stop, then starts the scheduled task again. Not run by hand.
param([int]$WatcherPid = 0)
$Task  = 'Logos GPU watch'
$Watch = Join-Path $PSScriptRoot 'logos-gpu-watch.ps1'
$Log   = Join-Path $PSScriptRoot 'gpu-watch.log'
function Say($text) { Add-Content $Log ("{0:yyyy-MM-dd HH:mm:ss}  restart: {1}" -f (Get-Date), $text) }
function Test-Watcher($seconds) {                   # does a watcher hold the mutex within $seconds
    for ($i = 0; $i -lt $seconds; $i++) {
        $m = $null
        try {
            if ([Threading.Mutex]::TryOpenExisting('Global\LogosGpuWatch', [ref]$m)) { $m.Dispose(); return $true }
        } catch { return $true }                    # there, but not this account's to open: one is running
        Start-Sleep -Seconds 1
    }
    return $false
}
$gone = $false
for ($i = 0; $i -lt 60; $i++) {
    if ($WatcherPid -le 0 -or -not (Get-Process -Id $WatcherPid -ErrorAction SilentlyContinue)) { $gone = $true; break }
    Start-Sleep -Seconds 1
}
if (-not $gone) { Say 'the old watcher did not stop by itself: ending the task'; & schtasks /End /TN $Task 2>$null | Out-Null }
Start-Sleep -Seconds 3                              # Task Scheduler notices that the task ended (with Parallel it would not matter)
& schtasks /Run /TN $Task 2>$null | Out-Null
if (Test-Watcher 30) { Say 'the new watcher is running'; exit }
& schtasks /End /TN $Task 2>$null | Out-Null        # Task Scheduler still thought it was running (ends every copy of the task)
Start-Sleep -Seconds 3
& schtasks /Run /TN $Task 2>$null | Out-Null
if (Test-Watcher 30) { Say 'the new watcher is running (the task was ended first)'; exit }
# Last resort, so the PC is never left without a watcher: outside the task, and only when none is to be found
# by its command line either. The setup line stops this one too.
$there = @(Get-CimInstance Win32_Process -OperationTimeoutSec 15 -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
           Where-Object { $_.CommandLine -and $_.CommandLine.Contains('logos-gpu-watch.ps1') }).Count -gt 0
if ($there) { Say 'a watcher is running'; exit }
Start-Process (Join-Path $PSHOME 'powershell.exe') -WindowStyle Hidden -WorkingDirectory $PSScriptRoot `
    -ArgumentList '-NoProfile', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass', '-File', $Watch
Say 'the task did not start, so the watcher was started without it (it is back in the task at the next sign-in)'
'@

function Get-Seconds { return [int64](([datetime]::UtcNow - (New-Object datetime 1970, 1, 1)).TotalSeconds) }

function Write-Update($sha, $ok, $why) {
    $note = @{ at = (Get-Seconds); sha256 = [string]$sha; ok = [bool]$ok; error = [string]$why } | ConvertTo-Json -Compress
    [IO.File]::WriteAllText($UpdateFile, $note, (New-Object Text.UTF8Encoding($false)))
}

function Start-Restart {                            # the restart script, started outside the task (throws if it cannot be)
    [IO.File]::WriteAllText($RestartFile, $RestartScript, (New-Object Text.ASCIIEncoding))
    $exe = Join-Path $PSHOME 'powershell.exe'
    try {
        # Through WMI the new process is not a child of this one, nor in the task's job: ending the task leaves it.
        $line = "`"$exe`" -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$RestartFile`" -WatcherPid $PID"
        $hidden = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow = [uint16]0 } -ErrorAction Stop
        $made = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -OperationTimeoutSec 15 -ErrorAction Stop `
            -Arguments @{ CommandLine = $line; CurrentDirectory = $Dir; ProcessStartupInformation = [CimInstance]$hidden }
        if ($made.ReturnValue -eq 0) { return }
        Say "the restart could not be started through WMI (answer $($made.ReturnValue)): started from here instead"
    } catch { Say "the restart could not be started through WMI ($($_.Exception.Message)): started from here instead" }
    Start-Process $exe -WindowStyle Hidden -WorkingDirectory $Dir -ErrorAction Stop `
        -ArgumentList '-NoProfile', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass', '-File', $RestartFile, '-WatcherPid', "$PID"
}

# When Logos serves another version of this file than the one running: fetch it, check it, put it in place and
# restart as it (this process then ends here). Otherwise, or when anything is not as it should be, nothing changes.
function Update-Watcher {
    $served = $script:Served
    if (-not $served -or -not $Self -or -not $script:LogosUrl) { return }
    $v = [string]$served.version; $sha = ([string]$served.sha256).ToLower()
    if (($v -notmatch '^[0-9A-Za-z.]{1,20}$') -or ($sha -notmatch '^[0-9a-f]{64}$')) { return }
    if ($v -eq $Version) { $script:UpdateError = ''; return }
    # Never a loop: at most one try an hour for the same file or after a failed try, also across restarts.
    if (((Get-Date) - $script:UpdateTried).TotalSeconds -lt 3600) { return }
    $last = Read-Json $UpdateFile
    if ($last) {
        $at = 0; try { $at = [int64]$last.at } catch { }
        $age = (Get-Seconds) - $at
        if ($age -ge 0 -and $age -lt 3600 -and (-not $last.ok -or [string]$last.sha256 -eq $sha)) {
            if (-not $last.ok) { $script:UpdateError = [string]$last.error }
            return
        }
    }
    $script:UpdateTried = Get-Date
    $new = "$Self.new"; $previous = "$Self.previous"
    try { Write-Update $sha $false "the update to version $v was started and did not finish" }
    catch {                                         # no note of the try, no try: the note is what stops a loop
        $script:UpdateError = "the watcher did not update itself: $UpdateFile cannot be written"
        Say $script:UpdateError
        return
    }
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        $ProgressPreference = 'SilentlyContinue'
        if ((Get-FileHash -LiteralPath $Self -Algorithm SHA256 -ErrorAction Stop).Hash.ToLower() -eq $sha) {
            # The file here is the one Logos serves already (a restart that did not happen): only the restart is
            # left, and the .previous file stays the version before.
            Write-Update $sha $true ''
            Start-Restart
            Say "the watcher file is version $v already: restarting as it"
            exit
        }
        # The file is served without sign-in, so the token is not sent. What makes it trusted is the hash below.
        Invoke-WebRequest -Uri ($script:LogosUrl + '/api/v2/model-pc/watch.ps1') -OutFile $new -UseBasicParsing -TimeoutSec 60 -ErrorAction Stop
        if ((Get-Item -LiteralPath $new -ErrorAction Stop).Length -gt 1MB) { throw 'the file fetched is too large to be the watcher' }
        $got = (Get-FileHash -LiteralPath $new -Algorithm SHA256 -ErrorAction Stop).Hash.ToLower()
        if ($got -ne $sha) { throw 'the file fetched does not have the sha256 Logos named' }
        if ([string](Get-Content -LiteralPath $new -TotalCount 1 -ErrorAction Stop) -notmatch '^# logos-gpu-watch\.ps1:') { throw 'the file fetched is not the watcher' }
        $says = ''
        if ([IO.File]::ReadAllText($new) -match '(?m)^\$Version\s*=\s*''([0-9A-Za-z.]{1,20})''') { $says = $Matches[1] }
        if ($says -eq $Version) { throw "the file fetched is version $says, the one already running" }
        if ($says -ne $v) { throw "the file fetched says version '$says', not $v" }
        $tokens = $null; $problems = $null
        [void][System.Management.Automation.Language.Parser]::ParseFile($new, [ref]$tokens, [ref]$problems)
        if ($problems -and $problems.Count -gt 0) { throw "the file fetched does not read as PowerShell: $($problems[0].Message)" }
        Copy-Item -LiteralPath $Self -Destination $previous -Force -ErrorAction Stop      # the way back
        Move-Item -LiteralPath $new -Destination $Self -Force -ErrorAction Stop
        try {
            Write-Update $sha $true ''
            Start-Restart
        } catch {
            Copy-Item -LiteralPath $previous -Destination $Self -Force -ErrorAction Stop
            throw "the new watcher could not be started, so the one before was put back: $($_.Exception.Message)"
        }
        Say "watcher updated from version $Version to $v (the one before is kept as $previous): restarting as it"
        exit                                        # llama-swap is left as it is; the new watcher starts it if it stopped
    } catch {
        Remove-Item -LiteralPath $new -Force -ErrorAction SilentlyContinue
        $script:UpdateError = "the watcher could not update itself to version ${v}: $($_.Exception.Message)"
        Say ($script:UpdateError + ' (tried again in an hour)')
        try { Write-Update $sha $false $script:UpdateError } catch { }
    }
}

function Sync-Logos($gameName) {
    $script:Served = $null                          # only an answer from Logos, this round, can ask for an update
    $link = Read-Json $LinkFile
    if (-not $link -or -not $link.url -or -not $link.token) { return $false }
    $state = Read-Json $StateFile
    $applied = ''; $restart = -1
    if ($state) { $applied = [string]$state.revision; $restart = [int]$state.restart }
    $fields = @{ watcher = $Version; applied = $applied; restart = [Math]::Max($restart, 0); game = [string]$gameName
               running = [bool](Get-Process llama-swap -ErrorAction SilentlyContinue)
               files = @(Find-Files); downloads = @($script:Downloads); error = [string]$script:SyncError
               update_error = [string]$script:UpdateError; paused_for = [string]$script:PausedFor
               notice_error = [string]$script:NoticeError; task_error = [string]$script:TaskNote }
    # What runs now (names only), every 5 minutes or on the call after Logos asked (Look now).
    if ($script:LookNext -or ((Get-Date) - $script:LookedAt).TotalSeconds -ge 300) {
        $fields.running_now = @(Get-RunningNow); $fields.running_games = @(Get-RunningGames)
        $script:LookedAt = Get-Date; $script:LookNext = $false
    }
    # What this PC has: at start, hourly, and when Logos says it does not know (below).
    $tellHardware = ((Get-Date) - $script:HardwareSent).TotalSeconds -ge 3600
    if ($tellHardware) {
        try { $fields.hardware = Get-Hardware } catch { Say "hardware: $($_.Exception.Message)"; $tellHardware = $false }   # never in the model's way
    }
    $body = $fields | ConvertTo-Json -Depth 5 -Compress
    try {
        $want = Invoke-RestMethod -Method Post -Uri ($link.url.TrimEnd('/') + '/api/v2/model-pc/sync') -TimeoutSec 5 `
            -Headers @{ Authorization = "Bearer $($link.token)" } -ContentType 'application/json' `
            -Body ([Text.Encoding]::UTF8.GetBytes($body))
    } catch {
        if (-not $script:Unreached) { Say "Logos not reached: $($_.Exception.Message)"; $script:Unreached = $true }
        return $false
    }
    if ($script:Unreached) { Say 'Logos reached again'; $script:Unreached = $false }
    $script:Notify = ($want.notify -ne $false)                             # a missing field means on; kept while Logos cannot be reached
    $script:Served = $want.watcher; $script:LogosUrl = $link.url.TrimEnd('/')
    if ($tellHardware) { $script:HardwareSent = Get-Date }                 # Logos took it: not again for an hour...
    elseif ($want.need_hardware -eq $true) { $script:HardwareSent = [datetime]::MinValue }   # ...unless it does not know
    # Games by name from Logos (an answer without them, from an older Logos, leaves the lists empty).
    $script:Games = Get-Names $want.games; $script:NeverGames = Get-Names $want.not_games
    $look = 0; try { $look = [int]$want.look } catch { }
    if ($script:Looked -ge 0 -and $look -gt $script:Looked) { $script:LookNext = $true }    # first contact: not replayed
    $script:Looked = $look
    try { Sync-Downloads $want.downloads $script:PausedFor } catch { Say "downloads: $($_.Exception.Message)" }   # never in the model's way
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

# ── a stuck watcher (version 11) ─────────────────────────────────────────────────────────────
# Every pass writes the time to this file. A watcher that froze (it holds the mutex but does nothing) is told by
# a copy the task starts: the file is older than $StuckAfter seconds. A missing or unreadable file proves nothing
# (the first start after version 10, which wrote none), so then the holder is left alone.
$AliveFile  = Join-Path $Dir 'watch-alive.txt'
$StuckAfter = 180
$script:Step = ''; $script:StepAt = Get-Date; $script:LongStep = ''; $script:LongTook = 0.0; $script:SlowAt = [datetime]::MinValue

function Write-Alive {                              # cheap, and never in the way
    try { [IO.File]::WriteAllText($AliveFile, [string][DateTime]::UtcNow.Ticks) } catch { }
}

function Get-LastPass {                             # UTC time of the last pass written, or $null when not known
    try {
        if (-not (Test-Path -LiteralPath $AliveFile)) { return $null }
        $ticks = [int64]0
        if (-not [int64]::TryParse(([IO.File]::ReadAllText($AliveFile)).Trim(), [ref]$ticks)) { return $null }
        if ($ticks -le 0 -or $ticks -gt [DateTime]::MaxValue.Ticks) { return $null }
        return (New-Object DateTime $ticks, ([DateTimeKind]::Utc))
    } catch { return $null }
}

# True when it ended another watcher because its last pass is older than $StuckAfter seconds.
function Stop-StuckWatcher {
    $last = Get-LastPass
    if (-not $last) { return $false }
    if (([DateTime]::UtcNow - $last).TotalSeconds -lt $StuckAfter) { return $false }
    $others = @(Get-CimInstance Win32_Process -OperationTimeoutSec 15 -Filter "Name='powershell.exe'" -ErrorAction Stop |
                Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -and $_.CommandLine.Contains('logos-gpu-watch.ps1') })
    if ($others.Count -eq 0) { return $false }
    foreach ($o in $others) { Stop-Process -Id $o.ProcessId -Force -ErrorAction SilentlyContinue }
    Say ("replaced a stuck watcher (last pass at {0:HH:mm:ss})" -f $last.ToLocalTime())
    return $true
}

function Set-Step($name) {                          # names the step now running; keeps the longest one of this pass
    $now = Get-Date
    if ($script:Step) {
        $took = ($now - $script:StepAt).TotalSeconds
        if ($took -gt $script:LongTook) { $script:LongTook = $took; $script:LongStep = $script:Step }
    }
    $script:Step = $name; $script:StepAt = $now
}

$lastGame = [datetime]::MinValue
$lastGameName = ''
$off = $false
$script:SyncError = ''; $script:Unreached = $false
$script:Looked = -1; $script:LookNext = $false; $script:LookedAt = [datetime]::MinValue
# One watcher at a time: a second one (the task started twice, or by hand beside it) waits a moment for the
# first to go, and stops if it does not. The mutex is let go by Windows when this process ends, however it ends.
$script:Only = $null
try {
    $script:Only = New-Object Threading.Mutex($false, $OnlyOne)
    $mine = $false
    try { $mine = $script:Only.WaitOne(15000) }
    catch { if ($_.Exception.GetBaseException() -is [Threading.AbandonedMutexException]) { $mine = $true } else { throw } }
    if (-not $mine) {
        # The holder did not let go in 15 seconds. Alive, it wrote its last pass within 3 minutes: leave it.
        # Stuck, it is ended, and its mutex (abandoned, so ours at once) is waited for once more.
        $ended = $false
        try { $ended = Stop-StuckWatcher } catch { Say "stuck watcher check: $($_.Exception.Message)" }
        if ($ended) {
            try { $mine = $script:Only.WaitOne(15000) }
            catch { if ($_.Exception.GetBaseException() -is [Threading.AbandonedMutexException]) { $mine = $true } else { throw } }
        }
    }
    if (-not $mine) { exit }                  # quiet: the task starts a copy every 5 minutes, and a line each time would fill the log
} catch {
    # Held by another account on this PC: its watcher is the one running.
    if ($_.Exception.GetBaseException() -is [UnauthorizedAccessException]) { exit }      # held by another account's watcher: quiet too
    Say "could not check for another watcher: $($_.Exception.Message)"
}
Write-Alive                                  # at once: a copy that waits for the mutex must not read the time of an earlier run
Say "watch started (version $Version)"
try { Repair-Task } catch {                                                             # never in the watcher's way
    $why = ([string]$_.Exception.Message) -replace '\s+', ' '
    Say "task not repaired: $why"
    $note = "the task cannot be changed by the watcher (made as administrator?): $why"
    $script:TaskNote = $note.Substring(0, [Math]::Min(300, $note.Length))
}
# A normal PowerShell exit is logged. A kill from outside (Stop-Process, End task, power cut) cannot be.
try { [void](Register-EngineEvent -SourceIdentifier PowerShell.Exiting -MessageData $Log -Action { Add-Content $Event.MessageData ("{0:yyyy-MM-dd HH:mm:ss}  watcher stopping: PowerShell exited" -f (Get-Date)) }) } catch { }
$script:FailMsg = ''; $script:FailAt = [datetime]::MinValue
while ($true) {
  try {
      $passAt = Get-Date; $script:Step = ''; $script:StepAt = $passAt; $script:LongStep = ''; $script:LongTook = 0.0
      Write-Alive
      Set-Step 'find-game'
      $game = Find-Game
      if ($game) { $lastGame = Get-Date; $lastGameName = [string]$game.Name }
      # Downloads wait for the game, and for the same quiet time as the model after it; stopped before Logos is asked,
      # so they stay stopped when Logos cannot be reached too.
      Set-Step 'downloads'
      if (((Get-Date) - $lastGame).TotalSeconds -lt $QuietFor) {
          if (-not $script:PausedFor) { Say "downloads wait while $lastGameName runs" }
          $script:PausedFor = $lastGameName
          try { Stop-Downloads "$lastGameName is running" } catch { Say "downloads: $($_.Exception.Message)" }
      } elseif ($script:PausedFor) {
          Say 'downloads go on (no game for a while)'
          $script:PausedFor = ''
      }
      $restart = $false
      Set-Step 'sync'
      try { $restart = Sync-Logos $(if ($game) { $game.Name } else { '' }) } catch { Say "sync failed: $($_.Exception.Message)" }
      Set-Step 'model'
      if ($game) {
          if (-not $off) {
              $was = [bool](Get-Process llama-swap -ErrorAction SilentlyContinue)
              Stop-Model "$($game.Name) is running"; $off = $true
              if ($was) {
                  try { Show-Notice 'The model is paused' "$($game.Name) is running, so the model stopped to free the graphics card. It comes back $([int]($QuietFor / 60)) minutes after it closes." } catch { }
                  $script:Told = $true
              }
          }
      } elseif (((Get-Date) - $lastGame).TotalSeconds -ge $QuietFor) {
          if ($restart) { Stop-Model 'restarting with the settings from Logos'; Start-Sleep -Seconds 1 }
          $started = Start-Model                    # after a game, at logon, after a restart, or if it was closed
          if ($off -and $script:Told -and $started) {
              try { Show-Notice 'The model is back' "Nothing has needed the graphics card for $([int]($QuietFor / 60)) minutes." } catch { }
          }
          if ($off) { $script:Told = $false }
          $off = $false
      }
      if ($script:Balloon -and ((Get-Date) - $script:BalloonAt).TotalSeconds -ge 30) { try { $script:Balloon.Dispose() } catch { }; $script:Balloon = $null }
      Set-Step 'update'
      try { Update-Watcher } catch { Say "update: $($_.Exception.Message)" }     # ends this process when it updated
      Set-Step 'end'
      $took = ((Get-Date) - $passAt).TotalSeconds
      if ($took -gt 30 -and ((Get-Date) - $script:SlowAt).TotalSeconds -ge 60) {   # at most one line a minute
          try { Say ("slow pass: {0:N0} s, longest in {1}" -f $took, $script:LongStep) } catch { }
          $script:SlowAt = Get-Date
      }
  } catch {
    $msg = "$($_.Exception.Message) (line $($_.InvocationInfo.ScriptLineNumber))"
    if ($msg -ne $script:FailMsg -or ((Get-Date) - $script:FailAt).TotalSeconds -ge 60) {   # one fault, one line a minute
      try { Say "pass failed: $msg" } catch { }
      $script:FailMsg = $msg; $script:FailAt = Get-Date
    }
  }
    Start-Sleep -Seconds 10
}
