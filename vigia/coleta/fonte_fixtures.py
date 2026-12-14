import json
import re
from pathlib import Path
from typing import Any

from vigia.coleta.coletor_ml import ColetorML
from vigia.coleta.fonte import (
    AcessoNegado,
    ErroAutenticacao,
    FixtureAusente,
    Resposta,
    RotaDesconhecida,
)
from vigia.config import Config
from vigia.textos import slug

DIR_FIXTURES_DEMO = Path(__file__).resolve().parent.parent / "demo" / "ml"

_ID_ITEM_OU_PRODUTO = re.compile(r"^[A-Z]{3}\d+$")
_ID_USUARIO = re.compile(r"^\d+$")
_EAN = re.compile(r"^\d{8,14}$")
_SUFIXO_STATUS = re.compile(r"\.http(\d{3})\.json$")
_PARAMS_IGNORADOS = {"status", "site_id", "limit"}


def _validar(valor: str, padrao: re.Pattern, oque: str) -> str:
    # fullmatch: `$` sozinho aceitaria um "\n" no fim.
    if not isinstance(valor, str) or not padrao.fullmatch(valor):
        raise RotaDesconhecida(f"{oque} inválido: {valor!r}")
    return valor


def _offset(params: dict[str, Any]) -> int:
    bruto = params.get("offset", 0)
    try:
        offset = int(bruto)
    except (TypeError, ValueError):
        raise RotaDesconhecida(f"offset inválido: {bruto!r}") from None
    if offset < 0:
        raise RotaDesconhecida(f"offset inválido: {bruto!r}")
    return offset


def caminho_fixture(caminho_api: str, params: dict[str, Any] | None = None) -> Path:
    """Caminho relativo (sem extensão .json) da fixture de uma chamada à API. Ver demo/ml/LEIA-ME.md."""
    params = dict(params or {})
    partes = [p for p in caminho_api.split("?")[0].split("/") if p]
    relevantes = {k: v for k, v in params.items() if k not in _PARAMS_IGNORADOS}

    if partes == ["products", "search"]:
        if "offset" in relevantes and _offset(relevantes) > 0:
            raise RotaDesconhecida("products/search paginado não tem fixture")
        if "product_identifier" in relevantes:
            ean = _validar(str(relevantes["product_identifier"]), _EAN, "EAN")
            return Path("products_search") / f"ean_{ean}"
        if "q" in relevantes:
            return Path("products_search") / f"q_{_slug_obrigatorio(relevantes['q'])}"
        raise RotaDesconhecida("products/search sem product_identifier nem q")

    if len(partes) == 3 and partes[0] == "products" and partes[2] == "items":
        produto = _validar(partes[1], _ID_ITEM_OU_PRODUTO, "id de produto")
        offset = _offset(relevantes)
        nome = produto if offset == 0 else f"{produto}__offset_{offset}"
        return Path("products_items") / nome

    if len(partes) == 2 and partes[0] == "items":
        return Path("items") / _validar(partes[1], _ID_ITEM_OU_PRODUTO, "id de item")

    if len(partes) == 2 and partes[0] == "users":
        return Path("users") / _validar(partes[1], _ID_USUARIO, "id de usuário")

    if len(partes) == 3 and partes[0] == "users" and partes[2] == "brands":
        return Path("users_brands") / _validar(partes[1], _ID_USUARIO, "id de usuário")

    if partes == ["sites", "MLB", "search"]:
        if "q" not in relevantes:
            raise RotaDesconhecida("sites/MLB/search sem q")
        return Path("sites_search") / f"q_{_slug_obrigatorio(relevantes['q'])}"

    raise RotaDesconhecida(f"rota sem fixture: {caminho_api}")


def _slug_obrigatorio(termo: Any) -> str:
    s = slug(str(termo))
    if not s:
        raise RotaDesconhecida(f"termo de busca vazio: {termo!r}")
    return s


class TransporteFixtures:
    """Serve JSONs crus do disco como se fossem a API. Estrito: fixture faltando é erro."""

    def __init__(self, diretorio: Path):
        self.diretorio = Path(diretorio)

    def _ler(self, relativo: Path) -> Resposta:
        base = self.diretorio / relativo
        candidatos = [base.with_name(base.name + ".json")]
        candidatos += sorted(base.parent.glob(f"{base.name}.http[0-9][0-9][0-9].json"))
        padrao = base.parent / "_padrao"
        candidatos.append(padrao.with_name("_padrao.json"))
        candidatos += sorted(base.parent.glob("_padrao.http[0-9][0-9][0-9].json"))
        for arquivo in candidatos:
            if arquivo.is_file():
                m = _SUFIXO_STATUS.search(arquivo.name)
                status = int(m.group(1)) if m else 200
                with open(arquivo, encoding="utf-8") as f:
                    return Resposta(status, json.load(f))
        raise FixtureAusente(base.with_name(base.name + ".json"))

    def get(self, caminho: str, params: dict[str, Any] | None = None) -> Resposta:
        partes = [p for p in caminho.split("?")[0].split("/") if p]
        if partes == ["items"]:
            resposta = self._multiget(params or {})
        else:
            resposta = self._ler(caminho_fixture(caminho, params))
        if resposta.status == 401:
            raise ErroAutenticacao(f"HTTP 401 em {caminho}")
        if resposta.status == 403:
            raise AcessoNegado(caminho)
        return resposta

    def _multiget(self, params: dict[str, Any]) -> Resposta:
        ids = [i for i in str(params.get("ids", "")).split(",") if i]
        if not ids:
            raise RotaDesconhecida("multiget sem ids")
        corpo = []
        for item_id in ids:
            r = self._ler(caminho_fixture(f"/items/{item_id}"))
            corpo.append({"code": r.status, "body": r.corpo})
        return Resposta(200, corpo)


class FonteFixtures(ColetorML):
    nome = "demo"

    def __init__(self, config: Config, diretorio: Path = DIR_FIXTURES_DEMO):
        super().__init__(TransporteFixtures(diretorio), config)
