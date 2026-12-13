# Run with PowerShell 7 after building the Windows portable ZIP.
param(
    [Parameter(Mandatory)][ValidatePattern('^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$')][string]$Version,
    [string]$Zip = (Join-Path $PSScriptRoot 'dist/Quanah-Cube-Windows-x64.zip'),
    [string]$PrivateKey = (Join-Path $env:LOCALAPPDATA 'QuanahCubeSigning/release-key.pk8')
)

$ErrorActionPreference = 'Stop'
$config = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'desktop/src-tauri/tauri.conf.json') -Raw | ConvertFrom-Json
if ($Version -ne $config.version) { throw 'Release and application versions do not match.' }
$zipFile = Get-Item -LiteralPath $Zip
if ($zipFile.Name -ne 'Quanah-Cube-Windows-x64.zip') { throw 'Unexpected ZIP filename.' }
$rsa = [Security.Cryptography.RSA]::Create()
try {
    $read = 0
    $rsa.ImportPkcs8PrivateKey([IO.File]::ReadAllBytes($PrivateKey), [ref]$read)
    $public = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'desktop/src-tauri/update-public-key.xml') -Raw
    if ($rsa.ToXmlString($false) -ne $public.Trim()) { throw 'The private key does not match the app public key.' }
    $manifest = @{
        version = $Version
        sha256 = (Get-FileHash -LiteralPath $zipFile.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    } | ConvertTo-Json -Compress
    $bytes = [Text.Encoding]::UTF8.GetBytes($manifest)
    $signature = $rsa.SignData($bytes, [Security.Cryptography.HashAlgorithmName]::SHA256,
                              [Security.Cryptography.RSASignaturePadding]::Pkcs1)
    [IO.File]::WriteAllBytes((Join-Path $zipFile.DirectoryName 'update.json'), $bytes)
    [IO.File]::WriteAllText((Join-Path $zipFile.DirectoryName 'update.json.sig'), [Convert]::ToBase64String($signature))
} finally { $rsa.Dispose() }
