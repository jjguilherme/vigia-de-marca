"""Bordas do ColetorML com fixtures montadas em tmp_path (cenários que a demo não tem)."""

import json
from decimal import Decimal

import pytest

from vigia.coleta.coletor_ml import AVISO_BUSCA_PUBLICA_403, TAMANHO_LOTE_MULTIGET, ColetorML
from vigia.coleta.fonte import ErroAutenticacao, FixtureAusente
from vigia.coleta.fonte_fixtures import TransporteFixtures
from vigia.config import Config, ConfigColeta
from vigia.modelos import Produto

EAN_A = "7899000000010"
EAN_B = "7899000000027"


class Espiao:
    def __init__(self, interno):
        self.interno = interno
        self.chamadas: list[tuple[str, dict]] = []

    def get(self, caminho, params=None):
        self.chamadas.append((caminho, dict(params or {})))
        return self.interno.get(caminho, params)

    def de(self, caminho):
        return [p for c, p in self.chamadas if c == caminho]

    def que_comecam(self, prefixo):
        return [c for c, _ in self.chamadas if c.startswith(prefixo)]


def _grava(base, relativo, corpo):
    arq = base / relativo
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(corpo), encoding="utf-8")


def _item(base, n, seller_id=1):
    _grava(
        base,
        f"items/MLB{n}.json",
        {"id": f"MLB{n}", "title": f"Marca Prod {n}", "price": 10, "seller_id": seller_id, "condition": "new"},
    )


def _usuario(base, seller_id):
    _grava(base, f"users/{seller_id}.json", {"id": seller_id, "nickname": f"V{seller_id}",
                                              "seller_reputation": {"level_id": "5_green"}})


def _catalogo(base, ean, product_id):
    _grava(base, f"products_search/ean_{ean}.json", {"results": [{"id": product_id}]})


def _pagina(base, product_id, itens, total, offset=0):
    nome = product_id if offset == 0 else f"{product_id}__offset_{offset}"
    _grava(
        base,
        f"products_items/{nome}.json",
        {"paging": {"total": total, "offset": offset},
         "results": [{"item_id": f"MLB{n}", "seller_id": s} for n, s in itens]},
    )


def _produto(ean=EAN_A, sku="S1"):
    return Produto("Marca", sku, ean, "Prod", None, Decimal("10"))


def _config(**coleta):
    coleta.setdefault("usar_busca_publica", False)
    return Config(coleta=ConfigColeta(**coleta))


def _coletor(base, **coleta):
    espiao = Espiao(TransporteFixtures(base))
    return ColetorML(espiao, _config(**coleta)), espiao


@pytest.fixture
def catalogo_paginado(tmp_path):
    """MLB777 com 3 anúncios em 2 páginas (2 + 1)."""
    _catalogo(tmp_path, EAN_A, "MLB777")
    _pagina(tmp_path, "MLB777", [(1, 1), (2, 1)], total=3)
    _pagina(tmp_path, "MLB777", [(3, 2)], total=3, offset=2)
    for n, s in [(1, 1), (2, 1), (3, 2)]:
        _item(tmp_path, n, s)
    _usuario(tmp_path, 1)
    _usuario(tmp_path, 2)
    return tmp_path


# --- paginação de /products/{id}/items -------------------------------------------------------


def test_paginacao_segue_offset_ate_o_total(catalogo_paginado):
    coletor, espiao = _coletor(catalogo_paginado)
    r = coletor.coletar(_produto())
    assert [a.item_id for a in r.anuncios] == ["MLB1", "MLB2", "MLB3"]
    assert r.anuncios_listados == 3
    assert [p["offset"] for p in espiao.de("/products/MLB777/items")] == [0, 2]
    assert not any("limite" in a for a in r.avisos)


def test_pagina_seguinte_ausente_e_erro_e_nao_zero_anuncios(catalogo_paginado):
    (catalogo_paginado / "products_items" / "MLB777__offset_2.json").unlink()
    coletor, _ = _coletor(catalogo_paginado)
    with pytest.raises(FixtureAusente) as exc:
        coletor.coletar(_produto())
    assert exc.value.esperado.name == "MLB777__offset_2.json"


def test_pagina_vazia_encerra_mesmo_com_total_maior(tmp_path):
    _catalogo(tmp_path, EAN_A, "MLB777")
    _pagina(tmp_path, "MLB777", [(1, 1)], total=10)
    _pagina(tmp_path, "MLB777", [], total=10, offset=1)
    _item(tmp_path, 1)
    _usuario(tmp_path, 1)
    coletor, espiao = _coletor(tmp_path)
    r = coletor.coletar(_produto())
    assert [a.item_id for a in r.anuncios] == ["MLB1"]
    assert len(espiao.de("/products/MLB777/items")) == 2


# --- max_anuncios_por_produto ----------------------------------------------------------------


def test_limite_de_anuncios_atingido_gera_aviso_e_corta(catalogo_paginado):
    coletor, espiao = _coletor(catalogo_paginado, max_anuncios_por_produto=2)
    r = coletor.coletar(_produto())
    assert [a.item_id for a in r.anuncios] == ["MLB1", "MLB2"]
    assert "Produto de catálogo MLB777: limite de 2 anúncios atingido" in r.avisos
    assert len(espiao.de("/products/MLB777/items")) == 1  # não busca a página seguinte


def test_limite_igual_ao_total_nao_gera_aviso(catalogo_paginado):
    coletor, _ = _coletor(catalogo_paginado, max_anuncios_por_produto=3)
    r = coletor.coletar(_produto())
    assert len(r.anuncios) == 3
    assert not any("limite" in a for a in r.avisos)


def test_limite_menor_que_a_pagina_corta_no_meio(catalogo_paginado):
    coletor, _ = _coletor(catalogo_paginado, max_anuncios_por_produto=1)
    r = coletor.coletar(_produto())
    assert [a.item_id for a in r.anuncios] == ["MLB1"]
    assert any("limite de 1 anúncios atingido" in a for a in r.avisos)


# --- multiget em lotes de 20 -----------------------------------------------------------------


def test_multiget_em_lotes_de_20_preserva_ordem_e_falhas(tmp_path):
    n_itens = 25
    _catalogo(tmp_path, EAN_A, "MLB777")
    _pagina(tmp_path, "MLB777", [(n, 1) for n in range(1, n_itens + 1)], total=n_itens)
    for n in range(1, n_itens + 1):
        if n == 23:  # falha no segundo lote
            _grava(tmp_path, "items/MLB23.http404.json", {"message": "not found", "status": 404})
        else:
            _item(tmp_path, n)
    _usuario(tmp_path, 1)

    coletor, espiao = _coletor(tmp_path)
    r = coletor.coletar(_produto())

    lotes = [p["ids"].split(",") for p in espiao.de("/items")]
    assert [len(l) for l in lotes] == [TAMANHO_LOTE_MULTIGET, 5]
    assert lotes[0][0] == "MLB1" and lotes[1] == [f"MLB{n}" for n in range(21, 26)]
    esperados = [f"MLB{n}" for n in range(1, n_itens + 1) if n != 23]
    assert [a.item_id for a in r.anuncios] == esperados
    assert r.anuncios_listados == 25
    assert "1 anúncio não pôde ser detalhado (MLB23)" in r.avisos


def test_multiget_exatamente_20_e_um_lote(tmp_path):
    _catalogo(tmp_path, EAN_A, "MLB777")
    _pagina(tmp_path, "MLB777", [(n, 1) for n in range(1, 21)], total=20)
    for n in range(1, 21):
        _item(tmp_path, n)
    _usuario(tmp_path, 1)
    coletor, espiao = _coletor(tmp_path)
    assert len(coletor.coletar(_produto()).anuncios) == 20
    assert len(espiao.de("/items")) == 1


# --- 403 em /products/{id}/items e em /products/search ---------------------------------------


def test_products_items_403_degrada_com_aviso_e_segue(tmp_path):
    _catalogo(tmp_path, EAN_A, "MLB777")
    _grava(tmp_path, "products_items/MLB777.http403.json", {"message": "forbidden", "status": 403})
    _catalogo(tmp_path, EAN_B, "MLB888")
    _pagina(tmp_path, "MLB888", [(1, 1)], total=1)
    _item(tmp_path, 1)
    _usuario(tmp_path, 1)

    coletor, espiao = _coletor(tmp_path)
    bloqueado = coletor.coletar(_produto(EAN_A, "S1"))
    assert bloqueado.anuncios == () and bloqueado.anuncios_listados == 0
    assert bloqueado.avisos == ("Anúncios do produto de catálogo MLB777 não coletados (HTTP 403)",)
    assert espiao.de("/items") == []  # nada para detalhar

    ok = coletor.coletar(_produto(EAN_B, "S2"))
    assert [a.item_id for a in ok.anuncios] == ["MLB1"]
    assert ok.avisos == ()


def test_products_search_403_degrada_com_aviso(tmp_path):
    _grava(tmp_path, f"products_search/ean_{EAN_A}.http403.json", {"status": 403})
    coletor, _ = _coletor(tmp_path)
    r = coletor.coletar(_produto())
    assert r.anuncios == ()
    assert r.avisos == (f"Catálogo inacessível (HTTP 403) na busca por EAN {EAN_A}",)


def test_401_interrompe(tmp_path):
    _grava(tmp_path, f"products_search/ean_{EAN_A}.http401.json", {"status": 401})
    coletor, _ = _coletor(tmp_path)
    with pytest.raises(ErroAutenticacao):
        coletor.coletar(_produto())


# --- cache de /users ------------------------------------------------------------------------


def test_cache_de_users_entre_produtos_inclusive_403(tmp_path):
    # Dois produtos, os mesmos dois vendedores; o 2 responde 403 em /users.
    for ean, pid, itens in [(EAN_A, "MLB777", [(1, 1), (2, 2)]), (EAN_B, "MLB888", [(3, 1), (4, 2)])]:
        _catalogo(tmp_path, ean, pid)
        _pagina(tmp_path, pid, itens, total=2)
        for n, s in itens:
            _item(tmp_path, n, s)
    _usuario(tmp_path, 1)
    _grava(tmp_path, "users/2.http403.json", {"status": 403})

    coletor, espiao = _coletor(tmp_path)
    r1 = coletor.coletar(_produto(EAN_A, "S1"))
    r2 = coletor.coletar(_produto(EAN_B, "S2"))

    assert sorted(espiao.que_comecam("/users/")) == ["/users/1", "/users/2"]
    vend = {a.item_id: a.vendedor for a in r1.anuncios + r2.anuncios}
    assert vend["MLB1"].reputacao_coletada and vend["MLB3"].nickname == "V1"
    assert not vend["MLB2"].reputacao_coletada and not vend["MLB4"].reputacao_coletada
    assert "Reputação do vendedor 2 não coletada (HTTP 403)" in r1.avisos


# --- busca pública --------------------------------------------------------------------------


def test_busca_publica_desligada_na_config_nao_e_chamada(catalogo_paginado):
    coletor, espiao = _coletor(catalogo_paginado, usar_busca_publica=False)
    r = coletor.coletar(_produto())
    assert espiao.de("/sites/MLB/search") == []
    assert AVISO_BUSCA_PUBLICA_403 not in r.avisos
    assert r.cobertura == "catalogo"


def test_busca_publica_403_uma_chamada_em_varios_produtos(catalogo_paginado):
    _grava(catalogo_paginado, "sites_search/_padrao.http403.json", {"status": 403})
    _catalogo(catalogo_paginado, EAN_B, "MLB777")
    coletor, espiao = _coletor(catalogo_paginado, usar_busca_publica=True)
    resultados = [coletor.coletar(_produto(EAN_A, "S1")), coletor.coletar(_produto(EAN_B, "S2"))]
    assert len(espiao.de("/sites/MLB/search")) == 1
    assert [r.avisos.count(AVISO_BUSCA_PUBLICA_403) for r in resultados] == [1, 0]
    assert all(r.cobertura == "catalogo" for r in resultados)
    assert coletor.busca_publica_disponivel is False
