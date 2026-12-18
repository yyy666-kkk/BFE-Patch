param(
    [Parameter(Mandatory=$true)][string]$FrostyDirectory,
    [string]$PlayerMod
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\..\component_version.ps1')
$editor = (Resolve-Path -LiteralPath $FrostyDirectory).Path
$assetSource = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$fixture = (New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ('bf1-class-fixture-' + [Guid]::NewGuid().ToString('N')))).FullName
$native = (New-Item -ItemType Directory -Path (Join-Path $fixture 'ThirdParty')).FullName
$profiles = (New-Item -ItemType Directory -Path (Join-Path $fixture 'Profiles')).FullName

try {
    $arguments = @()
    if ($PlayerMod) { $arguments += (Resolve-Path -LiteralPath $PlayerMod).Path }
    $managed = @('FrostyCore.dll','FrostyControls.dll','FrostySdk.dll','FrostyHash.dll',
        'Plugins\MeshSetPlugin.dll','Plugins\AtlasTexturePlugin.dll','ThirdParty\Newtonsoft.Json.dll')
    foreach ($name in $managed) { Copy-Item -LiteralPath (Join-Path $editor $name) -Destination $fixture }
    $sdk = Join-Path $editor 'Profiles\BF1SDK.dll'
    Copy-Item -LiteralPath $sdk -Destination $profiles
    Copy-Item -LiteralPath $sdk -Destination (Join-Path $fixture 'EbxClasses.dll')
    Get-ChildItem -LiteralPath (Join-Path $editor 'ThirdParty') -Filter '*.dll' -File |
        Where-Object { $_.Name -match '^(liblz4|libzstd|zlibwapi)' } | Copy-Item -Destination $native
    $references = @($managed | ForEach-Object { '/reference:' + (Join-Path $editor $_) })
    $references += '/reference:' + $sdk
    $references += 'WPF\WindowsBase.dll','WPF\PresentationCore.dll','WPF\PresentationFramework.dll',
        'System.Xaml.dll','System.Windows.Forms.dll','Microsoft.CSharp.dll' | ForEach-Object { '/reference:' + (Join-Path $framework $_) }
    $sources = @(Get-ChildItem -LiteralPath $assetSource -Filter '*.cs' -File | Select-Object -ExpandProperty FullName)
    $executable = Join-Path $fixture 'CheckPlayerClasses.exe'
    $assemblyInfo = New-AssemblyVersionSource
    try {
        & "$framework\csc.exe" /nologo /target:exe /main:BF1EliteDeploy.Deploy /platform:x64 "/out:$executable" @references $assemblyInfo @sources (Join-Path $PSScriptRoot 'PlayerClassFixture.cs')
        if ($LASTEXITCODE -ne 0) { throw "Fixture compiler failed ($LASTEXITCODE)" }
    } finally {
        [IO.File]::Delete($assemblyInfo)
    }
    Push-Location -LiteralPath $fixture
    try {
        & $executable @arguments
        if ($LASTEXITCODE -ne 0) { throw "Player class check failed ($LASTEXITCODE)" }
    } finally { Pop-Location }
} finally {
    $tempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')
    $target = [IO.Path]::GetFullPath($fixture)
    if ([IO.Path]::GetDirectoryName($target) -eq $tempRoot -and [IO.Path]::GetFileName($target) -match '^bf1-class-fixture-[0-9a-f]{32}$') {
        Remove-Item -LiteralPath $target -Recurse -Force
    }
}
