# Instala de verdade, abre em modo demo, confere a janela e tira uma foto da tela
$ErrorActionPreference = "Stop"
$app = "$env:LOCALAPPDATA\Programs\ar-lg"
Start-Process saida\Instalar-Ar-Condicionado.exe "/VERYSILENT /SUPPRESSMSGBOXES" -Wait
Get-ChildItem $app -Name
$p = Start-Process "$app\python\python.exe" "app.py --demo" -WorkingDirectory $app -PassThru -WindowStyle Hidden -RedirectStandardError erro.txt -RedirectStandardOutput fora.txt
Start-Sleep 20
@'
import ctypes, sys
from ctypes import wintypes
from PIL import ImageGrab
u = ctypes.windll.user32; u.SetProcessDPIAware()
h = u.FindWindowW(None, "Ar-condicionado")
r, a = wintypes.RECT(), wintypes.RECT()
u.GetWindowRect(h, ctypes.byref(r)); u.SystemParametersInfoW(0x30, 0, ctypes.byref(a), 0)
print("janela", h, "visivel", u.IsWindowVisible(h), (r.left, r.top, r.right, r.bottom), "area", (a.right, a.bottom))
ImageGrab.grab().save(sys.argv[1])
sys.exit(0 if h and u.IsWindowVisible(h) else 1)
'@ | Set-Content foto.py
& "$app\python\python.exe" foto.py tela.png; $ok = $LASTEXITCODE
"--- erros do app:"; Get-Content erro.txt
"app vivo: $(!$p.HasExited)"
# segunda abertura tem de sair sozinha
$s = Start-Process "$app\python\pythonw.exe" "app.py --demo" -WorkingDirectory $app -PassThru
"segunda copia saiu: $($s.WaitForExit(10000))"
if (!$s.HasExited -or $p.HasExited -or $ok) { exit 1 }
# credenciais e atualizador no Python embutido
Push-Location $app
& "$app\python\python.exe" -c "import keyring as k; k.set_password('ar-lg-teste','t','x'); assert k.get_password('ar-lg-teste','t')=='x'; k.delete_password('ar-lg-teste','t'); print('credenciais ok')"
if ($LASTEXITCODE) { exit 1 }
& "$app\python\python.exe" -c "import app; a=app.Api(); a.iniciar_windows(True); assert app.inicia_com_windows(); a.iniciar_windows(False); assert not app.inicia_com_windows(); print('iniciar com windows ok')"
if ($LASTEXITCODE) { exit 1 }
& "$app\python\python.exe" -c "import atualizar as u; u.MARCA.write_text('velha'); open('ui.html','a').write('x'); print('atualizou', u.atualizar(), u.MARCA.read_text())"
& "$app\python\python.exe" -c "import app; a=app.Api(); a._ajustes.guardar(tarifa=0.95); assert app.Ajustes()['tarifa']==0.95; a._historico.gravar(app.estimativa.Leitura(2e9,25,22,1,'COOL','AUTO',None)); print('dados guardados', len(a._historico.desde(0)))"
if ($LASTEXITCODE) { exit 1 }
& "$app\python\python.exe" -c "import dados; c=dados.procurar_cidade('Campinas'); print(c, dados.Clima().ler(c).get('agora'))"
Pop-Location
Stop-Process -Id $p.Id -Force
