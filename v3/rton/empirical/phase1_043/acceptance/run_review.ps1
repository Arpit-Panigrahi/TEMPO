param([switch]$BenchmarksOnly)
$ErrorActionPreference = 'Stop'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$p = 'v3/rton/empirical/phase1_043'
$id = [Guid]::NewGuid().ToString('N')
$review = "$p/acceptance/replay_$id"
New-Item -ItemType Directory -Path $review | Out-Null
$prefix = 'v3.rton.empirical.phase1_043.acceptance'
$codes = [ordered]@{}
function Invoke-Evidence([string]$Name, [string[]]$Arguments) {
    $ErrorActionPreference = 'Continue'
    & python -B @Arguments *> "$review/$Name.log"
    $codes[$Name] = $LASTEXITCODE
    $LASTEXITCODE | Set-Content "$review/$Name.exit"
}
Invoke-Evidence preservation_pre @('-m', "$prefix.preservation_review", $review, 'pre')
if ($codes['preservation_pre'] -ne 0) { throw 'Preservation preflight failed' }
Invoke-Evidence benchmark @('-m', "$prefix.benchmark_review")
$bench = (Get-Content "$review/benchmark.log" -TotalCount 1).Split(' ')[0]
if (Test-Path -LiteralPath "$bench/scratch.json") {
    Invoke-Evidence semantic @('-m', "$prefix.semantic_review", $bench)
}
if (!$BenchmarksOnly) {
    $a = @("$p/runtime/test_batch_043.py", "$p/runtime/test_windows_043.py", "$p/acceptance/test_review_043.py")
    $b = @("$p/coverage/test_runtime_043.py", "$p/coverage/test_ledger_043.py", "$p/coverage/test_oracle_042.py")
    $pytest = @('-m', 'pytest', '-p', 'no:cacheprovider')
    Invoke-Evidence collection ($pytest + @('--collect-only', '-q') + $a + $b)
    Invoke-Evidence targeted ($pytest + @("--basetemp=$p/runtime/_worker_scratch/r13c_tests_$id", '-vv') + $a)
    Invoke-Evidence untraced_b ($pytest + @("--basetemp=$review/pytest_b", '-vv') + $b)
}
Invoke-Evidence sealed_review @('-m', "$prefix.sealed_review", $review)
Invoke-Evidence preservation_post @('-m', "$prefix.preservation_review", $review, 'post')
Write-Output $review
$codes | ConvertTo-Json
if ($codes.Values -contains 1 -or @($codes.Values | Where-Object { $_ -ne 0 }).Count) { exit 1 }
