# Junta o app + Python + bibliotecas em "pacote" e gera o instalador .exe
$ErrorActionPreference = "Stop"; $PSNativeCommandUseErrorActionPreference = $true
$versao = "3.13.9"
$raiz = Split-Path $PSScriptRoot; Set-Location $raiz
Remove-Item pacote -Recurse -Force -ErrorAction Ignore
New-Item pacote -ItemType Directory | Out-Null
Copy-Item *.py, ui.html, requirements.txt pacote
(git rev-parse HEAD) | Set-Content pacote/.versao -NoNewline

Invoke-WebRequest "https://www.python.org/ftp/python/$versao/python-$versao-embed-amd64.zip" -OutFile py.zip
Expand-Archive py.zip pacote/python
# caminhos onde este Python procura módulos (".." é a pasta do app)
"python313.zip`n.`nLib\site-packages`n..`nimport site" | Set-Content pacote/python/python313._pth
python -m pip install --no-compile --only-binary :all: --python-version 3.13 --platform win_amd64 `
  --target pacote/python/Lib/site-packages -r requirements.txt pip

Push-Location pacote
./python/python.exe -B -c "import app; app.icone(256).save('ar.ico', sizes=[(n,n) for n in (16,24,32,48,64,128,256)])"
Pop-Location
$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (!(Test-Path $iscc)) { choco install innosetup -y --no-progress }
& $iscc /Q instalador\ar.iss
Get-Item saida\*.exe
