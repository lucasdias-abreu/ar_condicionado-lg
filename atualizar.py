"""Baixa a versão nova do GitHub ao abrir o app. Usa só a biblioteca padrão do Python."""
import io
import os
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

REPO = "lucasdias-abreu/ar_condicionado-lg"
URL_VERSAO = f"https://api.github.com/repos/{REPO}/commits/main"
URL_ZIP = f"https://codeload.github.com/{REPO}/zip/"
PASTA = Path(__file__).resolve().parent
MARCA = PASTA / ".versao"


def _baixar(url, limite, **cabecalhos):
    pedido = urllib.request.Request(url, headers={"User-Agent": "ar-lg", **cabecalhos})
    with urllib.request.urlopen(pedido, timeout=limite) as r:
        return r.read()


def atualizar():
    """True se instalou uma versão nova. Qualquer falha mantém a versão atual."""
    try:
        nova = _baixar(URL_VERSAO, 5, Accept="application/vnd.github.sha").decode().strip()
        if MARCA.exists() and MARCA.read_text() == nova:
            return False

        arquivos = {}
        with zipfile.ZipFile(io.BytesIO(_baixar(URL_ZIP + nova, 30))) as z:
            for item in z.namelist():
                partes = item.split("/")  # "repo-versao/arquivo": só a raiz interessa
                if len(partes) == 2 and partes[1] and not partes[1].startswith("."):
                    arquivos[partes[1]] = z.read(item)
        if not {"app.py", "lg.py", "ui.html", "atualizar.py", "requirements.txt"} <= arquivos.keys():
            return False
        for nome, dados in arquivos.items():
            if nome.endswith(".py"):
                compile(dados, nome, "exec")  # versão com erro de digitação não entra

        mudou = {n: d for n, d in arquivos.items()
                 if not (PASTA / n).exists() or (PASTA / n).read_bytes() != d}
        if "requirements.txt" in mudou:
            temp = PASTA / "requirements.novo"
            temp.write_bytes(mudou["requirements.txt"])
            python = Path(sys.executable)
            if python.name.lower() == "pythonw.exe":
                python = python.with_name("python.exe")
            subprocess.run([str(python), "-m", "pip", "install", "-q", "-r", str(temp)], check=True,
                           timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            temp.unlink()
        for nome, dados in mudou.items():
            temp = PASTA / (nome + ".tmp")
            temp.write_bytes(dados)
            os.replace(temp, PASTA / nome)
        MARCA.write_text(nova)
        return bool(mudou)
    except Exception:  # sem internet, GitHub fora do ar etc.: abre com o que já tem
        return False


def reabrir():
    subprocess.Popen([sys.executable, *sys.argv, "--atualizado"], cwd=PASTA)
