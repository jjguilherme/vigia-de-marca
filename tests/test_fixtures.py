import json
from pathlib import Path

import pytest

from vigia.coleta.fonte import AcessoNegado, FixtureAusente, RotaDesconhecida
from vigia.coleta.fonte_fixtures import DIR_FIXTURES_DEMO, TransporteFixtures, caminho_fixture


def test_todos_os_json_da_demo_carregam():
    arquivos = list(DIR_FIXTURES_DEMO.rglob("*.json"))
    assert len(arquivos) >= 30
    for arq in arquivos:
        json.loads(arq.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "caminho, params, esperado",
    [
        ("/products/search", {"status": "active", "site_id": "MLB", "product_identifier": "7899000000010"}, "products_search/ean_7899000000010"),
        ("/products/search", {"q": "Kit Serra Clara Camomila", "limit": 3}, "products_search/q_kit_serra_clara_camomila"),
        ("/products/MLB90000001/items", {"limit": 50, "offset": 0}, "products_items/MLB90000001"),
        ("/products/MLB90000001/items", {"limit": 50, "offset": 50}, "products_items/MLB90000001__offset_50"),
        ("/items/MLB5000000101", None, "items/MLB5000000101"),
        ("/users/900001", None, "users/900001"),
        ("/sites/MLB/search", {"q": "7899000000010"}, "sites_search/q_7899000000010"),
    ],
)
def test_mapeamento(caminho, params, esperado):
    assert caminho_fixture(caminho, params) == Path(esperado)


@pytest.mark.parametrize(
    "caminho, params",
    [
        ("/items/../x", None),
        ("/users/..", None),
        ("/users/9000%2F01", None),
        ("/products/../../etc/items", None),
        ("/products/search", {"product_identifier": "../x"}),
        ("/items/MLB1\n", None),
        ("/outra/rota", None),
    ],
)
def test_rota_invalida(caminho, params):
    with pytest.raises(RotaDesconhecida):
        caminho_fixture(caminho, params)


def test_status_pelo_sufixo():
    t = TransporteFixtures(DIR_FIXTURES_DEMO)
    r = t.get("/users/900006")
    assert r.status == 404


def test_padrao_403_vira_acesso_negado():
    t = TransporteFixtures(DIR_FIXTURES_DEMO)
    with pytest.raises(AcessoNegado):
        t.get("/sites/MLB/search", {"q": "qualquer coisa"})


def test_http403_especifico(tmp_path):
    (tmp_path / "users").mkdir()
    (tmp_path / "users" / "1.http403.json").write_text("{}", encoding="utf-8")
    with pytest.raises(AcessoNegado):
        TransporteFixtures(tmp_path).get("/users/1")


def test_fixture_ausente_traz_caminho_esperado(tmp_path):
    with pytest.raises(FixtureAusente) as exc:
        TransporteFixtures(tmp_path).get("/users/123")
    assert exc.value.esperado == tmp_path / "users" / "123.json"


def test_multiget_monta_lista_com_codigos():
    t = TransporteFixtures(DIR_FIXTURES_DEMO)
    r = t.get("/items", {"ids": "MLB5000000301,MLB5000000303"})
    assert r.status == 200
    assert [e["code"] for e in r.corpo] == [200, 404]
    assert r.corpo[0]["body"]["id"] == "MLB5000000301"


def test_multiget_id_ausente_e_estrito():
    with pytest.raises(FixtureAusente):
        TransporteFixtures(DIR_FIXTURES_DEMO).get("/items", {"ids": "MLB5000000101,MLB1"})
