"""JSON cru da API do Mercado Livre -> modelos. Único parser para fixtures e API real.

Tolerante de propósito (formato inferido, ver demo/ml/LEIA-ME.md): campo ausente ou com tipo
inesperado vira None; nada aqui levanta exceção por causa do conteúdo.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from vigia.modelos import Anuncio, LojaOficial, ProdutoCatalogo, Vendedor


@dataclass(frozen=True)
class ItemListado:
    """Referência a um anúncio vinda de uma listagem (catálogo ou busca), antes do detalhe."""

    item_id: str
    seller_id: int | None
    origem: str


@dataclass(frozen=True)
class Pagina:
    itens: tuple[ItemListado, ...]
    total: int | None


@dataclass(frozen=True)
class EntradaMultiget:
    item_id: str | None
    code: int | None
    body: Any


def _dict(valor: Any) -> dict:
    return valor if isinstance(valor, dict) else {}


def _lista(valor: Any) -> list:
    return valor if isinstance(valor, list) else []


def _texto(valor: Any) -> str | None:
    if isinstance(valor, str):
        return valor
    return None


def _inteiro(valor: Any) -> int | None:
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        return valor
    if isinstance(valor, str) and valor.strip().isdigit():
        return int(valor.strip())
    return None


def _decimal(valor: Any) -> Decimal | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float, str)):
        return None
    try:
        d = Decimal(str(valor))
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def _atributo(item: dict, attr_id: str) -> str | None:
    for attr in _lista(item.get("attributes")):
        attr = _dict(attr)
        if attr.get("id") == attr_id:
            return _texto(attr.get("value_name"))
    return None


def _paging_total(corpo: dict) -> int | None:
    return _inteiro(_dict(corpo.get("paging")).get("total"))


def parse_products_search(corpo: Any, via: str) -> list[ProdutoCatalogo]:
    """Produtos de catálogo, na ordem devolvida, com nome, BRAND e GTIN quando houver."""
    produtos = []
    for r in _lista(_dict(corpo).get("results")):
        r = _dict(r)
        pid = _texto(r.get("id"))
        if pid:
            produtos.append(
                ProdutoCatalogo(
                    product_id=pid,
                    nome=_texto(r.get("name")),
                    marca=_atributo(r, "BRAND"),
                    gtin=_atributo(r, "GTIN"),
                    via=via,
                )
            )
    return produtos


def parse_user_brands(corpo: Any, seller_id: int) -> list[LojaOficial]:
    """Lojas oficiais de uma resposta 200 de /users/{id}/brands. Entrada sem id numérico é ignorada."""
    lojas = []
    for b in _lista(_dict(corpo).get("brands")):
        b = _dict(b)
        loja_id = _inteiro(b.get("official_store_id"))
        if loja_id is not None:
            lojas.append(LojaOficial(official_store_id=loja_id, nome=_texto(b.get("name")), seller_id=seller_id))
    return lojas


def parse_products_items(corpo: Any) -> Pagina:
    corpo = _dict(corpo)
    itens = []
    for r in _lista(corpo.get("results")):
        r = _dict(r)
        item_id = _texto(r.get("item_id"))
        if item_id:
            itens.append(ItemListado(item_id, _inteiro(r.get("seller_id")), "catalogo"))
    return Pagina(tuple(itens), _paging_total(corpo))


def parse_sites_search(corpo: Any) -> Pagina:
    corpo = _dict(corpo)
    itens = []
    for r in _lista(corpo.get("results")):
        r = _dict(r)
        item_id = _texto(r.get("id"))
        if item_id:
            seller_id = _inteiro(_dict(r.get("seller")).get("id"))
            itens.append(ItemListado(item_id, seller_id, "busca_publica"))
    return Pagina(tuple(itens), _paging_total(corpo))


def parse_multiget(corpo: Any) -> list[EntradaMultiget]:
    entradas = []
    for e in _lista(corpo):
        e = _dict(e)
        body = e.get("body")
        entradas.append(EntradaMultiget(_texto(_dict(body).get("id")), _inteiro(e.get("code")), body))
    return entradas


def parse_user(corpo: Any) -> Vendedor | None:
    """Vendedor de uma resposta 200 de /users/{id}. `level_id` null = sem reputação (coletada)."""
    corpo = _dict(corpo)
    seller_id = _inteiro(corpo.get("id"))
    if seller_id is None:
        return None
    rep = _dict(corpo.get("seller_reputation"))
    transacoes = _dict(rep.get("transactions"))
    nivel = _texto(rep.get("level_id")) or _texto(rep.get("real_level")) or _texto(corpo.get("real_level"))
    return Vendedor(
        seller_id=seller_id,
        nickname=_texto(corpo.get("nickname")),
        nivel=nivel,
        power_seller=_texto(rep.get("power_seller_status")),
        transacoes_total=_inteiro(transacoes.get("total")),
        transacoes_concluidas=_inteiro(transacoes.get("completed")),
        avaliacoes_negativas=_decimal(_dict(transacoes.get("ratings")).get("negative")),
        reputacao_coletada=True,
    )


def vendedor_nao_coletado(seller_id: int) -> Vendedor:
    return Vendedor(seller_id=seller_id, reputacao_coletada=False)


def parse_item(
    corpo: Any,
    *,
    sku: str,
    vendedor: Vendedor,
    origem: str,
    coletado_em: datetime,
) -> Anuncio | None:
    corpo = _dict(corpo)
    item_id = _texto(corpo.get("id"))
    if not item_id:
        return None
    return Anuncio(
        item_id=item_id,
        sku=sku,
        titulo=_texto(corpo.get("title")),
        preco=_decimal(corpo.get("price")),
        preco_original=_decimal(corpo.get("original_price")),
        moeda=_texto(corpo.get("currency_id")),
        condicao=_texto(corpo.get("condition")),
        permalink=_texto(corpo.get("permalink")),
        status=_texto(corpo.get("status")),
        catalog_product_id=_texto(corpo.get("catalog_product_id")),
        gtin=_atributo(corpo, "GTIN"),
        marca_atributo=_atributo(corpo, "BRAND"),
        vendidos=_inteiro(corpo.get("sold_quantity")),
        disponiveis=_inteiro(corpo.get("available_quantity")),
        vendedor=vendedor,
        origem=origem,
        coletado_em=coletado_em,
        loja_oficial_id=_inteiro(corpo.get("official_store_id")),
    )


def seller_id_do_item(corpo: Any) -> int | None:
    return _inteiro(_dict(corpo).get("seller_id"))
