from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from vigia.modelos import Produto, ResultadoColeta


@dataclass(frozen=True)
class Resposta:
    status: int
    corpo: Any


class Transporte(Protocol):
    def get(self, caminho: str, params: dict[str, Any] | None = None) -> Resposta: ...


class FonteAnuncios(Protocol):
    nome: str

    def coletar(self, produto: Produto) -> ResultadoColeta: ...


class ErroAutenticacao(Exception):
    """HTTP 401: interrompe a execução."""


class AcessoNegado(Exception):
    """HTTP 403: a coleta degrada (aviso) e segue."""

    def __init__(self, caminho: str):
        super().__init__(f"Acesso negado (HTTP 403) em {caminho}")
        self.caminho = caminho


class FixtureAusente(Exception):
    def __init__(self, esperado: Path):
        super().__init__(f"Fixture ausente: {esperado}")
        self.esperado = esperado


class RotaDesconhecida(Exception):
    pass
