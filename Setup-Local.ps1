param(
  [Parameter(Mandatory = $true)][string]$Snapshot,
  [string]$SessionFile,
  [switch]$Replace
)
$root = Split-Path -Parent $PSCommandPath
$arguments = @("-m", "scripts.setup_local_snapshot", "--snapshot", $Snapshot)
if ($Replace) { $arguments += "--replace" }
if ($SessionFile) { $arguments += @("--shared-session", $SessionFile) }
Push-Location $root
try { uv run python @arguments } finally { Pop-Location }
