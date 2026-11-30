# Installs the custom RXPGuides guides for WoW Forever (Alliance).
# Started by "Install.bat". Safe to run again: it only adds what is missing.
param([switch]$Uninstall, [string]$Target = "")

$ErrorActionPreference = "Stop"
$Here  = Split-Path -Parent $MyInvocation.MyCommand.Path
$Files = @("CustomZoneGuides.lua", "CustomDungeonGuides.lua", "AdaptiveQuests.lua")
$Tocs  = @("RXPGuides.toc", "RXPGuides_Vanilla.toc", "RXPGuides_TBC.toc", "RXPGuides_Mists.toc")
$Utf8  = New-Object System.Text.UTF8Encoding($false)   # UTF-8 without BOM, as the add-on's own files

function Say($t, $c = "Gray") { Write-Host $t -ForegroundColor $c }
function Stop-With($t) { Say ""; Say $t "Red"; Say ""; Read-Host "Press Enter to close"; exit 1 }

Say ""
Say "Zero Dollar XP: free leveling and dungeon guides for WoW Forever (Alliance)" "Cyan"
Say "==================================================" "Cyan"

# 1. The game must be closed
if (Get-Process -Name "Wow*", "WowClassic*" -ErrorAction SilentlyContinue) {
    Say "World of Warcraft is running. Close the game first, then press Enter." "Yellow"
    Read-Host | Out-Null
    if (Get-Process -Name "Wow*", "WowClassic*" -ErrorAction SilentlyContinue) { Stop-With "The game is still running. Close it and start Install.bat again." }
}

# 2. Find the RXPGuides folder of WoW Forever
function Test-Rxp($p) { $p -and (Test-Path (Join-Path $p "RXPGuides.toc")) -and (Test-Path (Join-Path $p "functions.lua")) }
function From-Root($root) { if ($root) { Join-Path $root "_forever_\Interface\AddOns\RXPGuides" } }

$rxp = $null
if ($Target -and (Test-Rxp $Target)) { $rxp = $Target }
if (-not $rxp) {
    $roots = New-Object System.Collections.Generic.List[string]
    foreach ($key in @("HKLM:\SOFTWARE\WOW6432Node\Blizzard Entertainment\World of Warcraft",
                       "HKLM:\SOFTWARE\Blizzard Entertainment\World of Warcraft")) {
        try { $ip = (Get-ItemProperty $key -ErrorAction Stop).InstallPath } catch { $ip = $null }
        if ($ip) { $roots.Add((Split-Path -Parent $ip.TrimEnd('\'))); $roots.Add($ip.TrimEnd('\')) }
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
    $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
    $dlg.Description = "Pick your World of Warcraft folder (the one that contains _forever_)"
    if ($dlg.ShowDialog() -eq "OK") {
        $p = $dlg.SelectedPath
        foreach ($c in @($p, (From-Root $p), (Join-Path $p "Interface\AddOns\RXPGuides"), (Join-Path $p "RXPGuides"))) { if (Test-Rxp $c) { $rxp = $c; break } }
    }
}
if (-not $rxp) { Stop-With "RXPGuides was not found. Install RestedXP Guides (RXPGuides) for WoW Forever first, then run this again." }
Say "Found: $rxp" "Green"

# 3. Writing into Program Files may need administrator rights: ask once if needed
$probe = Join-Path $rxp ".czg_write_test"
try { [IO.File]::WriteAllText($probe, "x"); Remove-Item $probe -Force }
catch {
    Say "Windows needs administrator rights to write there. Asking now..." "Yellow"
    $args2 = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$($MyInvocation.MyCommand.Path)`"", "-Target", "`"$rxp`"")
    if ($Uninstall) { $args2 += "-Uninstall" }
    try { Start-Process powershell -Verb RunAs -ArgumentList $args2 | Out-Null } catch { Stop-With "Administrator rights were refused. Right-click Install.bat and pick 'Run as administrator'." }
    exit 0
}

$backup = Join-Path $rxp "backup-custom-guides"

# 4a. Uninstall: put the backup back
if ($Uninstall) {
    if (-not (Test-Path $backup)) { Stop-With "No backup found in $backup. Nothing to undo." }
    foreach ($t in $Tocs) { $b = Join-Path $backup $t; if (Test-Path $b) { Copy-Item $b (Join-Path $rxp $t) -Force } }
    foreach ($f in $Files) {
        $b = Join-Path $backup $f; $dst = Join-Path $rxp $f
        if (Test-Path $b) { Copy-Item $b $dst -Force } elseif (Test-Path $dst) { Remove-Item $dst -Force }
    }
    Say ""; Say "Removed. Your files from before the first install are back." "Green"
    Read-Host "Press Enter to close"; exit 0
}

# 4b. Install. Back up what is there, the first time only (so the backup is always the original state)
if (-not (Test-Path $backup)) {
    New-Item -ItemType Directory -Path $backup | Out-Null
    foreach ($n in ($Tocs + $Files)) { $s = Join-Path $rxp $n; if (Test-Path $s) { Copy-Item $s (Join-Path $backup $n) } }
    Say "Backup of your current files: $backup"
}

# The release zip has the three files in "files" next to this script; in the source repository they are in ..\addon
$FilesDir = Join-Path $Here "files"
if (-not (Test-Path $FilesDir)) { $FilesDir = Join-Path (Split-Path -Parent $Here) "addon" }
foreach ($f in $Files) {
    $src = Join-Path $FilesDir $f
    if (-not (Test-Path $src)) { Stop-With "Missing $f next to Install.bat. Unzip the whole package first, then run Install.bat from the unzipped folder." }
    Copy-Item $src (Join-Path $rxp $f) -Force
    Say "Copied $f"
}

# 5. Tell the add-on to load the files: edit each .toc, adding only what is missing
$lineAdaptive = "AdaptiveQuests.lua"
$lineZone     = "CustomZoneGuides.lua [AllowLoadGameType camelot]"
$lineDungeon  = "CustomDungeonGuides.lua [AllowLoadGameType camelot]"
$done = 0
foreach ($t in $Tocs) {
    $path = Join-Path $rxp $t
    if (-not (Test-Path $path)) { continue }
    $text  = [IO.File]::ReadAllText($path, $Utf8)
    $nl    = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
    $lines = New-Object System.Collections.Generic.List[string]
    $lines.AddRange([string[]]($text -split "\r?\n"))
    $has = { param($name) ($lines | Where-Object { ($_.Trim() -split '\s')[0] -ieq $name }).Count -gt 0 }
    if (-not (& $has "AdaptiveQuests.lua")) {
        $i = -1
        for ($k = 0; $k -lt $lines.Count; $k++) { if ($lines[$k].Trim() -ieq "functions.lua") { $i = $k; break } }
        if ($i -ge 0) { $lines.Insert($i + 1, $lineAdaptive) } else { Say "  $t has no functions.lua line; AdaptiveQuests.lua not added there." "Yellow" }
    }
    while ($lines.Count -gt 0 -and $lines[$lines.Count - 1].Trim() -eq "") { $lines.RemoveAt($lines.Count - 1) }
    if (-not (& $has "CustomZoneGuides.lua"))    { $lines.Add($lineZone) }
    if (-not (& $has "CustomDungeonGuides.lua")) { $lines.Add($lineDungeon) }
    [IO.File]::WriteAllText($path, (($lines -join $nl) + $nl), $Utf8)
    $done++
}
if ($done -eq 0) { Stop-With "No RXPGuides .toc file found in $rxp." }
Say "Updated $done .toc file(s)"

Say ""
Say "Done. Start the game (a /reload is not enough the first time)." "Green"
Say "The guides are under 'Zero Dollar XP Zone Guides (A)' and 'Zero Dollar XP Dungeon Quests (A)' in the guide list."
Say "After an RXPGuides update, just run Install.bat again."
Say ""
Read-Host "Press Enter to close"
