param(
    [string]$FrostyDirectory,
    [string]$GameDirectory,
    [string]$OutputDirectory,
    [switch]$Force,
    [switch]$NonInteractive
)

$ErrorActionPreference = 'Stop'
# Load Add-Type from the current host when the parent shell uses a different PowerShell version.
Import-Module ([IO.Path]::Combine($PSHOME, 'Modules', 'Microsoft.PowerShell.Utility')) -Scope Local
if ([Console]::IsOutputRedirected) { [Console]::OutputEncoding = New-Object Text.UTF8Encoding($false) }
$packageRoot = Split-Path -Parent $PSScriptRoot

function Select-LocalFolder([string]$Description) {
    Add-Type -AssemblyName System.Windows.Forms
    $dialog = New-Object System.Windows.Forms.FolderBrowserDialog
    try {
        $dialog.Description = $Description
        $dialog.ShowNewFolderButton = $false
        if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { return $dialog.SelectedPath }
        return $null
    } finally { $dialog.Dispose() }
}

try {
    $helper = Join-Path $packageRoot 'Frosty\Tools\BF1ElitePrepare.exe'
    if (-not (Test-Path -LiteralPath $helper -PathType Leaf)) { throw "缺少导出工具。请完整解压发布包后重试。" }
    if (-not $FrostyDirectory) {
        if ($NonInteractive) { throw "需要指定 -FrostyDirectory（已解压的 Frosty Editor 1.0.6.3 目录）。" }
        $FrostyDirectory = Select-LocalFolder '选择已解压的 Frosty Editor 1.0.6.3 目录（含 FrostyEditor.exe）'
        if (-not $FrostyDirectory) { Write-Host '已取消。'; exit 0 }
    }
    if (-not $GameDirectory) {
        if ($NonInteractive) { throw "需要指定 -GameDirectory（含完整 Data 和 Patch 的 BF1 目录）。" }
        $GameDirectory = Select-LocalFolder '选择 Battlefield 1 游戏根目录（含 Data 和 Patch）'
        if (-not $GameDirectory) { Write-Host '已取消。'; exit 0 }
    }
    if (-not $OutputDirectory) { $OutputDirectory = Join-Path $packageRoot 'Frosty\Mods' }
    $outputPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
    $existing = @('BF1-Bot-Elite-Deploy.fbmod','BF1-Player-Elite-Menu.fbmod') |
        Where-Object { Test-Path -LiteralPath (Join-Path $outputPath $_) -PathType Leaf }
    if ($existing -and -not $Force) {
        if ($NonInteractive) { throw "输出目录已有资源包。指定其他目录或用 -Force 确认重新导出。" }
        Add-Type -AssemblyName System.Windows.Forms
        $answer = [System.Windows.Forms.MessageBox]::Show("输出目录已有精英兵资源包。是否重新导出并替换？`r`n$outputPath",
            '准备精英兵资源','YesNo','Question','Button2')
        if ($answer -ne [System.Windows.Forms.DialogResult]::Yes) { Write-Host '已保留现有资源包。'; exit 0 }
        $Force = $true
    }
    $editorPath = (Resolve-Path -LiteralPath $FrostyDirectory).Path
    $gamePath = (Resolve-Path -LiteralPath $GameDirectory).Path
    $arguments = @('--frosty', $editorPath, '--game', $gamePath, '--output', $outputPath)
    if ($Force) { $arguments += '--force' }
    & $helper @arguments
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Host '在 Frosty Mod Manager 中导入这两份 .fbmod，按需要启用相应的包并应用。' -ForegroundColor Green
    exit 0
} catch {
    [Console]::Error.WriteLine("准备精英兵资源失败。" + $_.Exception.Message)
    exit 1
}
