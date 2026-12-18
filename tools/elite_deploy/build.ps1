param(
    [Parameter(Mandatory=$true)][string]$FrostyDirectory,
    [Parameter(Mandatory=$true)][string]$OutputDirectory
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\component_version.ps1')
$editor = (Resolve-Path -LiteralPath $FrostyDirectory).Path
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$refs = @(
    "$editor\FrostyCore.dll", "$editor\FrostySdk.dll", "$editor\FrostyControls.dll",
    "$editor\Profiles\BF1SDK.dll", "$editor\FrostyHash.dll", "$framework\WPF\WindowsBase.dll",
    "$editor\Plugins\MeshSetPlugin.dll", "$editor\Plugins\AtlasTexturePlugin.dll",
    "$framework\WPF\PresentationCore.dll", "$framework\WPF\PresentationFramework.dll",
    "$framework\System.Xaml.dll", "$framework\System.Windows.Forms.dll", "$framework\Microsoft.CSharp.dll"
) | ForEach-Object { '/reference:' + (Resolve-Path -LiteralPath $_).Path }
$folder = [IO.Directory]::CreateDirectory($OutputDirectory).FullName
$output = Join-Path $folder 'BF1EliteDeploy.dll'
$sources = Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs' -File | Sort-Object Name | Select-Object -ExpandProperty FullName
$assemblyInfo = New-AssemblyVersionSource
try {
    & "$framework\csc.exe" /nologo /target:library /platform:x64 "/out:$output" @refs $assemblyInfo @sources
    if ($LASTEXITCODE -ne 0) { throw "C# compiler failed ($LASTEXITCODE)" }
    $helper = Join-Path $folder 'BF1ElitePrepare.exe'
    & "$framework\csc.exe" /nologo /target:exe /platform:x64 "/out:$helper" "/reference:$output" @refs $assemblyInfo (Join-Path $PSScriptRoot 'prepare\Program.cs')
    if ($LASTEXITCODE -ne 0) { throw "C# helper compiler failed ($LASTEXITCODE)" }
} finally {
    [IO.File]::Delete($assemblyInfo)
}
Get-Item -LiteralPath $output, $helper
