param(
    [Parameter(Mandatory)][ValidateSet('check','prepare','apply')][string]$Mode,
    [Parameter(Mandatory)][string]$CurrentVersion,
    [string]$ExpectedVersion,
    [string]$Package,
    [int]$AppProcessId,
    [string]$ExpectedHash
)

$ErrorActionPreference = 'Stop'
$release = 'https://github.com/awesomejiang/auto-cube/releases'
$archiveName = 'Quanah-Cube-Windows-x64.zip'
$archive = Join-Path $PSScriptRoot $archiveName
$managed = @('Quanah-Cube.exe', 'Quanah-Cube-CLI.exe', 'quanah_cube.py', 'launcher.go',
             'README.txt', 'Go-LICENSE.txt', 'runtime', 'ocr', 'confirmation-templates',
             'potential-templates')

function Get-SignedUpdate {
    $manifestPath = Join-Path $PSScriptRoot 'update.json'
    $signaturePath = Join-Path $PSScriptRoot 'update.json.sig'
    try {
        Invoke-WebRequest -UseBasicParsing -Uri "$release/latest/download/update.json" -OutFile $manifestPath -TimeoutSec 20
    } catch {
        if ($_.Exception.Response -and [int]$_.Exception.Response.StatusCode -eq 404) { return }
        throw
    }
    Invoke-WebRequest -UseBasicParsing -Uri "$release/latest/download/update.json.sig" -OutFile $signaturePath -TimeoutSec 20
    $rsa = New-Object Security.Cryptography.RSACryptoServiceProvider
    try {
        $rsa.PersistKeyInCsp = $false
        $rsa.FromXmlString([IO.File]::ReadAllText((Join-Path $PSScriptRoot 'public-key.xml')))
        $bytes = [IO.File]::ReadAllBytes($manifestPath)
        $signature = [Convert]::FromBase64String([IO.File]::ReadAllText($signaturePath))
        if (!$rsa.VerifyData($bytes, 'SHA256', $signature)) { throw 'Update signature is invalid.' }
        $manifest = [Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json
    } finally { $rsa.Dispose() }
    if ($manifest.version -notmatch '^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$' -or
        $manifest.sha256 -notmatch '^[a-fA-F0-9]{64}$') { throw 'Invalid update manifest.' }
    if ([version]$manifest.version -gt [version]$CurrentVersion) { return $manifest }
}

if ($Mode -ne 'apply') {
    $update = Get-SignedUpdate
    if ($Mode -eq 'check') {
        if ($update) { Write-Output $update.version }
        exit 0
    }
    if (!$update -or $update.version -ne $ExpectedVersion) { throw 'Available update changed. Check again.' }
    Invoke-WebRequest -UseBasicParsing -Uri "$release/download/v$($update.version)/$archiveName" -OutFile $archive -TimeoutSec 180
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $update.sha256) {
        throw 'Update ZIP checksum does not match.'
    }
    $powershell = Join-Path $PSHOME 'powershell.exe'
    $arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Mode apply -CurrentVersion $CurrentVersion -Package `"$Package`" -AppProcessId $AppProcessId -ExpectedHash $($update.sha256)"
    Start-Process -FilePath $powershell -ArgumentList $arguments -WindowStyle Hidden -WorkingDirectory (Split-Path -Parent $PSScriptRoot)
    exit 0
}

$backup = Join-Path $PSScriptRoot 'backup'
$incoming = Join-Path $PSScriptRoot 'Quanah-Cube'
$moved = New-Object 'Collections.Generic.List[string]'
$installed = New-Object 'Collections.Generic.List[string]'
try {
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $ExpectedHash) {
        throw 'Update ZIP changed after download.'
    }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($archive, $PSScriptRoot)
    foreach ($file in @('Quanah-Cube.exe', 'quanah_cube.py', 'runtime/python.exe',
                         'ocr/tesseract.exe', 'ocr/tessdata/eng.traineddata',
                         'potential-templates/rows.json', 'confirmation-templates/confirm1-message.png')) {
        if (!(Test-Path -LiteralPath (Join-Path $incoming $file) -PathType Leaf)) {
            throw "Incomplete update ZIP: $file"
        }
    }
    $app = Get-Process -Id $AppProcessId -ErrorAction SilentlyContinue
    if ($app -and !$app.WaitForExit(30000)) { throw 'Quanah Cube did not exit in time.' }
    $null = New-Item -ItemType Directory -Path $backup
    foreach ($name in $managed) {
        $old = Join-Path $Package $name
        $new = Join-Path $incoming $name
        if (!(Test-Path -LiteralPath $new)) { continue }
        if (Test-Path -LiteralPath $old) {
            Move-Item -LiteralPath $old -Destination (Join-Path $backup $name)
            $moved.Add($name)
        }
        Move-Item -LiteralPath $new -Destination $old
        $installed.Add($name)
    }
    Start-Process -FilePath (Join-Path $Package 'Quanah-Cube.exe') -WorkingDirectory $Package
} catch {
    $message = $_.Exception.Message
    try {
        foreach ($name in $installed) {
            Move-Item -LiteralPath (Join-Path $Package $name) -Destination (Join-Path $incoming $name)
        }
        foreach ($name in $moved) {
            Move-Item -LiteralPath (Join-Path $backup $name) -Destination (Join-Path $Package $name)
        }
    } catch { $message += "`nRestore failed. Backup: $backup`n$($_.Exception.Message)" }
    Add-Type -AssemblyName PresentationFramework
    $null = [Windows.MessageBox]::Show($message, 'Quanah Cube update')
    exit 1
}

$stage = [IO.Path]::GetFullPath($PSScriptRoot)
if ((Split-Path -Leaf $stage) -match '^\.quanah-update-\d+-\d+$' -and
    (Split-Path -Parent $stage) -eq (Split-Path -Parent ([IO.Path]::GetFullPath($Package)))) {
    Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
}
