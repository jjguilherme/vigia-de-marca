from pathlib import Path

from vigia.coleta.coletor_ml import AVISO_BUSCA_PUBLICA_403, ColetorML
from vigia.coleta.fonte_fixtures import DIR_FIXTURES_DEMO, FonteFixtures, TransporteFixtures
from vigia.config import Config
from vigia.entrada import ler_produtos
from vigia.cli import PRODUTOS_DEMO

ML_BUSCA_OK = Path(__file__).parent / "fixtures" / "ml_busca_ok"


class Espiao:
    def __init__(self, interno):
        self.interno = interno
        self.chamadas = []

    def get(self, caminho, params=None):
        self.chamadas.append(caminho)
        return self.interno.get(caminho, params)


def _produtos():
    return {p.sku: p for p in ler_produtos(PRODUTOS_DEMO)}


def test_sc001_traz_5_anuncios():
    r = FonteFixtures(Config()).coletar(_produtos()["SC-001"])
    assert len(r.anuncios) == 5
    assert r.cobertura == "catalogo"


def test_403_da_busca_publica_gera_um_aviso_e_uma_chamada():
    espiao = Espiao(TransporteFixtures(DIR_FIXTURES_DEMO))
    coletor = ColetorML(espiao, Config())
    avisos = []
    for p in _produtos().values():
        avisos += coletor.coletar(p).avisos
    assert avisos.count(AVISO_BUSCA_PUBLICA_403) == 1
    assert espiao.chamadas.count("/sites/MLB/search") == 1


def test_sc003_item_404_sai_com_aviso():
    r = FonteFixtures(Config()).coletar(_produtos()["SC-003"])
    assert r.anuncios_listados == 3
    assert [a.item_id for a in r.anuncios] == ["MLB5000000301", "MLB5000000302"]
    assert any("1 anúncio não pôde ser detalhado" in a for a in r.avisos)


def test_vendedor_404_nao_coletado_e_cache():
    espiao = Espiao(TransporteFixtures(DIR_FIXTURES_DEMO))
    coletor = ColetorML(espiao, Config())
    for p in _produtos().values():
        r = coletor.coletar(p)
        if p.sku == "SC-002":
            v = {a.item_id: a.vendedor for a in r.anuncios}
            assert v["MLB5000000203"].reputacao_coletada is False
    usuarios = [c for c in espiao.chamadas if c.startswith("/users/") and not c.endswith("/brands")]
    assert len(usuarios) == len(set(usuarios)) == 6


def test_busca_publica_ok_deduplica():
    p = _produtos()["SC-001"]
    r = FonteFixtures(Config(), ML_BUSCA_OK).coletar(p)
    assert r.cobertura == "catalogo+busca_publica"
    ids = [a.item_id for a in r.anuncios]
    assert ids == ["MLB5000000101", "MLB5000000102", "MLB5000000701"]
    origens = {a.item_id: a.origem for a in r.anuncios}
    assert origens["MLB5000000102"] == "catalogo"
    assert origens["MLB5000000701"] == "busca_publica"
    assert r.avisos == ()
