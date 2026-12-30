$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$config = Join-Path $PSScriptRoot 'studio.local.json'
if (Test-Path -LiteralPath $config) {
    $settings = Get-Content -LiteralPath $config -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($settings.python) {
        $python = $settings.python
        if (![IO.Path]::IsPathRooted($python)) { $python = Join-Path $PSScriptRoot $python }
    }
}
if (!(Test-Path -LiteralPath $python)) { $python = 'python' }
& $python "$PSScriptRoot\studio.py" @args
exit $LASTEXITCODE
