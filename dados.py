"""O que fica guardado neste PC: ajustes, histórico de temperatura e a previsão do tempo."""
import json
import math
import os
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

import requests

from estimativa import Leitura

PASTA = Path(os.environ.get("APPDATA", Path.home())) / "ar-lg-dados"  # fora do app: sobrevive a reinstalar


class Ajustes(dict):
    """Dicionário que se salva sozinho em ajustes.json."""

    def __init__(self, memoria=False):
        self._arq = None if memoria else PASTA / "ajustes.json"
        super().__init__(avisar_chegou=True, avisar_problema=True)
        try:
            if self._arq:
                self.update(json.loads(self._arq.read_text("utf-8")))
        except (OSError, ValueError):
            pass

    def guardar(self, **novos):
        self.update(novos)
        if self._arq:
            PASTA.mkdir(parents=True, exist_ok=True)
            temp = self._arq.with_suffix(".tmp")
            temp.write_text(json.dumps(self, ensure_ascii=False), "utf-8")
            os.replace(temp, self._arq)


class Historico:
    def __init__(self, memoria=False):
        if not memoria:
            PASTA.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(":memory:" if memoria else PASTA / "historico.db", check_same_thread=False)
        self._trava = threading.Lock()
        with self._trava, self._db:
            self._db.execute("CREATE TABLE IF NOT EXISTS leitura (ts INTEGER PRIMARY KEY, ambiente REAL, alvo REAL,"
                             " ligado INTEGER, modo TEXT, vento TEXT, fora REAL)")
            self._db.execute("DELETE FROM leitura WHERE ts < ?", (time.time() - 400 * 86400,))

    def gravar(self, x):
        with self._trava, self._db:
            self._db.execute("INSERT OR REPLACE INTO leitura VALUES (?,?,?,?,?,?,?)", x)

    def desde(self, ts):
        with self._trava:
            linhas = self._db.execute("SELECT * FROM leitura WHERE ts >= ? AND ambiente IS NOT NULL"
                                      " AND alvo IS NOT NULL ORDER BY ts", (ts,)).fetchall()
        return [Leitura(*x) for x in linhas]


def procurar_cidade(nome):
    """{"nome", "lat", "lon"} da cidade brasileira mais parecida, ou None."""
    r = requests.get("https://geocoding-api.open-meteo.com/v1/search", timeout=10,
                     params={"name": nome.split(",")[0].strip(), "count": 1, "language": "pt", "countryCode": "BR"})
    r.raise_for_status()
    achadas = r.json().get("results")
    if not achadas:
        return None
    c = achadas[0]
    return {"nome": ", ".join(x for x in (c["name"], c.get("admin1")) if x), "lat": c["latitude"], "lon": c["longitude"]}


class Clima:
    """Temperatura lá fora (Open-Meteo, gratuito e sem cadastro). Consulta no máximo a cada 15 min."""

    def __init__(self):
        self._proxima = 0
        self._local = None
        self._dados = {}

    def ler(self, cidade):
        if not cidade:
            return {}
        local = (cidade["lat"], cidade["lon"])
        if local != self._local:
            self._local, self._proxima, self._dados = local, 0, {}
        if time.time() >= self._proxima:
            self._proxima = time.time() + 15 * 60
            try:
                r = requests.get("https://api.open-meteo.com/v1/forecast", timeout=8, params={
                    "latitude": local[0], "longitude": local[1], "current": "temperature_2m",
                    "hourly": "temperature_2m", "forecast_days": 1, "timezone": "auto"})
                r.raise_for_status()
                j = r.json()
                self._dados = {"agora": j["current"]["temperature_2m"], "dia": datetime.now().date(),
                               "horas": j["hourly"]["temperature_2m"]}
            except (requests.RequestException, ValueError, KeyError):
                pass  # fica com o último valor
        return self._dados if self._dados.get("dia") == datetime.now().date() else {}


class ClimaDemo:
    def ler(self, cidade):
        def curva(h):
            return 26.5 + 5 * math.cos((h - 15) / 12 * math.pi)

        x = datetime.now()
        return {"agora": curva(x.hour + x.minute / 60), "horas": [curva(h) for h in range(24)]}


def historico_demo(agora=None):
    """Dia de mentira: de manhã esfria até 22°, à tarde esquenta, e ligou de novo há 12 min."""
    h, agora = Historico(memoria=True), int(agora or time.time())
    for dias, inicio, fim in ((1, 600, 1), (0, 600, 1)):
        amb = 27.0
        for m in range(inicio, fim, -1):
            ligado = 420 > m > 260 or m <= 12
            amb = max(22.0, amb - 0.13) if ligado else min(28.5, amb + 0.022)
            h.gravar(Leitura(agora - dias * 86400 - m * 60, round(amb * 2) / 2, 22, int(ligado), "COOL", "AUTO", 30.0))
    return h
