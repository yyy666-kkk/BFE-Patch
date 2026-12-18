# 编译 proxy/dinput8.dll（MSYS2 ucrt64 gcc）
# 用法（在 proxy/ 目录下）:  powershell -ExecutionPolicy Bypass -File .\build.ps1
param(
    [string]$Gcc = "C:\msys64\ucrt64\bin\gcc.exe",
    [string]$Out = "dinput8.dll"
)
$ErrorActionPreference = "Stop"
if (-not (Test-Path -LiteralPath $Gcc)) {
    $cand = (Get-Command gcc -ErrorAction SilentlyContinue)
    if ($cand) { $Gcc = $cand.Source } else { throw "gcc not found: $Gcc" }
}
$Gcc = (Resolve-Path -LiteralPath $Gcc).Path
$toolDirectory = Split-Path -Parent $Gcc
$objdump = Join-Path $toolDirectory "objdump.exe"
$windres = Join-Path $toolDirectory "windres.exe"
foreach ($tool in @($objdump, $windres)) {
    if (-not (Test-Path -LiteralPath $tool)) { throw "Binutils tool not found: $tool" }
}
. (Join-Path $PSScriptRoot '..\tools\component_version.ps1')
$info = Get-ComponentBuildInfo
$tempDir = [IO.Directory]::CreateDirectory((Join-Path ([IO.Path]::GetTempPath()) ("bf1-proxy-" + [Guid]::NewGuid().ToString('N')))).FullName
$header = Join-Path $tempDir 'bf1bot_build.h'
$resource = Join-Path $tempDir 'version.o'
$compilerPath = $env:PATH
Push-Location -LiteralPath $PSScriptRoot
try {
    $env:PATH = "$toolDirectory;$compilerPath"
    $defines = @"
#define BF1BOT_PATCH_REV $($info.revision)
#define BF1BOT_GIT_COMMIT "$($info.git_commit)"
#define BF1BOT_PRODUCT_VERSION "$($info.version)"
#define BF1BOT_FILE_VERSION $($info.windows_version.Replace('.', ','))
#define BF1BOT_FILE_VERSION_TEXT "$($info.windows_version)"
#define BF1BOT_BUILD_COMMENT "git=$($info.git_commit) revision=$($info.revision)"
"@
    [IO.File]::WriteAllText($header, $defines, [Text.Encoding]::ASCII)
    & $windres -I $tempDir -i version.rc -O coff -o $resource
    if ($LASTEXITCODE -ne 0) { throw "windres exited with $LASTEXITCODE" }
    & $Gcc -O2 -Wall -Wextra -Wno-cast-function-type -shared -static -static-libgcc '-mcrtdll=ucrtbase' -include $header -o $Out proxy.c repair.S dinput8.def $resource
    if ($LASTEXITCODE -ne 0) { throw "gcc exited with $LASTEXITCODE" }

    $pe = & $objdump -p $Out
    if ($LASTEXITCODE -ne 0) { throw "objdump exited with $LASTEXITCODE" }

    $deps = @($pe | Select-String 'DLL Name:\s*(\S+)$' | ForEach-Object { $_.Matches[0].Groups[1].Value })
    $expectedDeps = 'KERNEL32.dll', 'ucrtbase.dll'
    if ($deps.Count -ne 2 -or (Compare-Object @($deps | Sort-Object) @($expectedDeps | Sort-Object))) {
        throw "Unexpected imports: $($deps -join ', ')"
    }

    $expectedExports = @(
        @{ Ord = 1; Name = 'DirectInput8Create' },
        @{ Ord = 2; Name = 'DllCanUnloadNow' },
        @{ Ord = 3; Name = 'DllGetClassObject' },
        @{ Ord = 4; Name = 'DllRegisterServer' },
        @{ Ord = 5; Name = 'DllUnregisterServer' },
        @{ Ord = 6; Name = 'GetdfDIJoystick' }
    )
    $peText = $pe -join "`n"
    foreach ($exp in $expectedExports) {
        $pat = "(?m)\+base\[\s*$($exp.Ord)\]\s+\d+\s+$([regex]::Escape($exp.Name))\r?$"
        if ($peText -notmatch $pat) {
            throw "Export mismatch or missing: @$($exp.Ord) $($exp.Name)"
        }
    }

    $outPath = (Resolve-Path -LiteralPath $Out).Path
    $outSize = (Get-Item -LiteralPath $outPath).Length
    Write-Host "built $outPath ($outSize bytes)"
    foreach ($dll in $deps) { Write-Host "DLL Name: $dll" }
} finally {
    Pop-Location
    $env:PATH = $compilerPath
    [IO.File]::Delete($header)
    [IO.File]::Delete($resource)
    [IO.Directory]::Delete($tempDir)
}
