"""Estima quando o cômodo chega na temperatura, pelo ritmo medido agora e pelo que já aconteceu antes."""
import math
from collections import namedtuple

Leitura = namedtuple("Leitura", "ts ambiente alvo ligado modo vento fora")
ESFRIAM = {"COOL", "AUTO", "ENERGY_SAVING"}
FOLGA = 0.5       # o sensor da LG anda em degraus; a meio grau já conta como "chegou"
BURACO = 15 * 60  # app fechado por mais que isso: não dá para emendar as leituras


def _seguidas(leituras, quebra):
    """Divide em trechos sem buracos, cortando também onde quebra(anterior, atual) for verdade."""
    trecho = []
    for x in leituras:
        if trecho and (x.ts - trecho[-1].ts > BURACO or quebra(trecho[-1], x)):
            yield trecho
            trecho = []
        trecho.append(x)
    if trecho:
        yield trecho


def sessao(leituras):
    """Leituras desde que o ar foi ligado pela última vez ([] se está desligado)."""
    trechos = list(_seguidas(leituras, lambda a, b: a.ligado != b.ligado))
    return trechos[-1] if trechos and trechos[-1][-1].ligado else []


def aprender(leituras):
    """Trechos passados de resfriamento: (queda em °C, minutos, ventilador, temperatura lá fora)."""
    lista = []
    for t in _seguidas(leituras, lambda a, b: (a.ligado, a.modo, a.alvo, a.vento) != (b.ligado, b.modo, b.alvo, b.vento)):
        if not t[0].ligado or t[0].modo not in ESFRIAM:
            continue
        chegou = next((i for i, x in enumerate(t) if x.ambiente <= x.alvo + FOLGA), len(t) - 1)
        minutos = (t[chegou].ts - t[0].ts) / 60
        if minutos >= 8:
            fora = [x.fora for x in t[:chegou + 1] if x.fora is not None]
            lista.append((max(0, t[0].ambiente - t[chegou].ambiente), minutos, t[0].vento,
                          sum(fora) / len(fora) if fora else None))
    return lista


def ritmo_aprendido(trechos, vento, fora):
    """°C por minuto em situações parecidas (mesmo ventilador e clima próximo pesam mais)."""
    queda = tempo = 0
    for q, minutos, v, f in trechos:
        peso = 3 if v == vento else 1
        if f is not None and fora is not None:
            peso *= math.exp(-((f - fora) / 5) ** 2) + 0.05
        queda += peso * q
        tempo += peso * minutos
    return queda / tempo if tempo else 0


def ritmo_agora(sess):
    """°C por minuto nos últimos 20 minutos, ou None se ainda não dá para medir."""
    recentes = [x for x in sess if x.ts >= sess[-1].ts - 20 * 60]
    minutos = (recentes[-1].ts - recentes[0].ts) / 60
    if minutos < 6 or recentes[-1].ambiente >= recentes[0].ambiente:
        return None
    n = len(recentes)
    mx = sum(x.ts for x in recentes) / n
    my = sum(x.ambiente for x in recentes) / n
    inclinacao = sum((x.ts - mx) * (x.ambiente - my) for x in recentes) / sum((x.ts - mx) ** 2 for x in recentes)
    # o inverter desacelera perto da temperatura escolhida: conta com 80% do ritmo atual
    return -inclinacao * 60 * 0.8 if inclinacao < 0 else None


def duracao(minutos):
    if minutos > 180:
        return "mais de 3 h"
    if minutos < 10:
        return f"{max(1, round(minutos))} min"
    m = round(minutos / 5) * 5
    return f"{m} min" if m < 60 else f"{m // 60} h" + (f" {m % 60:02d}" if m % 60 else "")


def avaliar(leituras, trechos):
    """Frase única da tela: {"texto", "alerta", "chegou"}."""
    def frase(texto, alerta=False, chegou=False):
        return {"texto": texto, "alerta": alerta, "chegou": chegou}

    if not leituras or leituras[-1].ambiente is None or leituras[-1].alvo is None:
        return frase("")
    x = leituras[-1]
    falta = x.ambiente - x.alvo
    graus = f"{x.alvo:g}".replace(".", ",") + "°"
    aprendido = ritmo_aprendido(trechos, x.vento, x.fora)

    if not x.ligado:
        if x.modo in ESFRIAM and falta > FOLGA and aprendido > 0.005:
            return frase(f"Se ligar agora, chega em {duracao(falta / aprendido)}")
        return frase("Desligado")
    if x.modo not in ESFRIAM:
        return frase({"FAN": "Só ventilando", "AIR_DRY": "Tirando a umidade", "HEAT": "Aquecendo"}.get(x.modo, "Ligado"))

    sess = sessao(leituras)
    if falta <= FOLGA:
        desde = x.ts
        for y in reversed(sess):
            if y.alvo != x.alvo or y.ambiente > y.alvo + 1:
                break
            desde = y.ts
        minutos = (x.ts - desde) / 60
        return frase(f"Em {graus} há {duracao(minutos)}" if minutos >= 5 else f"Chegou a {graus}", chegou=True)

    antes = [y for y in sess if y.ts <= x.ts - 30 * 60 and y.alvo == x.alvo]
    if antes and falta >= 2 and antes[-1].ambiente - x.ambiente < 0.5:
        return frase("Quase não esfriou. Tem porta aberta?", alerta=True)

    agora = ritmo_agora(sess)
    peso = min(1, (x.ts - sess[0].ts) / 1200)  # quanto mais tempo ligado, mais vale o ritmo de agora
    if agora and aprendido:
        ritmo = peso * agora + (1 - peso) * aprendido
    else:
        ritmo = agora or aprendido
    if not ritmo or ritmo < 0.005:
        return frase("Calculando o tempo…")
    return frase(f"Chega a {graus} em cerca de {duracao(falta / ritmo)}")
