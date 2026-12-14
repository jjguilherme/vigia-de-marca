"""Passo 12c: produtos de catálogo com BRAND/GTIN e lojas oficiais via /users/{id}/brands."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from vigia.cli import PRODUTOS_DEMO
from vigia.coleta import parser
from vigia.coleta.coletor_ml import ColetorML
from vigia.coleta.fonte import RotaDesconhecida
from vigia.coleta.fonte_fixtures import DIR_FIXTURES_DEMO, TransporteFixtures, caminho_fixture
from vigia.config import Config, ConfigColeta
from vigia.entrada import ler_produtos
from vigia.modelos import LojaOficial, Produto, ProdutoCatalogo

EAN = "7899000000010"


class Espiao:
    def __init__(self, interno):
        self.interno = interno
        self.chamadas: list[str] = []

    def get(self, caminho, params=None):
        self.chamadas.append(caminho)
        return self.interno.get(caminho, params)


def _produtos():
    return {p.sku: p for p in ler_produtos(PRODUTOS_DEMO)}


def _coletar_demo():
    espiao = Espiao(TransporteFixtures(DIR_FIXTURES_DEMO))
    coletor = ColetorML(espiao, Config())
    resultados = {sku: coletor.coletar(p) for sku, p in _produtos().items()}
    return resultados, espiao


# --- demo ------------------------------------------------------------------------------------


def test_sc005_traz_os_dois_catalogos_do_termo():
    resultados, _ = _coletar_demo()
    assert resultados["SC-005"].catalogos == (
        ProdutoCatalogo("MLB90000005", "Kit Serra Clara Camomila Shampoo + Condicionador 300 mL",
                        "Serra Clara", None, "termo"),
        ProdutoCatalogo("MLB90000099", "Kit Escovas de Cabelo Camomila Macias 3 Unidades",
                        "Genérica", None, "termo"),
    )


def test_catalogo_por_ean_traz_gtin_e_via():
    resultados, _ = _coletar_demo()
    [cat] = resultados["SC-001"].catalogos
    assert (cat.product_id, cat.marca, cat.gtin, cat.via) == ("MLB90000001", "Serra Clara", EAN, "ean")


def test_loja_oficial_id_nos_anuncios_da_loja():
    resultados, _ = _coletar_demo()
    lojas = {a.item_id: a.loja_oficial_id for r in resultados.values() for a in r.anuncios}
    com_loja = {i for i, loja in lojas.items() if loja is not None}
    assert com_loja == {"MLB5000000101", "MLB5000000301", "MLB5000000402"}
    assert {lojas[i] for i in com_loja} == {4999}


def test_demo_chama_brands_uma_vez_e_confirma_nome():
    resultados, espiao = _coletar_demo()
    assert [c for c in espiao.chamadas if c.endswith("/brands")] == ["/users/900001/brands"]
    esperado = (LojaOficial(4999, "Serra Clara", 900001),)
    # SC-001, SC-003 e SC-004 têm anúncio da loja; os demais não carregam loja nenhuma.
    for sku, r in resultados.items():
        assert r.lojas_oficiais == (esperado if sku in {"SC-001", "SC-003", "SC-004"} else ())
    assert not any("Lojas oficiais" in a for r in resultados.values() for a in r.avisos)


# --- rota de fixture -------------------------------------------------------------------------


def test_rota_users_brands():
    assert caminho_fixture("/users/900001/brands") == Path("users_brands/900001")
    r = TransporteFixtures(DIR_FIXTURES_DEMO).get("/users/900001/brands")
    assert r.status == 200 and r.corpo["brands"][0]["official_store_id"] == 4999


@pytest.mark.parametrize("caminho", ["/users/../brands", "/users/9000%2F01/brands", "/users/abc/brands",
                                     "/users/900001/outra"])
def test_rota_users_brands_rejeita_id_invalido(caminho):
    with pytest.raises(RotaDesconhecida):
        caminho_fixture(caminho)


# --- parser ----------------------------------------------------------------------------------


def test_parse_user_brands_tolerante():
    corpo = {"brands": [{"official_store_id": 7, "name": "X"}, {"official_store_id": "abc"}, "lixo",
                        {"official_store_id": True, "name": "Y"}, {"official_store_id": "8"}]}
    assert parser.parse_user_brands(corpo, 1) == [LojaOficial(7, "X", 1), LojaOficial(8, None, 1)]
    assert parser.parse_user_brands(None, 1) == []
    assert parser.parse_user_brands({"brands": "x"}, 1) == []


def test_parse_products_search_sem_atributos():
    [c] = parser.parse_products_search({"results": [{"id": "MLB1", "attributes": "x"}]}, "termo")
    assert c == ProdutoCatalogo("MLB1", None, None, None, "termo")


# --- bordas: /brands falhando e cache --------------------------------------------------------


def _grava(base, relativo, corpo):
    arq = base / relativo
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(corpo), encoding="utf-8")


def _cenario(base, sufixo_brands):
    """Um catálogo, dois anúncios da loja 55 do vendedor 1 e um anúncio comum do vendedor 2."""
    _grava(base, f"products_search/ean_{EAN}.json", {"results": [{"id": "MLB777"}]})
    _grava(base, "products_items/MLB777.json", {"paging": {"total": 3}, "results": [
        {"item_id": "MLB1", "seller_id": 1}, {"item_id": "MLB2", "seller_id": 1}, {"item_id": "MLB3", "seller_id": 2}]})
    for n, s, loja in [(1, 1, 55), (2, 1, 55), (3, 2, None)]:
        _grava(base, f"items/MLB{n}.json", {"id": f"MLB{n}", "title": "Marca Prod", "price": 10, "seller_id": s,
                                           "condition": "new", "official_store_id": loja})
    for s in (1, 2):
        _grava(base, f"users/{s}.json", {"id": s, "seller_reputation": {"level_id": "5_green"}})
    if sufixo_brands is not None:
        _grava(base, f"users_brands/1{sufixo_brands}.json", {"brands": [{"official_store_id": 55, "name": "Marca"}]})


def _coletor(base):
    espiao = Espiao(TransporteFixtures(base))
    return ColetorML(espiao, Config(coleta=ConfigColeta(usar_busca_publica=False))), espiao


def _produto(sku="S1"):
    return Produto("Marca", sku, EAN, "Prod", None, Decimal("10"))


def test_brands_ok_so_para_quem_tem_loja_e_com_cache(tmp_path):
    _cenario(tmp_path, "")
    coletor, espiao = _coletor(tmp_path)
    r1 = coletor.coletar(_produto("S1"))
    r2 = coletor.coletar(_produto("S2"))
    assert r1.lojas_oficiais == r2.lojas_oficiais == (LojaOficial(55, "Marca", 1),)
    assert [c for c in espiao.chamadas if c.endswith("/brands")] == ["/users/1/brands"]


@pytest.mark.parametrize("sufixo, status", [(".http404", 404), (".http403", 403)])
def test_brands_com_erro_gera_aviso_e_nenhuma_loja(tmp_path, sufixo, status):
    _cenario(tmp_path, sufixo)
    coletor, espiao = _coletor(tmp_path)
    r = coletor.coletar(_produto())
    assert r.lojas_oficiais == ()
    assert f"Lojas oficiais do vendedor 1 não coletadas (HTTP {status})" in r.avisos
    assert len(r.anuncios) == 3
    # Cache também para a falha: não chama de novo nem repete o aviso.
    r2 = coletor.coletar(_produto("S2"))
    assert not any("Lojas oficiais" in a for a in r2.avisos)
    assert [c for c in espiao.chamadas if c.endswith("/brands")] == ["/users/1/brands"]
