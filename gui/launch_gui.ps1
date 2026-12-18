# Launch the BF1BOT configurator with its bundled runtime or a local Python.
param(
    [Alias('-port')][int]$Port,
    [Alias('game-dir', '-game-dir')][string]$GameDir,
    [Alias('proxy-dll', '-proxy-dll')][string]$ProxyDll,
    [Alias('no-browser', '-no-browser')][switch]$NoBrowser,
    [Alias('launch-game', '-launch-game')][switch]$LaunchGame
)

$serverArgs = @((Join-Path $PSScriptRoot 'server.py'))
if ($PSBoundParameters.ContainsKey('Port')) { $serverArgs += @('--port', [string]$Port) }
if ($PSBoundParameters.ContainsKey('GameDir')) { $serverArgs += @('--game-dir', $GameDir) }
if ($PSBoundParameters.ContainsKey('ProxyDll')) { $serverArgs += @('--proxy-dll', $ProxyDll) }
if ($NoBrowser) { $serverArgs += '--no-browser' }
if ($LaunchGame) { $serverArgs += '--launch-game' }
if (!$NoBrowser -and !$LaunchGame -and $args -notcontains '--app') { $serverArgs += '--app' }
$serverArgs += $args

$tested = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
$storeAliases = [IO.Path]::Combine([string]$env:LOCALAPPDATA, 'Microsoft\WindowsApps')

function Quote-WindowsArgument([string]$value) {
    # Windows PowerShell 5 otherwise loses a trailing backslash before the
    # closing quote of a path containing spaces.
    return '"' + (($value -replace '(\\*)"', '$1$1\"') -replace '(\\+)$', '$1$1') + '"'
}

function Try-Launch([string]$program, [string[]]$prefix = @()) {
    $file = Get-Item -LiteralPath $program -ErrorAction SilentlyContinue
    if (!$file -or $file.PSIsContainer -or !$tested.Add($file.FullName)) { return }
    # The empty Windows App Installer redirectors can open the Store when probed.
    if ($file.DirectoryName -eq $storeAliases -and $file.Name -in 'python.exe', 'python3.exe' -and $file.Length -eq 0) { return }

    try {
        # Resolve launchers and shims to the actual interpreter. ASCII output
        # preserves Unicode installation paths across the console code pages.
        $probe = 'import base64, http.server, sys; print(base64.b64encode(sys.executable.encode()).decode() if sys.version_info >= (3, 10) else 0)'
        $reply = @(& $file.FullName @prefix -I -c $probe 2>$null)
        if ($LASTEXITCODE -ne 0 -or $reply.Count -ne 1 -or $reply[0] -eq '0') { return }
        $interpreter = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($reply[0]))
        if (![IO.Path]::IsPathRooted($interpreter) -or ![IO.File]::Exists($interpreter)) { return }
    } catch {
        return
    }

    try {
        $start = [Diagnostics.ProcessStartInfo]::new()
        $start.FileName = $interpreter
        $start.UseShellExecute = $false
        $start.WorkingDirectory = $ExecutionContext.SessionState.Path.CurrentFileSystemLocation.ProviderPath
        $start.Arguments = (@('-I', '-B', '-X', 'utf8') + $serverArgs | ForEach-Object { Quote-WindowsArgument $_ }) -join ' '
        $process = [Diagnostics.Process]::Start($start)
        try { $process.WaitForExit(); $code = $process.ExitCode }
        finally { $process.Dispose() }
    } catch {
        [Console]::Error.WriteLine($_.Exception.Message)
        $code = 1
    }
    if ($code -ne 0) {
        [Console]::Error.WriteLine("启动失败，退出码 $code。请查看上方提示。")
    }
    exit $code
}

Try-Launch (Join-Path $PSScriptRoot 'runtime\python.exe')
if ($env:VIRTUAL_ENV) { Try-Launch (Join-Path $env:VIRTUAL_ENV 'Scripts\python.exe') }
foreach ($name in 'py', 'python', 'python3') {
    foreach ($command in (Get-Command $name -CommandType Application -All -ErrorAction SilentlyContinue)) {
        if ($name -eq 'py') { Try-Launch $command.Source @('-3') }
        else { Try-Launch $command.Source }
    }
}

# Standard Python installers register their executable even if PATH was disabled.
foreach ($key in 'HKCU:\Software\Python\PythonCore', 'HKLM:\Software\Python\PythonCore', 'HKLM:\Software\WOW6432Node\Python\PythonCore') {
    foreach ($version in (Get-ChildItem -LiteralPath $key -ErrorAction SilentlyContinue | Sort-Object PSChildName -Descending)) {
        $install = Get-Item -LiteralPath (Join-Path $version.PSPath 'InstallPath') -ErrorAction SilentlyContinue
        if (!$install) { continue }
        $exe = $install.GetValue('ExecutablePath')
        if ($exe) { Try-Launch $exe }
        $directory = $install.GetValue('')
        if ($directory) { Try-Launch (Join-Path $directory 'python.exe') }
    }
}

[Console]::Error.WriteLine('没有找到可运行配置台的 Python 3.10 或更高版本。')
[Console]::Error.WriteLine('请完整解压发布包，确认 gui\runtime\python.exe 存在，再双击 gui\launch_gui.bat。')
[Console]::Error.WriteLine('使用源码时，请安装 Python 3.10 或更高版本，勾选 Add python.exe to PATH 后重新启动配置台。')
exit 1
