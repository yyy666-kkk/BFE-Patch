# Windows PowerShell 5.1 front end for the same packaged CLI used by unattended callers.
$ErrorActionPreference = 'Stop'

function Start-LogProcess($State, [string[]]$Options) {
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $State.Python
    $info.WorkingDirectory = $State.Root
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = $info.StandardErrorEncoding = [Text.UTF8Encoding]::new($false)
    # ProcessStartInfo.ArgumentList does not exist on .NET Framework. Quote for
    # the Windows argv parser, including trailing backslashes before a closing quote.
    $info.Arguments = (@('-I', '-B', '-X', 'utf8', $State.Script) + $Options | ForEach-Object {
        '"' + (($_ -replace '(\\*)"', '$1$1\"') -replace '(\\+)$', '$1$1') + '"'
    }) -join ' '
    $process = [Diagnostics.Process]::Start($info)
    return [PSCustomObject]@{ Process = $process; Out = $process.StandardOutput.ReadLineAsync()
        Err = $process.StandardError.ReadLineAsync(); LastError = ''; Result = '' }
}

function Read-LogProgress($State, $Job, [bool]$Detect) {
    foreach ($key in @('Out', 'Err')) {
        $stream = if ($key -eq 'Out') { $Job.Process.StandardOutput } else { $Job.Process.StandardError }
        for ($i = 0; $i -lt 64 -and $null -ne $Job.$key -and $Job.$key.IsCompleted; $i++) {
            $line = $Job.$key.GetAwaiter().GetResult()
            if ($null -eq $line) { $Job.$key = $null; break }
            $Job.$key = $stream.ReadLineAsync()
            if (!$line) { continue }
            if ($key -eq 'Err') { $Job.LastError = $line; continue }
            if ($Detect) { $Job.Result = $line; continue }
            $prefix = '诊断包已保存到 '
            if ($line.StartsWith($prefix, [StringComparison]::Ordinal)) {
                $Job.Result = $line.Substring($prefix.Length)
            } else {
                $State.Status.Text = $line
            }
        }
    }
    return ($null -eq $Job.Out -and $null -eq $Job.Err -and $Job.Process.HasExited)
}

function Stop-LogDetection($State) {
    if ($null -ne $State.Detector) {
        try { if (!$State.Detector.Process.HasExited) { $State.Detector.Process.Kill() } }
        catch [InvalidOperationException] {}
        finally { $State.Detector.Process.Dispose(); $State.Detector = $null }
    }
}

function Set-LogBusy($State, [bool]$Busy) {
    foreach ($control in $State.Inputs) { $control.Enabled = !$Busy }
    $State.Progress.Visible = $Busy
}

function New-LogCollectorWindow([string]$Root) {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    [Windows.Forms.Application]::EnableVisualStyles()
    $form = [Windows.Forms.Form]::new()
    $form.Text = 'BF1BOT 日志收集'
    $form.StartPosition = 'CenterScreen'
    $form.AutoScaleMode = 'Font'
    $form.Font = [Drawing.SystemFonts]::MessageBoxFont
    $form.ClientSize = [Drawing.Size]::new(630, 325)
    $form.MinimumSize = [Drawing.Size]::new(520, 350)
    $grid = [Windows.Forms.TableLayoutPanel]::new()
    $grid.Dock = 'Fill'
    $grid.Padding = [Windows.Forms.Padding]::new(16)
    $grid.ColumnCount = 3
    $grid.RowCount = 7
    [void]$grid.ColumnStyles.Add([Windows.Forms.ColumnStyle]::new('AutoSize'))
    [void]$grid.ColumnStyles.Add([Windows.Forms.ColumnStyle]::new('Percent', 100))
    [void]$grid.ColumnStyles.Add([Windows.Forms.ColumnStyle]::new('AutoSize'))
    foreach ($row in 0..6) {
        $style = if ($row -eq 5) { [Windows.Forms.RowStyle]::new('Percent', 100) } else { [Windows.Forms.RowStyle]::new('AutoSize') }
        [void]$grid.RowStyles.Add($style)
    }
    $form.Controls.Add($grid)
    $addLabel = {
        param($text, $row)
        $label = [Windows.Forms.Label]::new()
        $label.AutoSize = $true
        $label.Anchor = 'Left'
        $label.Text = $text
        $grid.Controls.Add($label, 0, $row)
    }
    & $addLabel '收集范围' 0
    $modes = [Windows.Forms.ListBox]::new()
    $modes.Name = 'Mode'
    $modes.Dock = 'Top'
    $modes.Font = $form.Font
    $modes.IntegralHeight = $false
    [void]$modes.Items.Add('完整日志（全部已识别记录）')
    [void]$modes.Items.Add('精简日志（大文件保留首尾）')
    $modes.MinimumSize = [Drawing.Size]::new(0, 2 * $modes.ItemHeight + 8)
    $modes.Height = $modes.MinimumSize.Height
    $modes.SelectedIndex = 0
    $modes.TabIndex = 0
    $grid.Controls.Add($modes, 1, 0)
    $grid.SetColumnSpan($modes, 2)

    $paths = @()
    $browsers = @()
    foreach ($row in 1..2) {
        $label = if ($row -eq 1) { '游戏目录（可留空）' } else { 'ZIP 保存目录' }
        & $addLabel $label $row
        $box = [Windows.Forms.TextBox]::new()
        $box.Name = if ($row -eq 1) { 'GameDirectory' } else { 'OutputDirectory' }
        $box.Dock = 'Fill'
        $box.TabIndex = $row * 2 - 1
        if ($row -eq 2) { $box.Text = $Root }
        $browse = [Windows.Forms.Button]::new()
        $browse.AutoSize = $true
        $browse.Text = '浏览…'
        $browse.TabIndex = $row * 2
        $browse.Tag = $box
        $browse.Add_Click({
            $picker = [Windows.Forms.FolderBrowserDialog]::new()
            try {
                $target = $this.Tag
                $picker.Description = if ($target.Name -eq 'GameDirectory') { '选择游戏根目录' } else { '选择诊断包保存目录' }
                if ([IO.Directory]::Exists($target.Text)) { $picker.SelectedPath = $target.Text }
                if ($picker.ShowDialog($this.FindForm()) -eq 'OK') { $target.Text = $picker.SelectedPath; $target.Modified = $true }
            } finally { $picker.Dispose() }
        })
        $grid.Controls.Add($box, 1, $row)
        $grid.Controls.Add($browse, 2, $row)
        $paths += $box
        $browsers += $browse
    }
    $status = [Windows.Forms.Label]::new()
    $status.Name = 'Status'
    $status.Dock = 'Fill'
    $status.AutoEllipsis = $true
    $status.Height = 35
    $status.TextAlign = 'MiddleLeft'
    $status.Text = '正在查找游戏目录，也可以直接开始收集。'
    $grid.Controls.Add($status, 0, 3)
    $grid.SetColumnSpan($status, 3)
    $progress = [Windows.Forms.ProgressBar]::new()
    $progress.Style = 'Marquee'
    $progress.Dock = 'Top'
    $progress.Height = 8
    $progress.Visible = $false
    $grid.Controls.Add($progress, 0, 4)
    $grid.SetColumnSpan($progress, 3)
    $result = [Windows.Forms.TextBox]::new()
    $result.Name = 'Result'
    $result.Dock = 'Fill'
    $result.Multiline = $true
    $result.ReadOnly = $true
    $result.ScrollBars = 'Vertical'
    $result.TabIndex = 6
    $result.Visible = $false
    $grid.Controls.Add($result, 0, 5)
    $grid.SetColumnSpan($result, 3)
    $buttons = [Windows.Forms.FlowLayoutPanel]::new()
    $buttons.Dock = 'Fill'
    $buttons.FlowDirection = 'RightToLeft'
    $buttons.AutoSize = $true
    $buttons.TabIndex = 5
    $start = [Windows.Forms.Button]::new()
    $start.Name = 'StartCollection'
    $start.Text = '开始收集'
    $start.AutoSize = $true
    $start.TabIndex = 0
    $close = [Windows.Forms.Button]::new()
    $close.Text = '关闭'
    $close.AutoSize = $true
    $close.TabIndex = 1
    $buttons.Controls.Add($close)
    $buttons.Controls.Add($start)
    $grid.Controls.Add($buttons, 0, 6)
    $grid.SetColumnSpan($buttons, 3)
    $form.AcceptButton = $start
    $form.CancelButton = $close
    $timer = [Windows.Forms.Timer]::new()
    $timer.Interval = 100
    $state = [PSCustomObject]@{ Root = $Root; Python = (Join-Path $Root 'gui\runtime\python.exe')
        Script = (Join-Path $Root 'scripts\collect_logs.py'); Mode = $modes; Game = $paths[0]; Output = $paths[1]
        Status = $status; Result = $result; Progress = $progress; Timer = $timer; Detector = $null; Worker = $null
        Inputs = @($modes, $paths[0], $paths[1], $browsers[0], $browsers[1], $start, $close); ExitCode = 0 }
    $form.Tag = $state
    $timer.Add_Tick({
        if ($null -ne $state.Detector -and (Read-LogProgress $state $state.Detector $true)) {
            if (!$state.Game.Modified -and !$state.Game.Text -and [IO.Directory]::Exists($state.Detector.Result)) {
                $state.Game.Text = $state.Detector.Result
            }
            Stop-LogDetection $state
            $state.Status.Text = if ($state.Game.Text) { '已选游戏目录，可开始收集。' } else { '未找到游戏目录。可点“浏览”选择，也可直接收集现有日志。' }
        }
        if ($null -ne $state.Worker -and (Read-LogProgress $state $state.Worker $false)) {
            $completed = $state.Worker
            $state.Worker = $null
            $state.ExitCode = $completed.Process.ExitCode
            $completed.Process.Dispose()
            Set-LogBusy $state $false
            $state.Result.Visible = $true
            if ($state.ExitCode -eq 0 -and [IO.Path]::IsPathRooted($completed.Result)) {
                $state.Status.Text = '诊断包已生成。请将下方 ZIP 和故障发生时间提供给开发者。'
                $state.Result.Text = $completed.Result
            } else {
                $state.ExitCode = 1
                $state.Status.Text = '收集失败。请检查提示和保存目录后重试。'
                $state.Result.Text = if ($completed.LastError) { $completed.LastError } else { '未收到诊断包的保存路径。' }
            }
            $state.Timer.Stop()
        }
    }.GetNewClosure())
    $form.Add_Shown({
        try { $state.Detector = Start-LogProcess $state @('--detect-game'); $state.Timer.Start() }
        catch { $state.Status.Text = '未能自动检测游戏目录。可手工选择或直接收集。' }
        [void]$state.Mode.Focus()
    }.GetNewClosure())
    $start.Add_Click({
        Stop-LogDetection $state
        try {
            $options = if ($state.Mode.SelectedIndex -eq 1) { @('--compact') } else { @('--full') }
            $options = @($options)
            $game = $state.Game.Text.Trim().Trim('"')
            if ($game) { $options += @('--game-dir', $game) }
            $output = $state.Output.Text.Trim().Trim('"')
            if ($output -and ![string]::Equals([IO.Path]::GetFullPath($output).TrimEnd('\'), $state.Root.TrimEnd('\'), [StringComparison]::OrdinalIgnoreCase)) {
                $options += @('--output-dir', $output)
            }
            $state.Worker = Start-LogProcess $state $options
            $state.Result.Visible = $false
            $state.Status.Text = '正在收集本机日志…'
            Set-LogBusy $state $true
            $state.Timer.Start()
        } catch {
            $state.ExitCode = 1
            $state.Status.Text = '无法开始收集。请确认路径及发布包文件完整。'
            $state.Result.Visible = $true
            $state.Result.Text = $_.Exception.Message
        }
    }.GetNewClosure())
    $close.Add_Click({ $this.FindForm().Close() })
    $form.Add_FormClosing({
        param($sender, $eventArgs)
        if ($null -ne $sender.Tag.Worker) {
            $eventArgs.Cancel = $true
            $sender.Tag.Status.Text = '正在写入诊断包。可以最小化窗口，完成后即可关闭。'
            return
        }
        Stop-LogDetection $sender.Tag
        $sender.Tag.Timer.Stop()
    })
    return $form
}

if ($MyInvocation.InvocationName -ne '.') {
    $root = Split-Path -Parent $PSScriptRoot
    $python = Join-Path $root 'gui\runtime\python.exe'
    $script = Join-Path $PSScriptRoot 'collect_logs.py'
    $interactive = [Environment]::UserInteractive -and ![Console]::IsInputRedirected -and ![Console]::IsOutputRedirected
    if (![IO.File]::Exists($python) -or ![IO.File]::Exists($script)) {
        [Console]::Error.WriteLine('缺少随包 Python 或日志收集程序。请完整解压发行包，再运行“一键打包日志.bat”。')
        if ($interactive) { [void](Read-Host '按回车关闭窗口') }
        exit 1
    }
    if ($interactive) {
        $form = $null
        try {
            $form = New-LogCollectorWindow $root
            [void]$form.ShowDialog()
            exit $form.Tag.ExitCode
        } catch {
            [Console]::Error.WriteLine('窗口不可用，将通过控制台收集完整日志。')
        } finally {
            if ($form) { $form.Tag.Timer.Dispose(); $form.Dispose() }
        }
    }
    & $python -I -B -X utf8 $script --full
    $code = $LASTEXITCODE
    if ($interactive) { [void](Read-Host '按回车关闭窗口') }
    exit $code
}
