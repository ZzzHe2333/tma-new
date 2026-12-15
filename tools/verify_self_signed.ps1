param([string]$Executable, [string]$Certificate)
$ErrorActionPreference = 'Stop'
$expected = [Security.Cryptography.X509Certificates.X509Certificate2]::new($Certificate)
$signature = Get-AuthenticodeSignature -LiteralPath $Executable
$actual = $signature.SignerCertificate
if (-not $actual -or $actual.Thumbprint -ne $expected.Thumbprint -or
    $actual.Issuer -ne $actual.Subject -or $actual.NotAfter -lt (Get-Date) -or
    $actual.NotBefore -gt (Get-Date)) { throw 'Missing or mismatched test signer.' }
Add-Type -Path (Join-Path $PSScriptRoot 'WinTrustProbe.cs')
$result = [ZzzHe.Release.WinTrustProbe]::Verify($Executable).ToString('X8')
if ($result -notin @('00000000','800B0109')) { throw "Invalid Authenticode signature ($result)" }
Write-Host "Embedded signature verified. Windows trust result $result"
