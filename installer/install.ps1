# Installs the Zero Dollar XP guides into the RXPGuides addon of WoW Forever (Alliance).
# Started by "Install.bat" (and by "Uninstall.bat" with -Uninstall). Safe to run again: it only adds what is missing.
#   -WhatIf          show what would change, change nothing
#   -Target <folder> the RXPGuides folder to use (otherwise it is found by itself)
#   -NoPause         do not wait for Enter before closing (for scripted runs)
param([switch]$Uninstall, [string]$Target = "", [switch]$WhatIf, [switch]$NoPause)

$ErrorActionPreference = "Stop"
$Here  = $PSScriptRoot
$Files = @("CustomZoneGuides.lua", "CustomDungeonGuides.lua", "AdaptiveQuests.lua")
$Tocs  = @("RXPGuides.toc", "RXPGuides_Vanilla.toc", "RXPGuides_TBC.toc", "RXPGuides_Mists.toc")
$Made  = "v4.11.40"                                     # the RXPGuides version these files are made for
$Utf8  = New-Object System.Text.UTF8Encoding($false)   # UTF-8 without BOM, as the addon's own files
$LineAdaptive = "AdaptiveQuests.lua"
$LineZone     = "CustomZoneGuides.lua [AllowLoadGameType camelot]"
$LineDungeon  = "CustomDungeonGuides.lua [AllowLoadGameType camelot]"

function Say($t, $c = "Gray") { Write-Host $t -ForegroundColor $c }
function Wait-Close { if (-not $NoPause) { Read-Host "Press Enter to close" | Out-Null } }
function Stop-With($t) { Say ""; Say $t "Red"; Say ""; Wait-Close; exit 1 }
trap { Stop-With ("Something went wrong: " + $_.Exception.Message + "`nRun Install.bat again, or install by hand as README.txt describes.") }

Say ""
Say "Zero Dollar XP: free leveling and dungeon guides for WoW Forever (Alliance)" "Cyan"
Say "===========================================================================" "Cyan"
if ($WhatIf) { Say "Trial run (-WhatIf): nothing is changed." "Yellow" }

# 1. The game must be closed
if (-not $WhatIf -and (Get-Process -Name "Wow*" -ErrorAction SilentlyContinue)) {
    Say "World of Warcraft is running. Close the game first, then press Enter." "Yellow"
    Read-Host | Out-Null
    if (Get-Process -Name "Wow*" -ErrorAction SilentlyContinue) { Stop-With "The game is still running. Close it and start Install.bat again." }
}

# 2. Find the RXPGuides folder of WoW Forever
function Test-Rxp($p) { $p -and (Test-Path -LiteralPath (Join-Path $p "RXPGuides.toc")) -and (Test-Path -LiteralPath (Join-Path $p "functions.lua")) }
function From-Root($root) { if ($root) { Join-Path $root "_forever_\Interface\AddOns\RXPGuides" } }

$rxp = $null
if ($Target) {
    $t = $Target.TrimEnd('\')
    foreach ($c in @($t, (From-Root $t))) { if (Test-Rxp $c) { $rxp = $c; break } }
    if (-not $rxp) { Stop-With "No RXPGuides folder at $Target." }
}
if (-not $rxp) {
    $roots = New-Object System.Collections.Generic.List[string]
    foreach ($key in @("HKLM:\SOFTWARE\WOW6432Node\Blizzard Entertainment\World of Warcraft",
                       "HKLM:\SOFTWARE\Blizzard Entertainment\World of Warcraft")) {
        try { $ip = (Get-ItemProperty -LiteralPath $key -ErrorAction Stop).InstallPath } catch { $ip = $null }
        if ($ip) { $roots.Add((Split-Path -Parent $ip.TrimEnd('\'))); $roots.Add($ip.TrimEnd('\')) }
    }
    # The Battle.net app keeps the install folder of every game it manages in product.db (as C:/... text)
    $bn = Join-Path $env:ProgramData "Battle.net"
    $db = if (Test-Path -LiteralPath $bn) { Get-ChildItem -LiteralPath $bn -Directory -ErrorAction SilentlyContinue | ForEach-Object { Join-Path $_.FullName "product.db" } |
                                            Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1 }
    if ($db) {
        try {
            $txt = [Text.Encoding]::UTF8.GetString([IO.File]::ReadAllBytes($db))
            foreach ($m in [regex]::Matches($txt, '[A-Za-z]:/[\x20-\x7e]{1,200}')) {
                $v = $m.Value.Replace('/', '\')
                for ($cut = 0; $cut -le 2 -and $cut -lt $v.Length; $cut++) { $roots.Add($v.Substring(0, $v.Length - $cut)) }
            }
        } catch { }
    }
    foreach ($d in (Get-PSDrive -PSProvider FileSystem | ForEach-Object { $_.Root })) {
        foreach ($sub in @("Program Files (x86)\World of Warcraft", "Program Files\World of Warcraft", "World of Warcraft",
                           "Games\World of Warcraft", "Blizzard\World of Warcraft")) { $roots.Add((Join-Path $d $sub)) }
    }
    foreach ($r in $roots) { $c = From-Root $r; if (Test-Rxp $c) { $rxp = $c; break } }
}
if (-not $rxp) {
    Say "Could not find WoW Forever's RXPGuides folder by itself." "Yellow"
    Say "A window opens: pick your 'World of Warcraft' folder (or the RXPGuides folder itself)."
    Add-Type -AssemblyName System.Windows.Forms
    $owner = New-Object System.Windows.Forms.Form -Property @{ TopMost = $true; ShowInTaskbar = $false }
    $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
    $dlg.Description = "Pick your World of Warcraft folder (the one that contains _forever_)"
    $dlg.ShowNewFolderButton = $false
    if ($dlg.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) {
        $p = $dlg.SelectedPath
        foreach ($c in @($p, (From-Root $p), (Join-Path $p "Interface\AddOns\RXPGuides"), (Join-Path $p "RXPGuides"))) { if (Test-Rxp $c) { $rxp = $c; break } }
    }
    $owner.Dispose()
}
if (-not $rxp) { Stop-With "RXPGuides was not found. Install RestedXP Guides (RXPGuides) for WoW Forever first, then run this again." }
Say "Found: $rxp" "Green"

$ver = $null
$vl = Select-String -LiteralPath (Join-Path $rxp "RXPGuides.toc") -Pattern '^##\s*Version:\s*(\S+)' | Select-Object -First 1
if ($vl) { $ver = $vl.Matches[0].Groups[1].Value }
if ($ver -and $ver -ne $Made) { Say "RXPGuides $ver is installed; these guides are made for $Made. They should still work: please report anything that looks wrong." "Yellow" }

# The release zip has the three files in "files" next to this script; in the source repository they are in ..\addon
$FilesDir = Join-Path $Here "files"
if (-not (Test-Path -LiteralPath $FilesDir)) { $FilesDir = Join-Path (Split-Path -Parent $Here) "addon" }
if (-not $Uninstall) {
    foreach ($f in $Files) {
        if (-not (Test-Path -LiteralPath (Join-Path $FilesDir $f))) { Stop-With "Missing $f next to Install.bat. Extract the whole zip first, then run Install.bat from the extracted folder." }
    }
}

# 3. Writing into Program Files may need administrator rights: ask once if needed
if (-not $WhatIf) {
    $probe = Join-Path $rxp ".zdx_write_test"
    try { [IO.File]::WriteAllText($probe, "x"); Remove-Item -LiteralPath $probe -Force }
    catch {
        Say "Windows needs administrator rights to write there. Asking now..." "Yellow"
        $args2 = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-Target", "`"$rxp`"")
        if ($Uninstall) { $args2 += "-Uninstall" }
        if ($NoPause) { $args2 += "-NoPause" }
        try { Start-Process powershell -Verb RunAs -ArgumentList $args2 | Out-Null } catch { Stop-With "Administrator rights were refused. Right-click Install.bat and pick 'Run as administrator'." }
        exit 0
    }
}

# .toc editing. A line is ours when its first word is one of our file names (any case).
function Split-Toc($text) {
    $lines = New-Object System.Collections.Generic.List[string]
    $lines.AddRange([string[]]($text -split "\r?\n"))
    ,$lines
}
function Did($past, $future) { if ($WhatIf) { "would $future" } else { $past } }
function First-Word($line) { (($line.Trim()) -split '\s+')[0] }
function Has-Line($lines, $name) { foreach ($l in $lines) { if ((First-Word $l) -ieq $name) { return $true } }; $false }
function Add-Lines($text) {
    # -> new text, or $null when nothing is missing (the file is then left exactly as it is)
    $nl = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
    $lines = Split-Toc $text
    $needA = -not (Has-Line $lines "AdaptiveQuests.lua")
    $needZ = -not (Has-Line $lines "CustomZoneGuides.lua")
    $needD = -not (Has-Line $lines "CustomDungeonGuides.lua")
    if (-not ($needA -or $needZ -or $needD)) { return $null }
    if ($needA) {
        $i = -1
        for ($k = 0; $k -lt $lines.Count; $k++) { if ($lines[$k].Trim() -ieq "functions.lua") { $i = $k; break } }
        if ($i -ge 0) { $lines.Insert($i + 1, $LineAdaptive) } else { $script:noFunctions = $true }
    }
    while ($lines.Count -gt 0 -and $lines[$lines.Count - 1].Trim() -eq "") { $lines.RemoveAt($lines.Count - 1) }
    if ($needZ) { $lines.Add($LineZone) }
    if ($needD) { $lines.Add($LineDungeon) }
    ($lines -join $nl) + $nl
}
function Remove-Lines($text) {
    $nl = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
    $lines = Split-Toc $text
    $keep = @($lines | Where-Object { $Files -notcontains (First-Word $_) })
    $keep -join $nl
}
function Is-Clean($text) { $lines = Split-Toc $text; -not ($lines | Where-Object { $Files -contains (First-Word $_) }) }
function Read-Text($p) { [IO.File]::ReadAllText($p, $Utf8) }
function Write-Text($p, $t) { if (-not $WhatIf) { [IO.File]::WriteAllText($p, $t, $Utf8) } }
function Same-Bytes($a, $b) {
    if (-not ((Test-Path -LiteralPath $a) -and (Test-Path -LiteralPath $b))) { return $false }
    $x = [IO.File]::ReadAllBytes($a); $y = [IO.File]::ReadAllBytes($b)
    if ($x.Length -ne $y.Length) { return $false }
    for ($i = 0; $i -lt $x.Length; $i++) { if ($x[$i] -ne $y[$i]) { return $false } }
    $true
}
$backup = Join-Path $rxp "backup-custom-guides"

# 4a. Uninstall: take our lines out of each .toc and delete the three files
if ($Uninstall) {
    $n = 0
    foreach ($t in $Tocs) {
        $path = Join-Path $rxp $t
        if (-not (Test-Path -LiteralPath $path)) { continue }
        $text = Read-Text $path
        $b = Join-Path $backup $t
        if (Test-Path -LiteralPath $b) {
            $orig = Read-Text $b
            $redo = Add-Lines $orig
            # nothing else changed since the install (no RXPGuides update in between): put the original back byte for byte
            if ($null -ne $redo -and $redo -ceq $text) {
                if (-not $WhatIf) { Copy-Item -LiteralPath $b -Destination $path -Force }
                Say "  ${t}: $(Did 'restored from the backup' 'restore from the backup')"; $n++; continue
            }
        }
        $new = Remove-Lines $text
        if ($new -ceq $text) { Say "  ${t}: none of our lines" } else { Write-Text $path $new; Say "  ${t}: $(Did 'removed our lines' 'remove our lines')"; $n++ }
    }
    foreach ($f in $Files) {
        $dst = Join-Path $rxp $f
        if (Test-Path -LiteralPath $dst) { if (-not $WhatIf) { Remove-Item -LiteralPath $dst -Force }; Say "  ${f}: $(Did 'deleted' 'delete')" }
    }
    Say ""; Say ($(if ($WhatIf) { "Trial run done: nothing was changed." } else { "Removed. RXPGuides is as it was without these guides (a copy of your old files stays in $backup)." })) "Green"
    Wait-Close; exit 0
}

# 4b. Install. Keep a copy of each .toc as the addon shipped it (refreshed after an RXPGuides update)
$first = -not (Test-Path -LiteralPath $backup)          # the copies of the three .lua files are taken this first time only
if (-not $WhatIf -and $first) { New-Item -ItemType Directory -Path $backup | Out-Null }
foreach ($n in ($Tocs + $Files)) {
    $s = Join-Path $rxp $n; $b = Join-Path $backup $n
    if (-not (Test-Path -LiteralPath $s)) { continue }
    $clean = ($Tocs -contains $n) -and (Is-Clean (Read-Text $s))          # a .toc as the addon shipped it
    if (($first -or ($Tocs -contains $n -and -not (Test-Path -LiteralPath $b))) -or ($clean -and -not (Same-Bytes $s $b))) {
        if (-not $WhatIf) { Copy-Item -LiteralPath $s -Destination $b -Force }
        Say "  ${n}: $(Did 'backed up' 'back up') to $backup"
    }
}

foreach ($f in $Files) {
    $src = Join-Path $FilesDir $f; $dst = Join-Path $rxp $f
    if (Same-Bytes $src $dst) { Say "  ${f}: up to date" }
    else { if (-not $WhatIf) { Copy-Item -LiteralPath $src -Destination $dst -Force }; Say "  ${f}: $(Did 'copied' 'copy')" }
}

# 5. Tell the addon to load the files: add only what is missing to each .toc
$done = 0; $found = 0; $script:noFunctions = $false
foreach ($t in $Tocs) {
    $path = Join-Path $rxp $t
    if (-not (Test-Path -LiteralPath $path)) { continue }
    $found++
    $script:noFunctions = $false
    $new = Add-Lines (Read-Text $path)
    if ($null -eq $new) { Say "  ${t}: already set up"; continue }
    Write-Text $path $new; $done++
    Say "  ${t}: $(Did 'added the guide lines' 'add the guide lines')"
    if ($script:noFunctions) { Say "  $t has no functions.lua line; AdaptiveQuests.lua was not added there." "Yellow" }
}
if ($found -eq 0) { Stop-With "No RXPGuides .toc file found in $rxp." }

Say ""
if ($WhatIf) { Say "Trial run done: nothing was changed." "Green" }
else {
    Say "Done. Start the game (a /reload is not enough the first time)." "Green"
    Say "The guides are under 'Zero Dollar XP Zone Guides (A)' and 'Zero Dollar XP Dungeon Quests (A)' in the guide list."
    Say "After an RXPGuides update, just run Install.bat again."
}
Say ""
Wait-Close
