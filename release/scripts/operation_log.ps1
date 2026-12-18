param(
    [string]$BundleRoot,
    [ValidateSet("install", "uninstall", "update_online", "update_local")][string]$OperationName
)

# Only event names supplied by the scripts are recorded. Paths use the same opaque identifier across runs.
$pathId = {
    param([string]$Value)
    try {
        $full = (Get-Item -LiteralPath $Value -Force -ErrorAction Stop).FullName.TrimEnd('\', '/').Replace('/', '\').ToLowerInvariant()
        $sha = [Security.Cryptography.SHA256]::Create()
        try { return [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($full))).Replace("-", "").Substring(0, 16).ToLowerInvariant() }
        finally { $sha.Dispose() }
    } catch { return $null }
}
$bundleId = & $pathId $BundleRoot
$release = "unknown"
try {
    $value = [IO.File]::ReadAllText((Join-Path $BundleRoot "VERSION")).Trim()
    if ($value.Length -le 128 -and $value -cmatch '^[0-9]+\.[0-9]+\.[0-9]+(?:-(?:alpha|beta|rc)\.[0-9]+)?(?:\+[a-zA-Z0-9.-]+)?\z') { $release = $value }
} catch {}

$writer = $null
$fileName = "operation-$OperationName-$([Guid]::NewGuid().ToString('N')).jsonl"
foreach ($directory in @((Join-Path $BundleRoot "bf1bot_logs"), (Join-Path ([IO.Path]::GetTempPath()) "BF1BOT-OperationLogs"))) {
    $stream = $null
    try {
        $folder = [IO.Directory]::CreateDirectory($directory)
        if ($folder.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
        $stream = [IO.File]::Open((Join-Path $directory $fileName), [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::Read)
        $writer = [IO.StreamWriter]::new($stream, [Text.UTF8Encoding]::new($false))
        $writer.AutoFlush = $true
        break
    } catch {
        if ($stream) { try { $stream.Dispose() } catch {} }
        $writer = $null
    }
}

return {
    param([string]$Event, [Nullable[int]]$ExitCode = $null, [string]$Target = "")
    if (-not $writer) { return }
    try {
        if ($Event -cnotmatch '^[a-z][a-z0-9_]{0,47}\z') { return }
        $row = [ordered]@{ time_utc = [DateTime]::UtcNow.ToString("o"); operation = $OperationName
            version = $release; pid = $PID; event = $Event; package_id = $bundleId }
        if ($Target) { $row.target_id = & $pathId $Target }
        if ($null -ne $ExitCode) { $row.exit_code = $ExitCode }
        $writer.WriteLine((ConvertTo-Json -InputObject $row -Compress))
    } catch {} finally {
        if ($null -ne $ExitCode) { try { $writer.Dispose() } catch {} }
    }
}.GetNewClosure()
