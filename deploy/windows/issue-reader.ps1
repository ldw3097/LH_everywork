param([Parameter(Mandatory=$true)][ValidatePattern('^[a-zA-Z0-9._-]{1,64}$')][string]$UserId,
    [ValidateSet('reader','editor','reviewer')][string]$Role='reader')
$ErrorActionPreference = 'Stop'
$file = Join-Path $PSScriptRoot 'readers.tsv'
if (Test-Path -LiteralPath $file) {
    foreach ($entry in (Get-Content -LiteralPath $file)) {
        if ($entry.Split("`t")[0] -eq $UserId) { throw 'Account exists.' }
    }
}
$bytes = New-Object byte[] 32
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
$sha = [Security.Cryptography.SHA256]::Create()
try {
    $rng.GetBytes($bytes)
    $secret = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_')
    $pair = [Text.Encoding]::ASCII.GetBytes("${UserId}:$secret")
    $digest = [BitConverter]::ToString($sha.ComputeHash($pair)).Replace('-','').ToLowerInvariant()
    [IO.File]::AppendAllText($file, "$UserId`t$digest`t$Role`n", [Text.Encoding]::ASCII)
    Write-Output $secret
} finally {
    $rng.Dispose()
    $sha.Dispose()
}
