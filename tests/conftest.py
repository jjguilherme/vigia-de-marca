import socket

import pytest


class RedeBloqueada(RuntimeError):
    pass


def _socket_bloqueado(*args, **kwargs):
    raise RedeBloqueada("Testes não podem acessar a rede.")


@pytest.fixture(autouse=True)
def _bloquear_rede(monkeypatch):
    monkeypatch.setattr(socket, "socket", _socket_bloqueado)
    monkeypatch.setattr(socket, "create_connection", _socket_bloqueado)
