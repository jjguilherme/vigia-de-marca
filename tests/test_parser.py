import json
from datetime import datetime, timezone
from decimal import Decimal

from vigia.coleta import parser
from vigia.coleta.fonte_fixtures import DIR_FIXTURES_DEMO
from vigia.modelos import Vendedor

AGORA = datetime(2026, 12, 13, tzinfo=timezone.utc)


def _json(rel):
    return json.loads((DIR_FIXTURES_DEMO / rel).read_text(encoding="utf-8"))


def _item(corpo):
    return parser.parse_item(corpo, sku="X", vendedor=Vendedor(seller_id=1), origem="catalogo", coletado_em=AGORA)


def test_sold_quantity_omitido_vira_none():
    a = _item(_json("items/MLB5000000302.json"))
    assert a.vendidos is None
    assert _item(_json("items/MLB5000000301.json")).vendidos == 150


def test_preco_decimal_gtin_e_marca():
    a = _item(_json("items/MLB5000000102.json"))
    assert a.preco == Decimal("37.91")
    assert isinstance(a.preco, Decimal)
    assert a.gtin == "7899000000010"
    assert a.marca_atributo == "Serra Clara"


def test_level_id_null_e_reputacao_coletada():
    v = parser.parse_user(_json("users/900004.json"))
    assert v.nivel is None
    assert v.reputacao_coletada is True
    assert v.transacoes_concluidas == 0


def test_real_level():
    v = parser.parse_user({"id": 7, "seller_reputation": {"level_id": None, "real_level": "3_yellow"}})
    assert v.nivel == "3_yellow"


def test_parser_tolerante():
    assert parser.parse_item({}, sku="X", vendedor=Vendedor(seller_id=1), origem="catalogo", coletado_em=AGORA) is None
    assert parser.parse_item(None, sku="X", vendedor=Vendedor(seller_id=1), origem="catalogo", coletado_em=AGORA) is None
    a = _item({"id": "MLB1", "price": "abc", "attributes": "x"})
    assert a.preco is None and a.gtin is None
    assert parser.parse_user({"id": 1}).nivel is None
    assert parser.parse_products_search(None, "ean") == []
    assert parser.parse_multiget({"x": 1}) == []
