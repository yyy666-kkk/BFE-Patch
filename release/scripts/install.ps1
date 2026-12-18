# BF1BOT AI 补丁一键安装脚本
param(
    [string]$GameDir = "",
    [switch]$NonInteractive,
    [switch]$DetectOnly
)

$ErrorActionPreference = "Stop"
# Use this PowerShell's built-in cmdlets even when a PowerShell 7 parent supplied its module paths.
Import-Module ([IO.Path]::Combine($PSHOME, 'Modules', 'Microsoft.PowerShell.Utility')) -Scope Local
if ([Console]::IsOutputRedirected) {
    try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
}

$PackageRoot = Split-Path -Parent $PSScriptRoot
$operationLog = try { & (Join-Path $PSScriptRoot "operation_log.ps1") $PackageRoot "install" } catch {}
if ($operationLog -isnot [scriptblock]) { $operationLog = {} }
& $operationLog "started"
trap { & $operationLog "unhandled_error" 1; break }
$FilesDir    = Join-Path $PackageRoot "files"
$SrcProxy    = Join-Path $FilesDir "dinput8.dll"
$SrcPatches  = Join-Path $FilesDir "bf1bot_patches.txt"
$SrcSpotIni  = Join-Path $FilesDir "bf1bot_spot.ini"
$SrcTweaks   = Join-Path $FilesDir "bf1bot_tweaks.ini"
# Only this independently identified upstream binary may be restored automatically from a backup.
$BackupOriginalSha256 = "4516018d57128b9f563f332dd0148bafb064581558170db6907c097c8c10285e"

function Write-Info([string]$Msg) { Write-Host $Msg -ForegroundColor Cyan }
function Write-Ok([string]$Msg)   { Write-Host $Msg -ForegroundColor Green }
function Write-Warn([string]$Msg) { Write-Host $Msg -ForegroundColor Yellow }
function Write-Err([string]$Msg)  { Write-Host $Msg -ForegroundColor Red }

function Test-OriginalBf1BotDll {
    param(
        [string]$Path,
        [string]$ProxySha256 = ""
    )
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    try {
        $item = Get-Item -LiteralPath $Path -ErrorAction Stop
        if ($item.Length -lt 1000000) { return $false }
        if ($ProxySha256) {
            $h = (Get-FileHash -LiteralPath $Path -Algorithm SHA256 -ErrorAction Stop).Hash
            if ($h -eq $ProxySha256) { return $false }
        }
        $fs = [System.IO.File]::OpenRead($Path)
        try {
            $br = New-Object System.IO.BinaryReader($fs)
            if ($fs.Length -lt 0x40) { return $false }
            $mz = $br.ReadUInt16()
            if ($mz -ne 0x5A4D) { return $false }
            $fs.Position = 0x3C
            $lfanew = $br.ReadInt32()
            if ($lfanew -lt 0x40 -or $lfanew -gt 0x10000) { return $false }
            if ($fs.Length -lt ($lfanew + 24 + 60)) { return $false }
            $fs.Position = $lfanew
            $peSig = $br.ReadUInt32()
            if ($peSig -ne 0x00004550) { return $false }
            $machine = $br.ReadUInt16()
            if ($machine -ne 0x8664) { return $false }
            $fs.Position = $lfanew + 22
            $chars = $br.ReadUInt16()
            if (($chars -band 0x2000) -eq 0) { return $false }
            $optMagic = $br.ReadUInt16()
            if ($optMagic -ne 0x020B) { return $false }
            $fs.Position = $lfanew + 24 + 56
            $sizeOfImage = $br.ReadUInt32()
            if ($sizeOfImage -le 0xECA368) { return $false }
            return $true
        } finally {
            $fs.Dispose()
        }
    } catch {
        return $false
    }
}

function Get-BackupItem([string]$Path, [switch]$Directory) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($item -and $item.PSIsContainer -eq $Directory.IsPresent -and
        -not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -and -not $item.LinkType) {
        return $item
    }
}

function Find-OriginalBf1BotBackup([string]$Dir) {
    if (-not (Get-BackupItem $Dir -Directory)) { return }
    $vanilla = Join-Path $Dir "bf1bot_vanilla_backup"
    $snapshots = @($vanilla)
    $snapshots += @(Get-ChildItem -LiteralPath $Dir -Directory -Filter "bf1bot_patch_backup_*" -Force -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -cmatch '^bf1bot_patch_backup_[0-9]{8}-[0-9]{6}_[0-9A-Fa-f]{32}\z' } |
        Sort-Object Name -Descending | ForEach-Object { $_.FullName })
    $guiRoot = Get-BackupItem (Join-Path $Dir ".bf1bot_gui_backups") -Directory
    if ($guiRoot) {
        $snapshots += @(Get-ChildItem -LiteralPath $guiRoot.FullName -Directory -Force -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -cmatch '^[0-9]{8}_[0-9]{6}(?:_[0-9]{3,})?\z' } |
            Sort-Object Name -Descending | ForEach-Object { $_.FullName })
    }
    foreach ($snapshot in $snapshots) {
        if (-not (Get-BackupItem $snapshot -Directory)) { continue }
        $names = @("dinput8.dll")
        if ($snapshot -eq $vanilla) { $names += "bf1bot.dll" }
        elseif ([IO.Path]::GetDirectoryName($snapshot) -eq $Dir) { $names += "dinput8.dll.orig_dup" }
        foreach ($name in $names) {
            $item = Get-BackupItem (Join-Path $snapshot $name)
            if (-not $item -or $item.Length -ne 7498780) { continue }
            try {
                # Keep the verified bytes so a later change to the backup cannot change what is installed.
                $bytes = [IO.File]::ReadAllBytes($item.FullName)
                $sha = [Security.Cryptography.SHA256]::Create()
                try { $digest = [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace("-", "") }
                finally { $sha.Dispose() }
                if ($digest -eq $BackupOriginalSha256) {
                    return [PSCustomObject]@{ Path = $item.FullName; Bytes = $bytes }
                }
            } catch { continue }
        }
    }
}

function Add-CandidateDir([System.Collections.Generic.List[string]]$List, [string]$Candidate) {
    if ([string]::IsNullOrWhiteSpace($Candidate)) { return }
    $clean = $Candidate.Trim().Trim('"').TrimEnd('\', '/')
    if (-not $clean) { return }
    foreach ($existing in $List) {
        if ($existing.Equals($clean, [System.StringComparison]::OrdinalIgnoreCase)) { return }
    }
    $List.Add($clean)
}

function Find-BF1GameDir {
    param([string]$RootHint)
    $candidates = New-Object 'System.Collections.Generic.List[string]'

    # 1. 解压包自身与上级目录（适配直接解压在游戏目录内的场景）
    Add-CandidateDir $candidates $RootHint
    Add-CandidateDir $candidates (Split-Path -Parent $RootHint)

    # 2. EA / Origin 注册表（EA App 与 Origin 两套键名都试）
    foreach ($regPath in @(
        "HKLM:\SOFTWARE\EA Games\Battlefield 1",
        "HKLM:\SOFTWARE\WOW6432Node\EA Games\Battlefield 1",
        "HKCU:\SOFTWARE\EA Games\Battlefield 1",
        "HKLM:\SOFTWARE\Origin Games\Battlefield 1",
        "HKLM:\SOFTWARE\WOW6432Node\Origin Games\Battlefield 1",
        "HKCU:\SOFTWARE\Origin Games\Battlefield 1"
    )) {
        try {
            $props = Get-ItemProperty -LiteralPath $regPath -ErrorAction Stop
            foreach ($key in @("Install Dir", "InstallDir", "InstallLocation")) {
                if ($props.$key) { Add-CandidateDir $candidates $props.$key }
            }
        } catch {}
    }

    # 2b. 卸载记录里的安装位置：大部分非标准安装（含绿色版解压后注册过卸载项的）都能在这里找到
    foreach ($un in @(
        "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*",
        "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*",
        "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*"
    )) {
        try {
            foreach ($entry in Get-ItemProperty -Path $un -ErrorAction SilentlyContinue) {
                if ($entry.DisplayName -match "Battlefield\s*1" -and $entry.InstallLocation) {
                    Add-CandidateDir $candidates $entry.InstallLocation
                }
            }
        } catch {}
    }

    # 3. Steam 注册表与 libraryfolders.vdf
    $steamRoots = New-Object 'System.Collections.Generic.List[string]'
    foreach ($regInfo in @(
        @{ Path = "HKCU:\Software\Valve\Steam"; Key = "SteamPath" },
        @{ Path = "HKLM:\SOFTWARE\WOW6432Node\Valve\Steam"; Key = "InstallPath" },
        @{ Path = "HKLM:\SOFTWARE\Valve\Steam"; Key = "InstallPath" }
    )) {
        try {
            $props = Get-ItemProperty -LiteralPath $regInfo.Path -ErrorAction Stop
            $val = $props.($regInfo.Key)
            if ($val) {
                $norm = ($val -replace '/', '\').TrimEnd('\')
                Add-CandidateDir $steamRoots $norm
            }
        } catch {}
    }
    foreach ($sr in $steamRoots) {
        Add-CandidateDir $candidates (Join-Path $sr "steamapps\common\Battlefield 1")
        $vdf = Join-Path $sr "steamapps\libraryfolders.vdf"
        if (Test-Path -LiteralPath $vdf -PathType Leaf) {
            try {
                $content = Get-Content -LiteralPath $vdf -Raw -Encoding UTF8
                $regexMatches = [regex]::Matches($content, '"path"\s+"([^"]+)"')
                foreach ($m in $regexMatches) {
                    $lib = ($m.Groups[1].Value -replace '\\\\', '\').TrimEnd('\')
                    Add-CandidateDir $candidates (Join-Path $lib "steamapps\common\Battlefield 1")
                }
            } catch {}
        }
    }

    # 4. 每个固定/移动磁盘的常见位置（不再只限 C-H）
    $drives = @()
    try {
        foreach ($d in [System.IO.DriveInfo]::GetDrives()) {
            if ($d.IsReady -and ($d.DriveType -eq [System.IO.DriveType]::Fixed -or $d.DriveType -eq [System.IO.DriveType]::Removable)) {
                $drives += $d.Name.TrimEnd("\")
            }
        }
    } catch {}
    $subDirs = @(
        "SteamLibrary\steamapps\common\Battlefield 1",
        "Steam\steamapps\common\Battlefield 1",
        "Program Files (x86)\Steam\steamapps\common\Battlefield 1",
        "Program Files\Steam\steamapps\common\Battlefield 1",
        "Program Files\EA Games\Battlefield 1",
        "Program Files (x86)\EA Games\Battlefield 1",
        "Program Files (x86)\Origin Games\Battlefield 1",
        "Program Files\Origin Games\Battlefield 1",
        "Origin Games\Battlefield 1",
        "EA Games\Battlefield 1",
        "Games\Battlefield 1",
        "Games\BF1",
        "Battlefield 1",
        "BF1"
    )
    foreach ($drv in $drives) {
        foreach ($sub in $subDirs) { Add-CandidateDir $candidates (Join-Path $drv $sub) }
    }

    # 只要求是战地1离线目录（含 BF1OFFLINE.exe）。原版模组是否已装由后面的安装步骤判断，
    # 这样「全新安装」和「配置台自动探测」都能先找到游戏目录。
    foreach ($dir in $candidates) {
        if (Test-Path -LiteralPath (Join-Path $dir "BF1OFFLINE.exe") -PathType Leaf) { return $dir }
    }

    # 5. 兜底：在磁盘根目录浅层搜 BF1OFFLINE.exe（最多 3 层，跳过系统目录）
    foreach ($drv in $drives) {
        try {
            $hit = Get-ChildItem -LiteralPath $drv -Filter "BF1OFFLINE.exe" -File -Recurse -Depth 3 -ErrorAction SilentlyContinue |
                   Where-Object { $_.FullName -notmatch "\\(Windows|ProgramData|\$Recycle)" } |
                   Select-Object -First 1
            if ($hit) { return (Split-Path -Parent $hit.FullName) }
        } catch {}
    }
    return $null
}

if ($DetectOnly) {
    $detected = Find-BF1GameDir -RootHint $PackageRoot
    if ($detected) { & $operationLog "detect_found" 0 -Target $detected }
    else { & $operationLog "detect_missing" 0 }
    $detected
    return
}

function Select-GameDirManually {
    $owner = $null
    try {
        Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
        $dlg = New-Object System.Windows.Forms.OpenFileDialog
        $dlg.Title = "请选择战地1游戏目录中的 BF1OFFLINE.exe"
        $dlg.Filter = "BF1OFFLINE.exe|BF1OFFLINE.exe|可执行文件 (*.exe)|*.exe"
        $dlg.CheckFileExists = $true
        $dlg.Multiselect = $false
        $owner = New-Object System.Windows.Forms.Form
        $owner.TopMost = $true
        if ($dlg.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) {
            return (Split-Path -Parent $dlg.FileName)
        }
    } catch {
    } finally {
        if ($owner) { $owner.Dispose() }
    }

    $typed = Read-Host "请直接粘贴游戏根目录路径（直接回车取消退出）"
    if ([string]::IsNullOrWhiteSpace($typed)) { return $null }
    return $typed.Trim().Trim('"').TrimEnd('\')
}

function Test-DirWritable([string]$Dir) {
    $probe = Join-Path $Dir (".bf1bot_write_test_" + [guid]::NewGuid().ToString("N") + ".tmp")
    try {
        [System.IO.File]::WriteAllBytes($probe, [byte[]]@(0))
        Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue
        return $true
    } catch {
        return $false
    }
}

function Get-VerifiedPackageInfo {
    $problems = [Collections.Generic.List[string]]::new()
    $manifest = $null
    $manifestFile = Join-Path $PackageRoot "manifest.json"
    try {
        $manifest = Get-Content -LiteralPath $manifestFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($manifest.project -cne "BF1BOT AI Patch" -or $manifest.files -isnot [PSCustomObject]) {
            throw "项目或文件清单不正确"
        }
    } catch {
        $problems.Add("manifest.json 缺失或损坏，无法取得包内文件的 SHA-256。")
    }

    # A deliberate GUI save changes the package copies of these three configuration files.
    $mutable = @("files/bf1bot_patches.txt", "files/bf1bot_spot.ini", "files/bf1bot_tweaks.ini")
    $packageSaved = $false
    $state = Join-Path $PackageRoot "gui\.gui_state.json"
    if ([IO.File]::Exists($state)) {
        try {
            $guiState = Get-Content -LiteralPath $state -Raw -Encoding UTF8 | ConvertFrom-Json
            $packageSaved = ($guiState.package_saved -is [bool] -and $guiState.package_saved) -or $guiState.config_source -eq "repo"
        } catch {}
    }
    $required = @("VERSION", "files/dinput8.dll", "scripts/install.ps1", "scripts/update_release.py",
        "gui/release_version.py", "gui/runtime/python.exe", "files/extensions/corridor_roof_guard.json",
        "files/extensions/vehicle_goal_hysteresis.json") + $mutable
    if ($manifest.files) {
        # Verify the libraries imported by the embedded Python as well as python.exe.
        $required += @($manifest.files.PSObject.Properties.Name | Where-Object {
            $_ -cne "gui/runtime/python.exe" -and $_ -cmatch '^gui/runtime/[A-Za-z0-9_-][A-Za-z0-9._-]*$'
        })
    }
    foreach ($name in $required) {
        $path = Join-Path $PackageRoot $name
        if (-not [IO.File]::Exists($path)) {
            $problems.Add("$name 缺失")
            continue
        }
        if (-not $manifest.files) { continue }
        $entry = $manifest.files.PSObject.Properties[$name]
        if (-not $entry -or $entry.Value -isnot [string] -or $entry.Value -notmatch '^[0-9a-fA-F]{64}$') {
            $problems.Add("manifest.json 中缺少 $name 的有效 SHA-256")
            continue
        }
        if ($packageSaved -and $mutable -contains $name) { continue }
        try {
            $actual = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
            if ($actual -ne $entry.Value) { $problems.Add("$name 校验失败（SHA-256 与 manifest 不符）") }
        } catch {
            $problems.Add("$name 读取或校验失败")
        }
    }
    if ($problems.Count -gt 0) {
        & $operationLog "package_integrity_failed" 1
        Write-Err "[错误] 安装包不完整，以下文件缺失或损坏："
        foreach ($problem in $problems) { Write-Err "  - $problem" }
        Write-Err "请从官方发布页取得 ZIP 和 SHA256SUMS.txt，核对完整 ZIP 的 SHA-256，再重新完整解压到一个新文件夹。"
        Write-Err "如果文件在解压后消失，请检查安全软件的隔离历史。"
        Write-Err "当前包目录：$PackageRoot"
        exit 1
    }
    return [PSCustomObject]@{
        ProxyHash = $manifest.files.PSObject.Properties["files/dinput8.dll"].Value
        PackageSaved = $packageSaved
        BaselineCount = $manifest.patch_count
        DefaultCount = $manifest.default_patch_count
    }
}

$python = Join-Path $PackageRoot "gui\runtime\python.exe"
$versionCheck = Join-Path $PSScriptRoot "update_release.py"
$packageInfo = Get-VerifiedPackageInfo
$proxyHash = $packageInfo.ProxyHash
& $operationLog "package_verified"

$version = [IO.File]::ReadAllText((Join-Path $PackageRoot "VERSION")).Trim()
$patchCount = $packageInfo.BaselineCount
Write-Host "======================================================" -ForegroundColor Cyan
Write-Host "  BF1BOT AI 补丁 v$version 一键安装程序" -ForegroundColor Cyan
Write-Host "  ($patchCount 条 AI 行为补丁 + 原生自动标记)" -ForegroundColor Cyan
Write-Host "======================================================" -ForegroundColor Cyan
Write-Host ""

$targetDir = $null
if (-not [string]::IsNullOrWhiteSpace($GameDir)) {
    $targetDir = $GameDir.Trim().Trim('"').TrimEnd('\')
    & $operationLog "target_explicit" -Target $targetDir
} else {
    $detected = Find-BF1GameDir -RootHint $PackageRoot
    if ($NonInteractive) {
        $targetDir = $detected
        & $operationLog "target_automatic" -Target $targetDir
    } elseif ($detected) {
        Write-Info "检测到战地1离线目录：$detected"
        $ans = Read-Host "按回车确认安装到此目录，或输入 N 手动选择目录"
        if ([string]::IsNullOrWhiteSpace($ans) -or $ans.Trim().Equals("Y", [System.StringComparison]::OrdinalIgnoreCase)) {
            $targetDir = $detected
            & $operationLog "target_automatic" -Target $targetDir
        } else {
            $targetDir = Select-GameDirManually
            & $operationLog "target_manual" -Target $targetDir
        }
    } else {
        Write-Warn "未自动检测到战地1游戏目录（已扫描注册表、Steam 库和所有磁盘的常见位置）。"
        Write-Warn "请在接下来的弹窗里选择游戏根目录下的 BF1OFFLINE.exe；取消则退出。"
        $targetDir = Select-GameDirManually
        & $operationLog "target_manual" -Target $targetDir
    }
}

if ([string]::IsNullOrWhiteSpace($targetDir) -or -not (Test-Path -LiteralPath $targetDir -PathType Container)) {
    & $operationLog "target_missing" 1
    Write-Err "[取消] 未指定有效的战地1游戏目录。"
    Write-Err ""
    Write-Err "常见原因与处理办法："
    Write-Err "  1. 还没安装原版离线模组：游戏根目录里必须有 BF1OFFLINE.exe（不是 bf1.exe）。"
    Write-Err "  2. 游戏装在非常规位置：自动检测只扫常见路径与磁盘根目录三层以内，"
    Write-Err "     这种情况请重新运行本程序，在弹窗里手动选中游戏根目录下的 BF1OFFLINE.exe。"
    Write-Err "  3. 想跳过检测：把本补丁包整个解压到游戏根目录里再运行「一键安装.bat」。"
    Write-Err "  4. 也可以直接在命令行指定目录："
    Write-Err '     一键安装.bat -GameDir "D:\Games\Battlefield 1"'
    exit 1
}

$exePath = Join-Path $targetDir "BF1OFFLINE.exe"
if (-not (Test-Path -LiteralPath $exePath -PathType Leaf)) {
    & $operationLog "executable_missing" 1
    Write-Err "[错误] 所选目录中未找到 BF1OFFLINE.exe：$targetDir"
    Write-Err "请确认你选择的是已安装原版 BF1BOT v0.3 的战地1根目录。"
    exit 1
}

$running = Get-Process -Name "BF1OFFLINE" -ErrorAction SilentlyContinue
if ($running) {
    & $operationLog "game_running" 1
    Write-Err "[错误] 检测到 BF1OFFLINE.exe 正在运行！"
    Write-Err "请先完全退出游戏及其控制台窗口后，再重新运行安装程序。"
    exit 1
}

# An interactive selection can leave the package open for a while. Recheck before writing.
$packageInfo = Get-VerifiedPackageInfo
if ($proxyHash -ne $packageInfo.ProxyHash) {
    & $operationLog "package_changed" 1
    Write-Err "[错误] 选择目录期间包内代理发生变化，请重新核验官方 ZIP 并完整解压。"
    exit 1
}
if (-not (Test-DirWritable $targetDir)) {
    & $operationLog "target_not_writable" 1
    Write-Err "[错误] 当前没有权限写入游戏目录：$targetDir"
    Write-Err "请右键点击「一键安装.bat」-> 选择「以管理员身份运行」后重试。"
    exit 1
}

$targetDir = (Get-Item -LiteralPath $targetDir).FullName
$versionMarker = Join-Path $targetDir "bf1bot_patch_version.txt"
$lockPath = Join-Path $targetDir ".bf1bot_install.lock"
try {
    $lock = [IO.FileStream]::new($lockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite,
        [IO.FileShare]::None, 1, [IO.FileOptions]::DeleteOnClose)
} catch {
    Write-Err "[错误] 无法锁定游戏目录，请先关闭其他安装或还原程序。"
    & $operationLog "target_lock_failed" 1
    exit 1
}
try {
    & $python -I -B -X utf8 $versionCheck install-check --game-dir $targetDir
    if ($LASTEXITCODE -ne 0) { & $operationLog "version_guard_failed" 1; exit 1 }

    $dstBot = Join-Path $targetDir "bf1bot.dll"
    $dstProxy = Join-Path $targetDir "dinput8.dll"
    $dstPatches = Join-Path $targetDir "bf1bot_patches.txt"
    $dstSpotIni = Join-Path $targetDir "bf1bot_spot.ini"
    $dstTweaks = Join-Path $targetDir "bf1bot_tweaks.ini"
    $botExists = [IO.File]::Exists($dstBot)
    $botValid = Test-OriginalBf1BotDll -Path $dstBot -ProxySha256 $proxyHash
    $dinValid = Test-OriginalBf1BotDll -Path $dstProxy -ProxySha256 $proxyHash
    $originalBackup = $null
    if (-not $botValid -and -not $dinValid) {
        & $operationLog "searching_upstream_backups"
        $originalBackup = Find-OriginalBf1BotBackup $targetDir
        if (-not $originalBackup) {
            & $operationLog "upstream_missing" 1
            Write-Err "[错误] 未在目录中检测到原版模组，本目录的备份中也没有通过校验的原版 DLL：$targetDir"
            Write-Err "请在本包的「参数控制台 → 部署与备份 → 原版离线模组导入」为该游戏目录导入原版模组 ZIP，再运行「一键安装.bat」。"
            exit 1
        }
    }

    $extRows = [Collections.Generic.List[string]]::new()
    $extDir = Join-Path $FilesDir "extensions"
    if (Test-Path -LiteralPath $extDir -PathType Container) {
        foreach ($file in Get-ChildItem -LiteralPath $extDir -File -Filter "*.json" | Sort-Object Name) {
            $spec = Get-Content -LiteralPath $file.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($spec.default -eq $false) { continue }
            foreach ($patch in $spec.patches) {
                $why = $patch.why -replace '\s+', ' '
                $extRows.Add(("{0} | {1} | {2} | {3}" -f $patch.rva, $patch.expect, $patch.bytes, $why))
            }
        }
    }

    # Snapshot the files this operation may change before the first write to the game.
    & $operationLog "backing_up_files"
    $targets = @($dstProxy, $dstPatches, $dstSpotIni, $dstTweaks, $versionMarker)
    if (-not $botValid) { $targets += $dstBot }
    $backup = Join-Path $targetDir ("bf1bot_patch_backup_" + (Get-Date -Format "yyyyMMdd-HHmmss") + "_" + [Guid]::NewGuid().ToString("N"))
    $saved = @{}
    foreach ($path in $targets) {
        $targetItem = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
        if ($targetItem -and ($targetItem.LinkType -or ($targetItem.Attributes -band [IO.FileAttributes]::ReparsePoint))) {
            throw "游戏目录中的安装目标是链接，请检查后重试：$path"
        }
        if ($targetItem -and $targetItem.PSIsContainer) { throw "需要文件，但发现了同名目录：$path" }
    }
    [IO.Directory]::CreateDirectory($backup) | Out-Null
    foreach ($path in $targets) {
        if (-not [IO.File]::Exists($path)) { continue }
        $name = [IO.Path]::GetFileName($path)
        if ($path -eq $dstBot) { $name = "bf1bot.dll.invalid_replaced" }
        if ($path -eq $dstProxy -and $botValid -and $dinValid) { $name = "dinput8.dll.orig_dup" }
        $saved[$path] = Join-Path $backup $name
        [IO.File]::Copy($path, $saved[$path])
    }
    try {
        if ($originalBackup) {
            & $operationLog "restoring_upstream_backup"
            Write-Info "[自修复] 正在从已核验的本地备份恢复 bf1bot.dll：$($originalBackup.Path)"
            [IO.File]::WriteAllBytes($dstBot, $originalBackup.Bytes)
        } elseif (-not $botValid) {
            & $operationLog "preserving_upstream"
            if ($botExists) { Write-Warn "[自修复] 已备份误放的 bf1bot.dll，正在重新部署原版模组。" }
            else { Write-Info "[首次安装] 正在保存原版 bf1bot.dll。" }
            [IO.File]::Copy($dstProxy, $dstBot, $true)
        }
        & $operationLog "writing_proxy"
        [IO.File]::Copy($SrcProxy, $dstProxy, $true)
        if (-not [IO.File]::Exists($dstProxy) -or (Get-FileHash -LiteralPath $dstProxy).Hash -ne $proxyHash) {
            throw "dinput8.dll 写入游戏目录后 SHA-256 与 manifest 不符，请检查安全软件的隔离历史。"
        }

        & $operationLog "applying_configuration"
        if ($saved.ContainsKey($dstPatches)) {
            $expectedPatchHash = (Get-FileHash -LiteralPath $saved[$dstPatches]).Hash
            Write-Info "保留现有补丁表及规则选择。"
        } else {
            $defaultBytes = [IO.File]::ReadAllBytes($SrcPatches)
            if ($extRows.Count -gt 0 -and -not $packageInfo.PackageSaved) {
                $nl = [Environment]::NewLine
                $extra = $nl + "# ---- 默认启用的可选规则 ----" + $nl + ($extRows -join $nl) + $nl
                $defaultBytes += [Text.Encoding]::UTF8.GetBytes($extra)
            }
            $sha = [Security.Cryptography.SHA256]::Create()
            try { $expectedPatchHash = [BitConverter]::ToString($sha.ComputeHash([byte[]]$defaultBytes)).Replace("-", "") }
            finally { $sha.Dispose() }
            [IO.File]::WriteAllBytes($dstPatches, [byte[]]$defaultBytes)
        }
        if (-not $saved.ContainsKey($dstSpotIni)) { [IO.File]::Copy($SrcSpotIni, $dstSpotIni) }
        if (-not $saved.ContainsKey($dstTweaks)) {
            [IO.File]::Copy($SrcTweaks, $dstTweaks)
        } else {
            # Only the untouched published v3.6.9 default is known to contain this accidental ban.
            $oldHash = (Get-FileHash -LiteralPath $dstTweaks).Hash
            if ($oldHash -eq "3825eef4047f660b3034f358d148f2c69e66f4fa83b1598f042219ed78d25795") {
                $oldText = [IO.File]::ReadAllText($dstTweaks).Replace("banned_gadgets=FlareGun,Mortar", "banned_gadgets=")
                [IO.File]::WriteAllText($dstTweaks, $oldText, [Text.UTF8Encoding]::new($false))
                Write-Info "已修正 v3.6.9 原始默认配置中的误禁道具。"
            }
            if ($saved.ContainsKey($versionMarker) -and
                -not (Select-String -LiteralPath $saved[$versionMarker] -Pattern '^\s*version_scheme\s*=' -Quiet) -and
                -not (Select-String -LiteralPath $dstTweaks -Pattern '^\s*\[aircraft\]\s*$' -Quiet)) {
                $setting = Select-String -LiteralPath $SrcTweaks -Pattern '^\s*fixed_aa_pause_ticks\s*=\s*\d+\s*$' | Select-Object -First 1
                if ($setting) {
                    $nl = [Environment]::NewLine
                    [IO.File]::AppendAllText($dstTweaks, $nl + "[aircraft]" + $nl + $setting.Line.Trim() + $nl, [Text.UTF8Encoding]::new($false))
                    Write-Info "已为旧版配置补充发行包的防空炮默认设置。"
                }
            }
        }
        foreach ($path in @($dstProxy, $dstPatches, $dstSpotIni, $dstTweaks)) {
            Unblock-File -LiteralPath $path -ErrorAction SilentlyContinue
        }
        $rowCount = @(Get-Content -LiteralPath $dstPatches -Encoding UTF8 | Where-Object { $_ -match '^\s*0x[0-9a-f]+\s*\|' }).Count
        & $operationLog "verifying_deployment"
        $patchOk = (Get-FileHash -LiteralPath $dstPatches).Hash -eq $expectedPatchHash
        if ($originalBackup) {
            $botOk = (Get-FileHash -LiteralPath $dstBot).Hash -eq $BackupOriginalSha256
        } else {
            $botOk = Test-OriginalBf1BotDll -Path $dstBot -ProxySha256 $proxyHash
        }
        if (-not $patchOk -or -not $botOk) {
            throw "安装后文件核验失败。"
        }
        if (-not [IO.File]::Exists($dstProxy) -or (Get-FileHash -LiteralPath $dstProxy).Hash -ne $proxyHash) {
            throw "dinput8.dll 安装完成前复核失败，请检查安全软件的隔离历史。"
        }
        $marker = @("version=$version", "version_scheme=semver", "patches=$rowCount", "installed=$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')")
        [IO.File]::WriteAllLines($versionMarker, [string[]]$marker, [Text.UTF8Encoding]::new($false))
        & $operationLog "version_marker_written"
    } catch {
        $failure = $_
        & $operationLog "rolling_back"
        foreach ($path in $targets) {
            try {
                if ($saved.ContainsKey($path)) {
                    if (-not [IO.File]::Exists($path) -or (Get-FileHash -LiteralPath $path).Hash -ne (Get-FileHash -LiteralPath $saved[$path]).Hash) {
                        [IO.File]::Copy($saved[$path], $path, $true)
                    }
                } elseif ([IO.File]::Exists($path)) {
                    [IO.File]::Delete($path)
                }
            } catch {
                & $operationLog "rollback_file_failed"
                Write-Err "[还原失败] $path，请使用备份恢复：$backup"
            }
        }
        throw "安装中止：$failure，备份位于 $backup"
    }
    if ($saved.Count -gt 0) {
        Write-Info "旧版备份目录：$backup"
    } else {
        [IO.Directory]::Delete($backup)
    }
} catch {
    Write-Err "[错误] $($_.Exception.Message)"
    & $operationLog "install_failed" 1
    exit 1
} finally {
    $lock.Dispose()
}

Write-Ok "[安装成功] BF1BOT AI 补丁 v$version 已部署到 $targetDir"
Write-Host "本包基线 $patchCount 条，默认 $($packageInfo.DefaultCount) 条，实际安装 $rowCount 条。"

$stateFile = Join-Path $PackageRoot 'gui\.gui_state.json'
$tempState = "$stateFile.$([Guid]::NewGuid().ToString('N')).tmp"
try {
    $settings = [PSCustomObject]@{}
    if ([IO.File]::Exists($stateFile)) {
        $settings = Get-Content -LiteralPath $stateFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($settings -isnot [PSCustomObject]) { throw "无法识别原有配置台状态文件。" }
    }
    $settings | Add-Member -NotePropertyName game_dir -NotePropertyValue $targetDir -Force
    $settings | Add-Member -NotePropertyName config_source -NotePropertyValue 'game' -Force
    [IO.File]::WriteAllText($tempState, (ConvertTo-Json $settings -Depth 32 -Compress))
    if ([IO.File]::Exists($stateFile)) {
        [IO.File]::Replace($tempState, $stateFile, [NullString]::Value)
    } else {
        [IO.File]::Move($tempState, $stateFile)
    }
} catch {
    & $operationLog "gui_state_save_failed"
    Write-Warn "无法在发布包中记住游戏目录。请在配置台的部署页扫描该目录后启动。"
} finally {
    if ([IO.File]::Exists($tempState)) { [IO.File]::Delete($tempState) }
}
Write-Host "双击本包的「启动离线游戏.bat」开始游戏。开启精英兵时，它会自动使用已应用的 Frosty 方案。"
Write-Host "进局后可在聊天栏输入 !setbot 数量。"
Write-Host "验证生效：启动后可查看游戏目录 bf1bot_patch.log，正常应包含："
Write-Host "          patch summary: ok=$rowCount fail=0 skipped=0"
Write-Host "          spot_hooks installed=3"
Write-Host "          vehicle_hooks installed=2 / v35_hooks installed=17"
Write-Host "          spot_engine ready native_active=0x153DC00"
& $operationLog "completed" 0
exit 0
