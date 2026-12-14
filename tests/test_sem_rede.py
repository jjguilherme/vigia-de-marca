import socket

import pytest

from conftest import RedeBloqueada


def test_socket_bloqueado():
    with pytest.raises(RedeBloqueada):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)


def test_create_connection_bloqueado():
    with pytest.raises(RedeBloqueada):
        socket.create_connection(("example.com", 443))
