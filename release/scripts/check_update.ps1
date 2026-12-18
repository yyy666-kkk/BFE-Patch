# 使用本包内的 Python、SemVer 规则及 GitHub 官方发行校验值检查更新。
param(
    [switch]$CheckOnly,
    [switch]$NonInteractive,
    [switch]$NoMirror,
    [switch]$ForceMirror,
    [switch]$DryRun,
    [string]$Tag,
    [ValidateSet("auto", "stable", "alpha", "beta", "rc")][string]$Channel = "auto",
    [string]$GameDir
)
$ErrorActionPreference = "Stop"
if ([Console]::IsOutputRedirected) { [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false) }
$packageRoot = Split-Path -Parent $PSScriptRoot
$operationLog = try { & (Join-Path $PSScriptRoot "operation_log.ps1") $packageRoot "update_online" } catch {}
if ($operationLog -isnot [scriptblock]) { $operationLog = {} }
& $operationLog "started" -Target $GameDir
trap { & $operationLog "unhandled_error" 1; break }
& $operationLog ("channel_" + $Channel.ToLowerInvariant())
if ($CheckOnly) { & $operationLog "check_only" }
if ($DryRun) { & $operationLog "dry_run" }
if ($NoMirror) { & $operationLog "no_mirror" }
if ($ForceMirror) { & $operationLog "force_mirror" }
$python = Join-Path $packageRoot "gui\runtime\python.exe"
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    & $operationLog "runtime_missing" 1
    Write-Host "[错误] 缺少随包 Python。请完整解压发行包。" -ForegroundColor Red
    exit 1
}
$arguments = @("-I", "-B", "-X", "utf8", (Join-Path $PSScriptRoot "update_release.py"), "online", "--channel", $Channel.ToLowerInvariant())
if ($CheckOnly) { $arguments += "--check-only" }
if ($NonInteractive) { $arguments += "--non-interactive" }
if ($NoMirror) { $arguments += "--no-mirror" }
if ($ForceMirror) { $arguments += "--force-mirror" }
if ($DryRun) { $arguments += "--dry-run" }
if ($Tag) { $arguments += @("--tag", $Tag) }
if ($GameDir) { $arguments += @("--game-dir", [IO.Path]::GetFullPath($GameDir)) }
& $operationLog "updater_dispatched"
& $python @arguments
$resultCode = $LASTEXITCODE
if ($resultCode -eq 0) { & $operationLog "completed" $resultCode }
else { & $operationLog "updater_failed" $resultCode }
exit $resultCode
