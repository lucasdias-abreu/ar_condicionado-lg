"""Confere a estimativa com resfriamentos simulados. Rodar: python testes/test_estimativa.py"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from estimativa import Leitura, aprender, avaliar


def esfriar(ritmo, inicio=28.0, alvo=22, ts=0, fim=240, degrau=0.5, vento="AUTO"):
    """Ar inverter: ritmo constante e desacelera nos últimos 2 graus."""
    t, lista = inicio, []
    for m in range(fim):
        lista.append(Leitura(ts + m * 60, round(t / degrau) * degrau, alvo, 1, "COOL", vento, 30.0))
        t = max(alvo, t - ritmo * min(1, max(0.25, (t - alvo) / 2)))
    return lista


def minutos(texto):
    h, m = re.search(r"(\d+) h", texto), re.search(r"(\d+) min", texto) or re.search(r"h (\d+)", texto)
    return (int(h[1]) * 60 if h else 0) + (int(m[1]) if m else 0)


# sem histórico, no começo ainda não arrisca
assert avaliar(esfriar(0.15)[:4], [])["texto"].startswith("Calculando")

for ritmo in (0.08, 0.15, 0.3):
    for degrau in (0.5, 1):
        dia = esfriar(ritmo, degrau=degrau)
        real = next(i for i, x in enumerate(dia) if x.ambiente <= 22.5)
        passado = [x for d in range(1, 6) for x in esfriar(ritmo, ts=-d * 86400, degrau=degrau)]
        trechos = aprender(sorted(passado))
        for m in (2, real // 3, real // 2):
            texto = avaliar(dia[:m + 1], trechos)["texto"]
            falta = real - m
            assert "Chega a 22°" in texto, texto
            print(f"ritmo {ritmo} degrau {degrau} min {m}: faltavam {falta}, disse {minutos(texto)}")
            assert abs(minutos(texto) - falta) <= max(8, falta * 0.45)

dia = esfriar(0.15)
chegou = avaliar(dia, [])
assert chegou["chegou"] and chegou["texto"].startswith("Em 22° há"), chegou
parado = [Leitura(m * 60, 28, 22, 1, "COOL", "AUTO", 35) for m in range(40)]
assert not avaliar(parado[:25], [])["alerta"] and avaliar(parado, [])["alerta"]
desligado = [Leitura(m * 60, 28, 22, 0, "COOL", "AUTO", 30) for m in range(5)]
assert "Se ligar agora" in avaliar(desligado, aprender(dia))["texto"] and avaliar(desligado, [])["texto"] == "Desligado"
assert avaliar([Leitura(0, 28, 22, 1, "FAN", "LOW", 30)], [])["texto"] == "Só ventilando"
# app fechado no meio: não emenda as leituras
assert avaliar(dia[:3] + [x._replace(ts=x.ts + 7200) for x in dia[20:22]], [])["texto"].startswith("Calculando")
print("estimativa ok")
