[CmdletBinding()]
param(
    [ValidateSet('Start', 'Stop', 'Status')][string]$Action = 'Start',
    [string]$PgBin = (Join-Path $env:ProgramFiles 'PostgreSQL\16\bin'),
    [ValidateSet('pg-local','pg-gis')][string]$ClusterName = 'pg-local',
    [ValidateRange(1024, 65535)][int]$Port = 55432,
    [ValidateRange(1024, 65535)][int]$FrontendPort = 5173
)
$ErrorActionPreference = 'Stop'
$reipRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$reipData = Join-Path $reipRoot 'data'
$reipCluster = Join-Path $reipData $ClusterName
$reipMarker = Join-Path $reipCluster '.reip-private-cluster'
$reipEnvFile = if ($ClusterName -eq 'pg-gis') { Join-Path $reipData 'gis-runtime\active.env' } else { Join-Path $reipRoot '.env' }
$reipPort = $Port
$reipPgCtl = Join-Path $PgBin 'pg_ctl.exe'
$reipInitDb = Join-Path $PgBin 'initdb.exe'
$reipPsql = Join-Path $PgBin 'psql.exe'

foreach ($reipExecutable in $reipPgCtl, $reipInitDb, $reipPsql) {
    if (-not (Test-Path -LiteralPath $reipExecutable -PathType Leaf)) {
        throw "PostgreSQL binary not found at $reipExecutable"
    }
}
foreach ($reipManagedPath in $reipData, $reipCluster, $reipMarker, $reipEnvFile) {
    $reipItem = Get-Item -LiteralPath $reipManagedPath -Force -ErrorAction SilentlyContinue
    if ($reipItem -and ($reipItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Refusing redirected path $reipManagedPath"
    }
}
$reipInitial = -not (Test-Path -LiteralPath $reipCluster)
if ($reipInitial -and $ClusterName -eq 'pg-gis') {
    throw 'Provision the dedicated GIS cluster before selecting it.'
}
if (-not $reipInitial) {
    if (-not (Test-Path -LiteralPath $reipMarker -PathType Leaf)) {
        throw "Refusing to use an unmarked cluster at $reipCluster"
    }
    if ($Action -eq 'Stop') {
        & $reipPgCtl -D $reipCluster -m fast -w stop
        exit $LASTEXITCODE
    }
    if ($Action -eq 'Start' -and -not (Test-Path -LiteralPath $reipEnvFile -PathType Leaf)) {
        throw 'The .env for this private cluster is missing. Restore it before restarting.'
    }
    & $reipPgCtl -D $reipCluster status
    $reipStatus = $LASTEXITCODE
    if ($Action -eq 'Status' -or $reipStatus -eq 0) { exit $reipStatus }
} elseif ($Action -ne 'Start') {
    Write-Output 'The dedicated REIP cluster has not been created.'
    exit 3
} elseif (Test-Path -LiteralPath $reipEnvFile) {
    throw 'An .env already exists. Preserve it before creating a private cluster.'
}

$reipListener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $reipPort)
try {
    $reipListener.Start()
} catch {
    throw "Loopback port $reipPort is already in use or unavailable."
} finally {
    $reipListener.Stop()
}
[void][IO.Directory]::CreateDirectory($reipData)

if ($reipInitial) {
    $reipOwnerSecret = [Guid]::NewGuid().ToString('N')
    $reipAppSecret = [Guid]::NewGuid().ToString('N')
    $reipPasswordFile = Join-Path $reipData ('init-' + [Guid]::NewGuid().ToString('N') + '.tmp')
    try {
        [IO.File]::WriteAllText($reipPasswordFile, $reipOwnerSecret + [Environment]::NewLine)
        & $reipInitDb -D $reipCluster -U reip_owner -A scram-sha-256 "--pwfile=$reipPasswordFile" --encoding=UTF8 --locale=C --no-instructions
        if ($LASTEXITCODE -ne 0) { throw 'Private PostgreSQL initialization failed.' }
        [IO.File]::WriteAllText($reipMarker, 'REIP dedicated development PostgreSQL cluster')
    } finally {
        Remove-Item -LiteralPath $reipPasswordFile -Force -ErrorAction SilentlyContinue
    }
}

$reipPgLog = Join-Path $reipData $(if ($ClusterName -eq 'pg-gis') { 'postgres-gis.log' } else { 'postgres.log' })
$reipPgOptions = "-h 127.0.0.1 -p $reipPort -c max_connections=24 -c shared_buffers=96MB"
& $reipPgCtl -D $reipCluster -l $reipPgLog -o $reipPgOptions -w start
if ($LASTEXITCODE -ne 0) { throw "Private PostgreSQL did not start. Inspect $reipPgLog" }

if ($reipInitial) {
    $reipPriorPassword = [Environment]::GetEnvironmentVariable('PGPASSWORD', 'Process')
    try {
        $env:PGPASSWORD = $reipOwnerSecret
        @"
CREATE ROLE reip_app LOGIN PASSWORD '$reipAppSecret' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE DATABASE reip OWNER reip_app;
CREATE DATABASE reip_test OWNER reip_app;
"@ | & $reipPsql -X -w -h 127.0.0.1 -p $reipPort -U reip_owner -d postgres -v ON_ERROR_STOP=1
        if ($LASTEXITCODE -ne 0) { throw 'Private REIP database creation failed.' }
        @(
            "REIP_DATABASE_URL=postgresql://reip_app:${reipAppSecret}@127.0.0.1:${reipPort}/reip",
            "REIP_TEST_DATABASE_URL=postgresql://reip_app:${reipAppSecret}@127.0.0.1:${reipPort}/reip_test",
            "REIP_FRONTEND_ORIGINS=http://127.0.0.1:$FrontendPort,http://localhost:$FrontendPort"
        ) | Set-Content -LiteralPath $reipEnvFile -Encoding ASCII
    } finally {
        [Environment]::SetEnvironmentVariable('PGPASSWORD', $reipPriorPassword, 'Process')
    }
}

Write-Output "Dedicated REIP PostgreSQL is ready at 127.0.0.1:$reipPort."
