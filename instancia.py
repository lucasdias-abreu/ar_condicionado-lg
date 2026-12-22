"""Uma cópia do app por vez: abrir de novo pelo atalho só mostra a janela que já existe."""
import sys
import threading

NOME = "ar-lg-mostrar-janela"


def _kernel():
    import ctypes
    from ctypes import wintypes

    k = ctypes.WinDLL("kernel32")
    k.OpenEventW.restype = k.CreateEventW.restype = wintypes.HANDLE
    k.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    k.SetEvent.argtypes = k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    return k


def ja_aberto():
    """Se o app já está rodando, pede para ele aparecer e devolve True."""
    if sys.platform != "win32":
        return False
    k = _kernel()
    evento = k.OpenEventW(2, False, NOME)
    if not evento:
        return False
    k.SetEvent(evento)
    k.CloseHandle(evento)
    return True


def ouvir(mostrar):
    """Chama mostrar() sempre que alguém tentar abrir o app de novo."""
    if sys.platform != "win32":
        return
    k = _kernel()
    evento = k.CreateEventW(None, False, False, NOME)

    def esperar():
        while k.WaitForSingleObject(evento, 0xFFFFFFFF) == 0:
            mostrar()

    threading.Thread(target=esperar, daemon=True).start()
