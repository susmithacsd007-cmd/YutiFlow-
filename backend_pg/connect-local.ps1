# Run from the YuktiFlow workspace root in PowerShell.
param([switch]$InitializeSynthetic)
$ErrorActionPreference = 'Stop'
$toolDir = 'C:\Program Files\PostgreSQL\16\bin'
$psql = Join-Path $toolDir 'psql.exe'
$pgDump = Join-Path $toolDir 'pg_dump.exe'
$pgRestore = Join-Path $toolDir 'pg_restore.exe'
foreach ($tool in @($psql, $pgDump, $pgRestore)) {
    if (-not (Test-Path -LiteralPath $tool)) { throw "PostgreSQL client tool missing: $tool" }
}

$port = Read-Host 'PostgreSQL port (Enter for 5432)'
if (-not $port) { $port = '5432' }
if ($port -notmatch '^[0-9]{1,5}$' -or [int]$port -lt 1 -or [int]$port -gt 65535) {
    throw 'Enter a valid port number.'
}
$database = Read-Host 'Database name (Enter for yuktiflow)'
if (-not $database) { $database = 'yuktiflow' }
$role = Read-Host 'Database user (Enter for postgres)'
if (-not $role) { $role = 'postgres' }
if ($database -notmatch '^[A-Za-z0-9_][A-Za-z0-9_.-]*$' -or $role -notmatch '^[A-Za-z0-9_][A-Za-z0-9_.-]*$') {
    throw 'Enter plain database and user names for this local setup.'
}
$secret = Read-Host 'PostgreSQL password (hidden)' -AsSecureString
$credential = [pscredential]::new($role, $secret)
$priorPassword = $env:PGPASSWORD
$priorUrl = $env:DATABASE_URL
$priorTimeout = $env:PGCONNECT_TIMEOUT
try {
    $env:PGPASSWORD = $credential.GetNetworkCredential().Password
    $env:PGCONNECT_TIMEOUT = '5'
    $connection = @('-h', '127.0.0.1', '-p', $port, '-U', $role, '-d', $database, '-w')
    $version = & $psql @connection -X -P pager=off -At -v ON_ERROR_STOP=1 -c 'SELECT version();'
    if ($LASTEXITCODE -ne 0) { throw 'Login failed. Check the port, database name, user and password.' }
    Write-Host $version
    if ($version -notmatch '^PostgreSQL 16\.') {
        throw 'This port is not running PostgreSQL 16. Enter the PostgreSQL 16 port when retrying.'
    }

    $backupFolder = Join-Path $env:LOCALAPPDATA 'YuktiFlow\PostgreSQL-backups'
    New-Item -ItemType Directory -Path $backupFolder -Force | Out-Null
    $label = 'yuktiflow-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8)
    $backup = Join-Path $backupFolder "$label.dump"
    $schema = Join-Path $backupFolder "$label-schema.sql"
    & $pgDump @connection --format=custom --file $backup
    if ($LASTEXITCODE -ne 0) { throw 'Backup failed. Resolve the error before making any changes.' }
    & $pgRestore --list $backup | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Backup archive could not be read.' }
    & $pgRestore --schema-only --no-owner --no-privileges --file $schema $backup
    if ($LASTEXITCODE -ne 0) { throw 'Could not export the schema from the backup.' }
    Write-Host "Backup: $backup"
    Write-Host "Schema export: $schema"

    if ($InitializeSynthetic) {
        if ($database -ne 'yuktiflow') { throw 'This setup targets the fresh local yuktiflow database.' }
        $installed = & $psql @connection -X -P pager=off -At -v ON_ERROR_STOP=1 -c "SELECT to_regclass('public.shgs') IS NOT NULL;"
        if ($LASTEXITCODE -ne 0) { throw 'Could not inspect the database.' }
        if ($installed -eq 't') {
            $verified = & $psql @connection -X -P pager=off -At -v ON_ERROR_STOP=1 -c "SELECT count(*) = 2 AND bool_and(registration_no IS NOT NULL AND registration_no IN ('SYNTHETIC-DEMO-V1','SYNTHETIC-ISOLATION-V1')) FROM shgs;"
            if ($LASTEXITCODE -ne 0 -or $verified -ne 't') { throw 'Existing database does not match the synthetic seed. Initialization stopped.' }
            & $psql @connection -X -P pager=off -v ON_ERROR_STOP=1 -c 'UPDATE users SET archived_at=NULL,password_hash=$demo$stage07-pbkdf2$b6702a9e33a4a0c1a59f05d522a44916$b8fc73e8b9a002f8be97061db2f22b5a4e9cc259e48c80e6da1abcaaf2705149$demo$ WHERE email=$demo$coordinator@synthetic.invalid$demo$ AND password_hash=$demo$disabled-fixture$demo$ AND shg_id IN (SELECT id FROM shgs WHERE registration_no=$demo$SYNTHETIC-DEMO-V1$demo$);'
            if ($LASTEXITCODE -ne 0) { throw 'Could not enable the synthetic coordinator.' }
        } else {
        $guard = @'
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname NOT IN ('public','information_schema') AND nspname !~ '^pg_')
     OR EXISTS (SELECT 1 FROM pg_class WHERE relnamespace = 'public'::regnamespace)
     OR EXISTS (SELECT 1 FROM pg_proc WHERE pronamespace = 'public'::regnamespace) THEN
    RAISE EXCEPTION 'Initialization requires an empty database';
  END IF;
END $$;
'@
        $files = @('postgres-v3.1-baseline.sql', '001-product-variants-order-items.sql',
            '002-disruption-tenancy-member-links.sql', 'seed-postgres-demo.sql')
        $sql = foreach ($file in $files) {
            (Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot "..\$file")) -replace '(?m)^(BEGIN|COMMIT);\s*$', ''
        }
        $previousEncoding = $OutputEncoding
        try {
            $OutputEncoding = [Text.UTF8Encoding]::new($false)
            (@('BEGIN;', "SET LOCAL yuktiflow.synthetic_seed = 'on';", $guard) + $sql + @('COMMIT;')) -join "`n" |
                & $psql @connection -X -P pager=off -q -v ON_ERROR_STOP=1
            if ($LASTEXITCODE -ne 0) { throw 'Synthetic initialization failed and was rolled back.' }
        } finally {
            $OutputEncoding = $previousEncoding
        }
        }
        & $psql @connection -X -P pager=off -v ON_ERROR_STOP=1 -c "SELECT (SELECT count(*) FROM shgs) AS synthetic_shgs, (SELECT count(*) FROM members) AS members, (SELECT count(*) FROM orders) AS orders;"
        if ($LASTEXITCODE -ne 0) { throw 'Verification query failed.' }
    }

    $nameEncoded = [uri]::EscapeDataString($database)
    $roleEncoded = [uri]::EscapeDataString($role)
    $passwordEncoded = [uri]::EscapeDataString($env:PGPASSWORD)
    $env:DATABASE_URL = "postgresql+psycopg://${roleEncoded}:${passwordEncoded}@127.0.0.1:${port}/${nameEncoded}"
    $env:PGPASSWORD = $priorPassword
    $passwordEncoded = $null
    $credential = $null
    $secret.Dispose()
    Write-Host 'Starting the backend. Check http://127.0.0.1:8001/ready in your browser.'
    $localPackages = Join-Path $PSScriptRoot '..\.yukti-python'
    $priorPythonPath = $env:PYTHONPATH
    if (Test-Path $localPackages) { $env:PYTHONPATH = "$localPackages;$priorPythonPath" }
    python -B -m uvicorn backend_pg.main:app --host 127.0.0.1 --port 8001
    if ($LASTEXITCODE -ne 0) { throw 'FastAPI startup failed. Check the output above.' }
} finally {
    $env:PGPASSWORD = $priorPassword
    $env:DATABASE_URL = $priorUrl
    $env:PGCONNECT_TIMEOUT = $priorTimeout
    if (Test-Path variable:priorPythonPath) { $env:PYTHONPATH = $priorPythonPath }
    $passwordEncoded = $null
    $credential = $null
    if ($secret) { $secret.Dispose() }
}
