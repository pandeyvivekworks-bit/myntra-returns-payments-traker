param([Parameter(Mandatory=$true)][string]$Repository)
$ErrorActionPreference = 'Stop'
$remote = 'https://github.com/pandeyvivekworks-bit/myntra-returns-payments-traker.git'
function RunGit { & git @args; if ($LASTEXITCODE -ne 0) { throw "Git failed: $args" } }
$source = $PSScriptRoot
if (-not (Test-Path (Join-Path $Repository '.git'))) {
    if ((Test-Path $Repository) -and (Get-ChildItem -Force $Repository | Select-Object -First 1)) { throw 'Destination is not an empty Git repository.' }
    RunGit clone $remote $Repository
}
Push-Location $Repository
try {
    $actual = (& git remote get-url origin).Trim()
    if ($LASTEXITCODE -ne 0 -or $actual -notmatch 'github\.com[:/]pandeyvivekworks-bit/myntra-returns-payments-traker(\.git)?$') { throw "Unexpected remote: $actual" }
    if (& git status --porcelain) { throw 'Repository contains local changes. Commit or stash them first.' }
    $branch = (& git branch --show-current).Trim()
    if (-not $branch) { throw 'Detached HEAD; switch to your deployment branch.' }
    RunGit pull --ff-only origin $branch
    $allow = @('app','tests','docs','.github','Dockerfile','railway.toml','requirements.txt','requirements-dev.txt','.gitignore','.dockerignore','.env.example','README.md','APPLY_RETURNLEDGER_R1.ps1')
    foreach ($item in $allow) {
        $src = Join-Path $source $item
        if (-not (Test-Path $src)) { throw "Package incomplete: $item" }
        if ((Resolve-Path $source).Path -ne (Resolve-Path $Repository).Path) { $dest = Join-Path $Repository $item
            if ((Get-Item $src).PSIsContainer) {
                New-Item -ItemType Directory -Path $dest -Force | Out-Null
                Get-ChildItem -Force $src | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $dest -Recurse -Force }
            } else { Copy-Item -LiteralPath $src -Destination $dest -Force } }
    }
    RunGit add -- @allow
    & git diff --cached --quiet
    if ($LASTEXITCODE -eq 1) { RunGit commit -m 'ReturnLedger R1: reconciliation and SPF tracking pilot' }
    elseif ($LASTEXITCODE -ne 0) { throw 'Unable to inspect staged changes.' }
    RunGit push -u origin $branch
    Write-Host 'ReturnLedger R1 pushed successfully.' -ForegroundColor Green
} finally { Pop-Location }
