param([string]$Source = "D:\MTI")
$root = Split-Path -Parent $PSCommandPath
Push-Location $root
try { uv run python scripts/update_local_source.py --source $Source --destination $root } finally { Pop-Location }
