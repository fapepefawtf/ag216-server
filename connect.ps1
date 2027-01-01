[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})$')]
    [string]$Server,

    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[a-zA-Z0-9_][a-zA-Z0-9_-]*$')]
    [string]$User,

    [string]$IdentityFile = (Join-Path $HOME '.ssh\ag216_ed25519'),

    [ValidateRange(1, 65535)]
    [int]$LocalWebPort,

    [ValidateRange(1, 65535)]
    [int]$RemoteWebPort = 8000
)

if (-not [System.Net.IPAddress]::TryParse($Server, [ref]$null)) {
    throw 'Укажите действительный IPv4 из приложения Tailscale.'
}
$client = Get-Command ssh.exe -CommandType Application -ErrorAction Stop
$key = Get-Item -LiteralPath $IdentityFile -ErrorAction Stop
if ($key.PSIsContainer -or $key.Extension -eq '.pub') {
    throw 'Выберите файл локального приватного ключа Windows без расширения .pub.'
}
$sshOptions = @(
    '-F', 'none',
    '-p', '8022',
    '-i', $key.FullName,
    '-o', 'IdentitiesOnly=yes',
    '-o', 'PreferredAuthentications=publickey',
    '-o', 'StrictHostKeyChecking=ask',
    '-o', 'HostKeyAlgorithms=ssh-ed25519',
    '-o', 'ConnectTimeout=12',
    '-o', 'ServerAliveInterval=30',
    '-o', 'ServerAliveCountMax=3'
)
if ($PSBoundParameters.ContainsKey('LocalWebPort')) {
    $sshOptions += @(
        '-o', 'ExitOnForwardFailure=yes',
        '-L', ('127.0.0.1:{0}:127.0.0.1:{1}' -f $LocalWebPort, $RemoteWebPort)
    )
    Write-Host ('После входа откройте http://127.0.0.1:{0}/' -f $LocalWebPort)
}
Write-Host 'При первом входе сравните SHA256-отпечаток хоста с экраном приставки.'
& $client.Source @sshOptions "$User@$Server"
exit $LASTEXITCODE
