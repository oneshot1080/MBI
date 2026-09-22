param(
  [Parameter(Mandatory = $true)][string]$Snapshot,
  [switch]$Replace
)
$root = Split-Path -Parent $PSCommandPath
$arguments = @("-m", "scripts.setup_local_snapshot", "--snapshot", $Snapshot)
if ($Replace) { $arguments += "--replace" }
Push-Location $root
try { uv run python @arguments } finally { Pop-Location }
