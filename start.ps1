
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
python -c "from importlib.util import find_spec; raise SystemExit(not all(find_spec(name) for name in ('pymysql', 'cryptography')))"
if ($LASTEXITCODE -ne 0) {
    python -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
python demo.py @args
exit $LASTEXITCODE
