$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$demoRoot = Join-Path $repoRoot 'browser-demo'
$demoData = Join-Path $demoRoot 'data'
$demoAssets = Join-Path $demoRoot 'assets'

New-Item -ItemType Directory -Force -Path $demoData, $demoAssets | Out-Null
Copy-Item -LiteralPath (Join-Path $repoRoot 'data/scenarios/night_watch.json') -Destination (Join-Path $demoData 'night_watch.json') -Force
Copy-Item -LiteralPath (Join-Path $repoRoot 'data/config/rules.json') -Destination (Join-Path $demoData 'rules.json') -Force
Copy-Item -LiteralPath (Join-Path $repoRoot 'data/config/site_map.json') -Destination (Join-Path $demoData 'site_map.json') -Force
Copy-Item -LiteralPath (Join-Path $repoRoot 'src/drone_security/static/style.css') -Destination (Join-Path $demoRoot 'style.css') -Force
Copy-Item -LiteralPath (Join-Path $repoRoot 'src/drone_security/static/favicon.svg') -Destination (Join-Path $demoAssets 'favicon.svg') -Force

Write-Output 'Browser demo source snapshots and shared UI assets are synchronized.'
