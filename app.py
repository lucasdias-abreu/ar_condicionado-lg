"""Controle do ar-condicionado LG na bandeja do Windows."""
import sys

# Precisa vir antes dos outros imports: assim uma versão com defeito ainda consegue se atualizar.
if __name__ == "__main__":
    from instancia import ja_aberto

    if ja_aberto():
        sys.exit()

if __name__ == "__main__" and not {"--demo", "--atualizado"} & set(sys.argv):
    from atualizar import atualizar, reabrir

    if atualizar():
        reabrir()
        sys.exit()

import threading
import uuid
from datetime import date, timedelta
from pathlib import Path

import keyring
import pystray
import webview
from PIL import Image, ImageDraw

from instancia import ouvir
from lg import LG, ErroLG, Simulado

PASTA = Path(__file__).resolve().parent
DEMO = "--demo" in sys.argv
SERVICO = "ar-lg"
CHAVE_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
LARGURA, ALTURA = 320, 440

DIAS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]

# Interruptores de "Outras funções": só aparecem os que o aparelho aceitar.
EXTRAS = [
    ("windDirection", "rotateUpDown", "Oscilar na vertical"),
    ("windDirection", "rotateLeftRight", "Oscilar na horizontal"),
    ("powerSave", "powerSaveEnabled", "Economia de energia"),
    ("display", "light", "Luz do visor"),
]


def client_id():
    cid = keyring.get_password(SERVICO, "client_id")
    if not cid:
        cid = str(uuid.uuid4())
        keyring.set_password(SERVICO, "client_id", cid)
    return cid


def ler_faixa(perfil, modo):
    """Descobre qual campo de temperatura aceita escrita e quais os limites."""
    prop = perfil.get("property", {})
    blocos = prop.get("temperatureInUnits") or [prop.get("temperature", {})]
    bloco = next((b for b in blocos if b.get("unit", "C") == "C"), {})
    nomes = ["targetTemperature"]
    if modo in ("COOL", "HEAT", "AUTO"):
        nomes.append(f"{modo.lower()}TargetTemperature")
    for nome in nomes:
        item = bloco.get(nome, {})
        if isinstance(item, dict) and "w" in item.get("mode", []):
            f = item.get("value", {}).get("w", {})
            return nome, f.get("min", 18), f.get("max", 30), f.get("step", 1)
    return None, 18, 30, 1


def opcoes(perfil, recurso, campo):
    item = perfil.get("property", {}).get(recurso, {}).get(campo, {})
    return item.get("value", {}).get("w", []) if isinstance(item, dict) else []


def valores_extra(perfil, recurso, campo):
    """(valor ligado, valor desligado) ou None se o aparelho não aceitar o comando."""
    item = perfil.get("property", {}).get(recurso, {}).get(campo, {})
    if not isinstance(item, dict) or "w" not in item.get("mode", []):
        return None
    if item.get("type") == "boolean":
        return True, False
    return ("ON", "OFF") if {"ON", "OFF"} <= set(opcoes(perfil, recurso, campo)) else None


def aplicar(estado, acao):
    """Aplica o comando sobre o estado lido: a nuvem da LG pode demorar a refletir."""
    for recurso, valores in acao.items():
        if recurso == "temperatureInUnits":
            for bloco in estado.get(recurso, []):
                if bloco.get("unit") == valores["unit"]:
                    bloco.update(valores)
        else:
            estado.setdefault(recurso, {}).update(valores)


class Api:
    """Funções que a tela (ui.html) chama. Atributos com _ não são expostos."""

    def __init__(self):
        self._lg = None
        self._did = None
        self._perfil = None
        self._trava = threading.Lock()

    def _conectar(self):
        if self._lg is None:
            if DEMO:
                self._lg = Simulado()
            else:
                token = keyring.get_password(SERVICO, "token")
                if not token:
                    return False
                self._lg = LG(token, client_id())
        if self._did is None:
            aparelhos = self._lg.aparelhos()
            if not aparelhos:
                raise ErroLG("Nenhum ar-condicionado encontrado nesta conta.")
            did = aparelhos[0]["id"]
            self._nome = aparelhos[0]["nome"]
            self._perfil = self._lg.perfil(did)
            self._did = did
        return True

    def _tela(self, acao=None):
        e = self._lg.estado(self._did)
        aplicar(e, acao or {})
        temps = e.get("temperatureInUnits") or [e.get("temperature", {})]
        t = next((x for x in temps if x.get("unit", "C") == "C"), {})
        modo = e.get("airConJobMode", {}).get("currentJobMode")
        campo_vento = "windStrengthDetail" if opcoes(self._perfil, "airFlow", "windStrengthDetail") else "windStrength"
        nome_temp, minimo, maximo, passo = ler_faixa(self._perfil, modo)
        return {
            "nome": self._nome,
            "ligado": e.get("operation", {}).get("airConOperationMode") == "POWER_ON",
            "ambiente": t.get("currentTemperature"),
            "alvo": t.get(nome_temp or "targetTemperature", t.get("targetTemperature")),
            "min": minimo, "max": maximo, "passo": passo, "podeTemp": nome_temp is not None,
            "modo": modo,
            "modos": opcoes(self._perfil, "airConJobMode", "currentJobMode"),
            "vento": e.get("airFlow", {}).get(campo_vento),
            "ventos": opcoes(self._perfil, "airFlow", campo_vento),
            "campoVento": campo_vento,
            "campoTemp": nome_temp,
            "extras": [
                {"id": i, "nome": nome, "on": e.get(rec, {}).get(campo) == valores[0]}
                for i, (rec, campo, nome) in enumerate(EXTRAS)
                if (valores := valores_extra(self._perfil, rec, campo))
            ],
            "iniciar": inicia_com_windows(),
        }

    def _responder(self, acao=None):
        with self._trava:
            try:
                if not self._conectar():
                    return {"precisaToken": True}
                if acao:
                    self._lg.controlar(self._did, acao)
                return self._tela(acao)
            except ErroLG as erro:
                return {"erro": str(erro), "temToken": not DEMO}

    def estado(self):
        return self._responder()

    def consumo(self):
        """Consumo em kWh: mês atual, mês passado e últimos 7 dias."""
        try:
            with self._trava:
                if not self._conectar():
                    return {"erro": "Conecte o app primeiro."}
                lg, did = self._lg, self._did
            perfil = lg.perfil_energia(did) or {}
            if "energyUsage" not in perfil.get("result", {}).get("property", []):
                return {"erro": "A LG não informa o consumo deste modelo."}

            def ler(periodo, inicio, fim):
                dados = (lg.uso_energia(did, periodo, inicio, fim) or {}).get("result", {})
                return {str(x.get("usedDate")): x["energyUsage"] / 1000  # a LG manda em Wh
                        for x in dados.get("dataList", []) if x.get("energyUsage") is not None}

            hoje = date.today()
            passado = hoje.replace(day=1) - timedelta(days=1)
            semana = [hoje - timedelta(days=n) for n in range(6, -1, -1)]
            meses = ler("MONTHLY", f"{passado:%Y%m}", f"{hoje:%Y%m}")
            dias = ler("DAILY", f"{semana[0]:%Y%m%d}", f"{hoje:%Y%m%d}")
            return {
                "mes": meses.get(f"{hoje:%Y%m}"),
                "passado": meses.get(f"{passado:%Y%m}"),
                "dias": [{"dia": "Hoje" if d == hoje else DIAS[d.weekday()], "data": f"{d:%d/%m}",
                          "kwh": dias.get(f"{d:%Y%m%d}")} for d in semana],
            }
        except ErroLG as erro:
            return {"erro": f"Não deu para ler o consumo. {erro}"}

    def salvar_token(self, token):
        keyring.set_password(SERVICO, "token", token.strip())
        self._lg = self._did = None
        return self._responder()

    def trocar_token(self):
        try:
            keyring.delete_password(SERVICO, "token")
        except keyring.errors.PasswordDeleteError:
            pass
        self._lg = self._did = None
        return {"precisaToken": True}

    def energia(self, ligar):
        return self._responder({"operation": {"airConOperationMode": "POWER_ON" if ligar else "POWER_OFF"}})

    def modo(self, valor):
        return self._responder({"airConJobMode": {"currentJobMode": valor}})

    def vento(self, campo, valor):
        return self._responder({"airFlow": {campo: valor}})

    def temperatura(self, campo, valor):
        return self._responder({"temperatureInUnits": {campo: valor, "unit": "C"}})

    def extra(self, indice, ligar):
        recurso, campo, _ = EXTRAS[indice]
        ligado, desligado = valores_extra(self._perfil, recurso, campo)
        return self._responder({recurso: {campo: ligado if ligar else desligado}})

    def iniciar_windows(self, ligar):
        if sys.platform != "win32":
            return False
        import winreg

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, CHAVE_RUN, 0, winreg.KEY_SET_VALUE) as k:
            if ligar:
                pyw = Path(sys.executable).with_name("pythonw.exe")
                winreg.SetValueEx(k, SERVICO, 0, winreg.REG_SZ, f'"{pyw}" "{PASTA / "app.py"}" --oculto')
            else:
                try:
                    winreg.DeleteValue(k, SERVICO)
                except FileNotFoundError:
                    pass
        return ligar


def inicia_com_windows():
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHAVE_RUN) as k:
            winreg.QueryValueEx(k, SERVICO)
        return True
    except FileNotFoundError:
        return False


def icone(tamanho=64):
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((8, 8, 248, 248), fill=(47, 123, 246))
    for a, b in (((128, 48), (128, 208)), ((59, 88), (197, 168)), ((59, 168), (197, 88))):
        d.line((a, b), fill="white", width=20)
    return img.resize((tamanho, tamanho), Image.LANCZOS)


def posicionar(janela, altura, canto):
    """Ajusta a altura mantendo a base; se canto=True, encosta perto do relógio."""
    if sys.platform != "win32":
        janela.resize(LARGURA, altura)
        return
    import ctypes
    from ctypes import wintypes

    u = ctypes.windll.user32
    hwnd = wintypes.HWND(janela.native.Handle.ToInt64())
    escala = u.GetDpiForWindow(hwnd) / 96
    area, atual = wintypes.RECT(), wintypes.RECT()
    u.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)  # tela sem a barra de tarefas
    u.GetWindowRect(hwnd, ctypes.byref(atual))
    margem = int(12 * escala)
    larg = int(LARGURA * escala)
    alt = min(int(altura * escala), area.bottom - area.top - 2 * margem)
    if canto:
        x, base = area.right - larg - margem, area.bottom - margem
    else:
        x, base = atual.left, atual.bottom
    y = max(base - alt, area.top + margem) if canto or base > area.top else atual.top
    u.SetWindowPos(hwnd, None, x, y, larg, alt, 0x14)  # sem mudar foco nem ordem
    if canto:  # cantos arredondados (Windows 11; no 10 não faz nada)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(ctypes.c_int(2)), 4)


def principal():
    janela = webview.create_window(
        "Ar-condicionado", str(PASTA / "ui.html"), js_api=Api(),
        width=LARGURA, height=ALTURA,
        frameless=True, easy_drag=False, on_top=True, resizable=False,
        hidden="--oculto" in sys.argv, background_color="#1b1b1d",
    )

    def abrir():
        janela.show()
        janela.evaluate_js("atualizar()")

    def sair():
        bandeja.stop()
        janela.destroy()

    bandeja = pystray.Icon(SERVICO, icone(), "Ar-condicionado", pystray.Menu(
        pystray.MenuItem("Abrir", abrir, default=True),
        pystray.MenuItem("Sair", sair),
    ))

    # expostas à tela para os botões "fechar" e "sair"
    def esconder():
        janela.hide()

    def encerrar():
        sair()

    primeira = [True]

    def ajustar_altura(altura):
        posicionar(janela, altura, canto=primeira[0])
        primeira[0] = False

    janela.expose(esconder, encerrar, ajustar_altura)
    if inicia_com_windows():
        Api().iniciar_windows(True)  # corrige o caminho se o app mudou de pasta
    ouvir(abrir)
    bandeja.run_detached()
    ico = PASTA / "ar.ico"  # vem com o instalador
    try:
        webview.start(icon=str(ico) if ico.exists() else None)
    finally:
        bandeja.stop()  # se a janela falhar, não deixa um ícone sozinho na bandeja


if __name__ == "__main__":
    principal()
