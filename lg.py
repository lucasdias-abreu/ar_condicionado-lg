"""Cliente mínimo da API oficial LG ThinQ Connect (mesmos endpoints do SDK da LG)."""
import base64
import uuid
from datetime import datetime, timedelta

import requests

# Chave pública publicada pela LG no SDK oficial (github.com/thinq-connect/pythinqconnect)
API_KEY = "v6GFvkweNo7DK7yD3ylIZ9w52aKBU0eJ7wLXkSR3"
BASE = "https://api-aic.lgthinq.com"  # região das Américas
PAIS = "BR"


MENSAGENS = {
    "1103": "Token inválido. Troque em Ajustes.",
    "1218": "Token inválido. Troque em Ajustes.",
    "1302": "Token inválido. Troque em Ajustes.",
    "1222": "O ar está sem conexão com a internet.",
    "1306": "A LG limitou as consultas. Tento de novo em 10 min.",
    "2209": "O ar demorou a responder. Tente de novo.",
    "2210": "O ar demorou a responder. Tente de novo.",
    "2301": "O ar não aceita esse comando agora.",
    "2302": "O ar não aceita esse comando agora.",
    "2304": "Ligue o ar para usar essa função.",
    "2305": "Essa função não existe neste modo.",
}


class ErroLG(Exception):
    def __init__(self, texto, codigo=""):
        super().__init__(texto)
        self.codigo = codigo


class LG:
    def __init__(self, token, client_id):
        self.token = token
        self.client_id = client_id

    def _req(self, metodo, caminho, corpo=None):
        headers = {
            "Authorization": f"Bearer {self.token}",
            "x-country": PAIS,
            "x-message-id": base64.urlsafe_b64encode(uuid.uuid4().bytes)[:-2].decode(),
            "x-client-id": self.client_id,
            "x-api-key": API_KEY,
            "x-service-phase": "OP",
        }
        if corpo is not None:
            headers["x-conditional-control"] = "true"
        try:
            r = requests.request(metodo, f"{BASE}/{caminho}", headers=headers, json=corpo, timeout=15)
            dados = r.json()
        except (requests.RequestException, ValueError):
            raise ErroLG("Sem resposta da LG. Confira sua internet.")
        if not r.ok:
            erro = dados.get("error", {})
            codigo = str(erro.get("code", r.status_code))
            raise ErroLG(MENSAGENS.get(codigo, f"{erro.get('message', 'Erro da LG')} (código {codigo})"), codigo)
        return dados.get("response")

    def aparelhos(self):
        lista = self._req("GET", "devices") or []
        return [
            {"id": d["deviceId"], "nome": d["deviceInfo"].get("alias", "Ar-condicionado")}
            for d in lista
            if d.get("deviceInfo", {}).get("deviceType") == "DEVICE_AIR_CONDITIONER"
        ]

    def perfil(self, did):
        return self._req("GET", f"devices/{did}/profile")

    def estado(self, did):
        return self._req("GET", f"devices/{did}/state")

    def controlar(self, did, corpo):
        return self._req("POST", f"devices/{did}/control", corpo)

    def perfil_energia(self, did):
        return self._req("GET", f"devices/energy/{did}/profile")

    def uso_energia(self, did, periodo, inicio, fim):
        """periodo: DAILY (datas AAAAMMDD) ou MONTHLY (datas AAAAMM)."""
        return self._req("GET", f"devices/energy/{did}/usage?property=energyUsage&period={periodo}"
                                f"&startDate={inicio}&endDate={fim}")


class Simulado:
    """Ar de mentira para testar a tela sem token (python app.py --demo)."""

    def __init__(self):
        self.s = {
            "operation": {"airConOperationMode": "POWER_ON"},
            "airConJobMode": {"currentJobMode": "COOL"},
            "airFlow": {"windStrength": "AUTO"},
            "windDirection": {"rotateUpDown": True, "rotateLeftRight": False},
            "powerSave": {"powerSaveEnabled": False},
            "display": {"light": "ON"},
            "timer": {"relativeStopTimer": "UNSET", "absoluteStartTimer": "UNSET"},
            "temperatureInUnits": [{"unit": "C", "currentTemperature": 26, "targetTemperature": 22}],
        }

    def aparelhos(self):
        return [{"id": "demo", "nome": "Ar-condicionado (demo)"}]

    def perfil(self, did):
        def enum(*v):
            return {"type": "enum", "mode": ["r", "w"], "value": {"r": list(v), "w": list(v)}}

        sim_nao = {"type": "boolean", "mode": ["r", "w"]}
        faixa = {"type": "range", "mode": ["r", "w"], "value": {"w": {"min": 18, "max": 30, "step": 1}}}
        return {"property": {
            "airConJobMode": {"currentJobMode": enum("COOL", "AIR_DRY", "FAN", "AUTO", "HEAT")},
            "airFlow": {"windStrength": enum("SLOW", "LOW", "MID", "MID_HIGH", "HIGH", "POWER", "AUTO")},
            "windDirection": {"rotateUpDown": sim_nao, "rotateLeftRight": sim_nao},
            "powerSave": {"powerSaveEnabled": sim_nao},
            "display": {"light": enum("ON", "OFF")},
            "timer": {c: {"type": "number", "mode": ["r", "w"]} for c in
                      ("relativeHourToStop", "relativeMinuteToStop", "absoluteHourToStart", "absoluteMinuteToStart")},
            "temperatureInUnits": [{"unit": "C", "targetTemperature": faixa}],
        }}

    def estado(self, did):
        return self.s

    def perfil_energia(self, did):
        return {"result": {"property": ["energyUsage"]}}

    def uso_energia(self, did, periodo, inicio, fim):
        if periodo == "MONTHLY":
            lista = [{"usedDate": inicio, "energyUsage": 96400}, {"usedDate": fim, "energyUsage": 71850}]
        else:
            ini = datetime.strptime(inicio, "%Y%m%d")
            valores = [3120, 4480, 2750, 0, 5210, 3940]  # o dia de hoje ainda sem dado
            lista = [{"usedDate": (ini + timedelta(days=i)).strftime("%Y%m%d"), "energyUsage": v}
                     for i, v in enumerate(valores)]
        return {"result": {"dataList": lista}}

    def controlar(self, did, corpo):
        for recurso, valores in corpo.items():
            if recurso == "temperatureInUnits":
                self.s[recurso][0].update(valores)
            else:
                self.s[recurso].update(valores)
            if "relativeHourToStop" in valores:
                self.s[recurso]["relativeStopTimer"] = "SET" if valores["relativeHourToStop"] else "UNSET"
            if "absoluteHourToStart" in valores:
                self.s[recurso]["absoluteStartTimer"] = "UNSET" if valores["absoluteHourToStart"] < 0 else "SET"
