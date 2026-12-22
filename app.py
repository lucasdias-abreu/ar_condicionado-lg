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

import json
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import keyring
import pystray
import webview
from PIL import Image, ImageDraw

import estimativa
from dados import Ajustes, Clima, ClimaDemo, Historico, historico_demo, procurar_cidade
from instancia import ouvir
from lg import LG, ErroLG, Simulado

PASTA = Path(__file__).resolve().parent
DEMO = "--demo" in sys.argv
SERVICO = "ar-lg"
CHAVE_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
LARGURA, ALTURA = 340, 540

DIAS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro"]

# Interruptores da tela Funções: só aparecem os que o aparelho aceitar.
EXTRAS = [
    ("powerSave", "powerSaveEnabled", "Economia de energia", "Gasta menos, esfria mais devagar"),
    ("windDirection", "rotateUpDown", "Oscilar na vertical", "Move o vento para cima e para baixo"),
    ("windDirection", "rotateLeftRight", "Oscilar na horizontal", "Move o vento para os lados"),
    ("display", "light", "Luz do visor", "Temperatura acesa no aparelho"),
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


def aceita(perfil, recurso, campo):
    item = perfil.get("property", {}).get(recurso, {}).get(campo, {})
    return isinstance(item, dict) and "w" in item.get("mode", [])


def aplicar(estado, acao):
    """Aplica o comando sobre o estado lido: a nuvem da LG pode demorar a refletir."""
    for recurso, valores in acao.items():
        if recurso == "temperatureInUnits":
            for bloco in estado.get(recurso, []):
                if bloco.get("unit") == valores["unit"]:
                    bloco.update(valores)
        else:
            alvo = estado.setdefault(recurso, {})
            alvo.update(valores)
            if "relativeHourToStop" in valores:
                alvo["relativeStopTimer"] = "SET" if valores["relativeHourToStop"] else "UNSET"
            if "absoluteHourToStart" in valores:
                alvo["absoluteStartTimer"] = "SET" if valores["absoluteHourToStart"] >= 0 else "UNSET"


def inteiro(v):
    """23.0 vira 23, para a tela não mostrar casas à toa."""
    return int(v) if isinstance(v, float) and v.is_integer() else v


class Api:
    """Funções que a tela (ui.html) chama. Atributos com _ não são expostos."""

    def __init__(self):
        self._lg = None
        self._did = None
        self._perfil = None
        self._trava = threading.RLock()
        self._ajustes = Ajustes(memoria=DEMO)
        self._historico = historico_demo() if DEMO else Historico()
        self._clima = ClimaDemo() if DEMO else Clima()
        self._trechos, self._trechos_ate = [], 0
        self._consumo, self._consumo_ate = None, 0
        self._antes = None        # última avaliação, para avisar só quando muda
        self._alertou = 0
        self._ligado = False
        self._erro = ""
        self._acordar = threading.Event()
        self._notificar = lambda texto: None
        self._visivel = lambda: True
        self._mandar = lambda dados: None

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
        p = self._perfil
        temps = e.get("temperatureInUnits") or [e.get("temperature", {})]
        t = next((x for x in temps if x.get("unit", "C") == "C"), {})
        modo = e.get("airConJobMode", {}).get("currentJobMode")
        campo_vento = "windStrengthDetail" if opcoes(p, "airFlow", "windStrengthDetail") else "windStrength"
        vento = e.get("airFlow", {}).get(campo_vento)
        nome_temp, minimo, maximo, _ = ler_faixa(p, modo)
        ligado = e.get("operation", {}).get("airConOperationMode") == "POWER_ON"
        ambiente = t.get("currentTemperature")
        alvo = t.get(nome_temp or "targetTemperature", t.get("targetTemperature"))
        fora = self._clima.ler(self._ajustes.get("cidade")).get("agora")
        self._ligado = ligado

        agora = int(time.time())
        self._historico.gravar(estimativa.Leitura(agora, ambiente, alvo, int(ligado), modo, vento, fora))
        aviso = self._avaliar(agora)
        return {
            "nome": self._nome, "ligado": ligado,
            "ambiente": inteiro(ambiente), "alvo": inteiro(alvo),
            "fora": None if fora is None else round(fora),
            "min": minimo, "max": maximo, "podeTemp": nome_temp is not None, "campoTemp": nome_temp,
            "modo": modo, "modos": opcoes(p, "airConJobMode", "currentJobMode"),
            "vento": vento, "ventos": opcoes(p, "airFlow", campo_vento), "campoVento": campo_vento,
            "aviso": aviso,
            "extras": [
                {"id": i, "nome": nome, "nota": nota, "on": e.get(rec, {}).get(campo) == valores[0]}
                for i, (rec, campo, nome, nota) in enumerate(EXTRAS)
                if (valores := valores_extra(p, rec, campo))
            ],
            "timer": self._timers(e),
        }

    def _timers(self, e):
        p = self._perfil
        desligar = next((r for r in ("timer", "sleepTimer") if aceita(p, r, "relativeHourToStop")), None)
        saida = {"desligar": desligar, "ligar": aceita(p, "timer", "absoluteHourToStart"), "fim": "", "horas": 0, "inicio": ""}
        d = e.get(desligar, {}) if desligar else {}
        if d.get("relativeStopTimer") == "SET":
            falta = timedelta(hours=d.get("relativeHourToStop") or 0, minutes=d.get("relativeMinuteToStop") or 0)
            fim = datetime.now() + falta
            pedido = self._ajustes.get("timer") or {}
            if abs(pedido.get("fim", 0) - fim.timestamp()) < 3600:  # é o que foi pedido aqui: mostra a hora exata
                fim = datetime.fromtimestamp(pedido["fim"])
                saida["horas"] = pedido["horas"]
            saida["fim"] = f"Às {fim:%H:%M}"
        t = e.get("timer", {})
        if t.get("absoluteStartTimer") == "SET" and t.get("absoluteHourToStart") is not None:
            saida["inicio"] = f"{t['absoluteHourToStart']:02d}:{t.get('absoluteMinuteToStart') or 0:02d}"
        return saida

    def _avaliar(self, agora):
        if agora > self._trechos_ate:  # relê o passado de hora em hora
            self._trechos = estimativa.aprender(self._historico.desde(agora - 30 * 86400))
            self._trechos_ate = agora + 3600
        aviso = estimativa.avaliar(self._historico.desde(agora - 12 * 3600), self._trechos)
        if self._antes:
            if aviso["chegou"] and self._antes["ligado"] and not self._antes["chegou"] and self._ajustes["avisar_chegou"]:
                self._notificar("O cômodo chegou na temperatura.")
            if aviso["alerta"] and not self._antes["alerta"] and agora - self._alertou > 7200 and self._ajustes["avisar_problema"]:
                self._alertou = agora
                self._notificar("Ligado há 30 min e quase não esfriou. Confira portas, janelas e o filtro.")
        self._antes = {**aviso, "ligado": self._ligado}
        return aviso

    def _responder(self, acao=None):
        with self._trava:
            try:
                if not self._conectar():
                    return {"precisaToken": True}
                if acao:
                    self._lg.controlar(self._did, acao)
                self._erro = ""
                return self._tela(acao)
            except ErroLG as erro:
                self._erro = erro.codigo
                return {"erro": str(erro), "conectado": self._did is not None}

    def _vigiar(self):
        """Acompanha o ar mesmo com a janela escondida, para aprender e avisar."""
        while True:
            espera = 600 if self._erro == "1306" else 60 if self._ligado or self._visivel() else 300
            self._acordar.wait(espera)
            self._acordar.clear()
            try:
                dados = self._responder()
                if self._visivel():
                    self._mandar(dados)
            except Exception:  # um tropeço não pode parar o acompanhamento
                pass

    def estado(self):
        return self._responder()

    def resumo(self):
        """Gráfico de hoje e gasto do mês."""
        meia_noite = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        hoje = self._historico.desde(meia_noite)
        pontos, faixas, minutos = [], [], 0
        for i, x in enumerate(hoje):
            m = (x.ts - meia_noite) / 60
            junto = i and x.ts - hoje[i - 1].ts <= estimativa.BURACO
            if not junto:
                pontos.append([])
            pontos[-1].append([round(m, 1), x.ambiente])
            if junto and hoje[i - 1].ligado:
                antes = (hoje[i - 1].ts - meia_noite) / 60
                minutos += m - antes
                if faixas and abs(faixas[-1][1] - antes) < 0.01:
                    faixas[-1][1] = m
                else:
                    faixas.append([antes, m])
        clima = self._clima.ler(self._ajustes.get("cidade"))
        agora = (time.time() - meia_noite) / 60
        fora = [[h * 60, v] for h, v in enumerate(clima.get("horas", [])) if v is not None and h * 60 <= agora]
        if fora:
            fora.append([agora, clima["agora"]])
        return {"agora": agora, "ambiente": pontos, "fora": fora, "ligado": faixas, "minutos": round(minutos),
                "gasto": self._gasto()}

    def _gasto(self):
        c = self._ler_consumo()
        if "erro" in c:
            return c
        hoje = date.today()
        tarifa = self._ajustes.get("tarifa")
        com_dado = hoje.day if c["dias"][-1]["kwh"] else hoje.day - 1  # o dia de hoje costuma chegar só amanhã
        dias_mes = ((hoje.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)).day
        previsao = c["mes"] / com_dado * dias_mes if c["mes"] and com_dado else None
        return {**c, "previsao": previsao, "tarifa": tarifa, "nomeMes": MESES[hoje.month - 1], "nomePassado": MESES[hoje.month - 2]}

    def _ler_consumo(self):
        """kWh do mês atual, do mês passado e dos últimos 7 dias (consulta a LG a cada 30 min)."""
        if self._consumo and time.time() < self._consumo_ate:
            return self._consumo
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
            self._consumo = {
                "mes": meses.get(f"{hoje:%Y%m}"),
                "passado": meses.get(f"{passado:%Y%m}"),
                "dias": [{"dia": "Hoje" if d == hoje else DIAS[d.weekday()], "data": f"{d:%d/%m}",
                          "kwh": dias.get(f"{d:%Y%m%d}")} for d in semana],
            }
            self._consumo_ate = time.time() + 1800
            return self._consumo
        except ErroLG as erro:
            return {"erro": f"Não deu para ler o consumo. {erro}"}

    def salvar_token(self, token):
        keyring.set_password(SERVICO, "token", token.strip())
        self._lg = self._did = self._consumo = None
        return self._responder()

    def trocar_token(self):
        try:
            keyring.delete_password(SERVICO, "token")
        except keyring.errors.PasswordDeleteError:
            pass
        self._lg = self._did = self._consumo = None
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
        recurso, campo, *_ = EXTRAS[indice]
        ligado, desligado = valores_extra(self._perfil, recurso, campo)
        return self._responder({recurso: {campo: ligado if ligar else desligado}})

    def desligar_em(self, recurso, horas):
        d = self._responder({recurso: {"relativeHourToStop": horas}})  # 0 cancela
        if "erro" not in d:
            fim = datetime.now() + timedelta(hours=horas)
            self._ajustes.guardar(timer={"horas": horas, "fim": fim.timestamp()} if horas else None)
            if horas:
                d["timer"].update(horas=horas, fim=f"Às {fim:%H:%M}")
        return d

    def ligar_as(self, hora):
        h, m = map(int, hora.split(":")) if hora else (-1, -1)  # -1 cancela
        return self._responder({"timer": {"absoluteHourToStart": h, "absoluteMinuteToStart": m}})

    def ajustes(self):
        a = self._ajustes
        return {"cidade": (a.get("cidade") or {}).get("nome", ""), "tarifa": a.get("tarifa"),
                "avisar_chegou": a["avisar_chegou"], "avisar_problema": a["avisar_problema"],
                "iniciar": inicia_com_windows()}

    def ajustar(self, nome, valor):
        if nome in ("avisar_chegou", "avisar_problema"):
            self._ajustes.guardar(**{nome: bool(valor)})
        elif nome == "tarifa":
            self._ajustes.guardar(tarifa=valor)
        elif nome == "iniciar":
            self.iniciar_windows(valor)
        return self.ajustes()

    def salvar_cidade(self, nome):
        try:
            cidade = procurar_cidade(nome) if nome.strip() else None
        except Exception:
            return {"erro": "Não consegui procurar a cidade. Tente de novo."}
        if nome.strip() and not cidade:
            return {"erro": "Não achei essa cidade."}
        self._ajustes.guardar(cidade=cidade)
        self._acordar.set()
        return self.ajustes()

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


def posicionar(janela):
    """Encosta a janela no canto perto do relógio, sem passar da área útil da tela."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    u = ctypes.windll.user32
    hwnd = wintypes.HWND(janela.native.Handle.ToInt64())
    escala = u.GetDpiForWindow(hwnd) / 96
    area = wintypes.RECT()
    u.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)  # tela sem a barra de tarefas
    margem, larg = int(12 * escala), int(LARGURA * escala)
    alt = min(int(ALTURA * escala), area.bottom - area.top - 2 * margem)
    # sem mudar foco nem ordem
    u.SetWindowPos(hwnd, None, area.right - larg - margem, area.bottom - alt - margem, larg, alt, 0x14)
    # cantos arredondados (Windows 11; no 10 não faz nada)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(ctypes.c_int(2)), 4)


def principal():
    api = Api()
    janela = webview.create_window(
        "Ar-condicionado", str(PASTA / "ui.html"), js_api=api,
        width=LARGURA, height=ALTURA,
        frameless=True, easy_drag=False, on_top=True, resizable=False,
        hidden="--oculto" in sys.argv, background_color="#1b1b1d",
    )
    visivel = ["--oculto" not in sys.argv]

    def abrir():
        visivel[0] = True
        janela.show()
        if sys.platform == "win32":  # com o foco na janela, clicar fora consegue escondê-la
            import ctypes
            ctypes.windll.user32.SetForegroundWindow(janela.native.Handle.ToInt64())
        janela.evaluate_js("atualizar()")

    def sair():
        bandeja.stop()
        janela.destroy()

    bandeja = pystray.Icon(SERVICO, icone(), "Ar-condicionado", pystray.Menu(
        pystray.MenuItem("Abrir", abrir, default=True),
        pystray.MenuItem("Sair", sair),
    ))

    # expostas à tela
    def esconder():
        visivel[0] = False
        janela.hide()

    def encerrar():
        sair()

    def pronta():
        posicionar(janela)

    janela.expose(esconder, encerrar, pronta)
    api._visivel = lambda: visivel[0]
    api._mandar = lambda dados: janela.evaluate_js(f"receber({json.dumps(dados)})")
    api._notificar = lambda texto: bandeja.notify(texto, "Ar-condicionado")
    if inicia_com_windows():
        api.iniciar_windows(True)  # corrige o caminho se o app mudou de pasta
    threading.Thread(target=api._vigiar, daemon=True).start()
    ouvir(abrir)
    bandeja.run_detached()
    ico = PASTA / "ar.ico"  # vem com o instalador
    try:
        webview.start(icon=str(ico) if ico.exists() else None)
    finally:
        bandeja.stop()  # se a janela falhar, não deixa um ícone sozinho na bandeja


if __name__ == "__main__":
    principal()
