from datetime import datetime, timezone
from decimal import Decimal

import pytest

from vigia.cli import PRODUTOS_DEMO
from vigia.coleta.fonte_fixtures import FonteFixtures
from vigia.config import Config, ConfigRegras, ConfigRelevancia
from vigia.entrada import ler_produtos
from vigia.modelos import Anuncio, Autorizados, Produto, ProdutoCatalogo, ResultadoColeta, Vendedor
from vigia.regras import SUSPEITA_FALSIFICACAO, aplicar_regras, avaliar_coleta, sinais_extras
from vigia.relevancia import CATALOGO_CONFIRMADO, GTIN, TITULO, Relevancia, avaliar_relevancia, catalogos_confirmados
from vigia.textos import contem_sequencia, so_digitos_sem_zeros

CFG = ConfigRelevancia()
EAN_SHAMPOO = "7899000000010"
EAN_CONDICIONADOR = "7899000000027"
SHAMPOO = Produto("Serra Clara", "SC-001", EAN_SHAMPOO, "Shampoo Serra Clara Camomila 300ml", None, Decimal("39.90"))
KIT = Produto("Serra Clara", "SC-005", None, "Kit Serra Clara Camomila Shampoo e Condicionador", "kit", Decimal("79.90"))
OLEO = Produto("Serra Clara", "SC-003", None, "Oleo Capilar Serra Clara Argan 60ml", "oleo", Decimal("89.90"))


def _anuncio(titulo, catalogo=None, gtin=None, vendedor=None, preco="1"):
    return Anuncio(
        item_id="MLB1", sku="X", titulo=titulo, preco=Decimal(preco), preco_original=None, moeda="BRL",
        condicao="new", permalink=None, status="active", catalog_product_id=catalogo, gtin=gtin,
        marca_atributo=None, vendidos=None, disponiveis=None, vendedor=vendedor or Vendedor(seller_id=1),
        origem="catalogo", coletado_em=datetime.now(timezone.utc),
    )


def _motivo(titulo, produto):
    return avaliar_relevancia(_anuncio(titulo), produto, CFG).motivo_descarte


# --- critério de título (v0.1, inalterado) -----------------------------------------------------


def test_106_sem_vinculo_descartado_pelo_titulo():
    assert _motivo("Shampoo Camomila 300ml Similar", SHAMPOO) is not None


def test_991_escovas_descartado():
    assert _motivo("Kit Escovas De Cabelo Camomila Macias 3 Unidades", KIT) is not None


def test_relevantes_com_acento_caixa_e_unidade_separada():
    r = avaliar_relevancia(_anuncio("ÓLEO capilar SERRA CLARA argan 60 ML"), OLEO, CFG)
    assert r == Relevancia(TITULO, None, True)
    assert _motivo("Kit Shampoo E Condicionador Serra Clara Camomila", KIT) is None


def test_marca_precisa_ser_sequencia():
    assert _motivo("Shampoo Clara Serra Camomila 300ml", SHAMPOO) is not None


def test_poucos_termos_descartado():
    # só "shampoo" de 4 termos (shampoo, camomila, 300, ml)
    assert _motivo("Shampoo Serra Clara Anticaspa", SHAMPOO) is not None


def test_sem_titulo_descartado_e_titulo_com_marca_none():
    r = avaliar_relevancia(_anuncio(None), SHAMPOO, CFG)
    assert r.motivo_descarte == "anúncio sem título" and r.titulo_com_marca is None and not r.relevante


# --- textos ----------------------------------------------------------------------------------


def test_contem_sequencia_so_tokens_inteiros():
    assert contem_sequencia(["primeira", "linha", "x"], ["primeira", "linha"])
    assert not contem_sequencia(["similaridade"], ["similar"])
    assert not contem_sequencia(["a"], [])


@pytest.mark.parametrize("bruto, esperado", [("07899000000010", "7899000000010"), ("7899-000000010", "7899000000010"),
                                             ("000", None), ("", None), (None, None)])
def test_so_digitos_sem_zeros(bruto, esperado):
    assert so_digitos_sem_zeros(bruto) == esperado


# --- catálogos confirmados -------------------------------------------------------------------


def test_catalogo_por_ean_sem_gtin_ou_com_gtin_igual_e_confirmado():
    cats = [ProdutoCatalogo("A", None, None, None, "ean"),
            ProdutoCatalogo("B", None, None, "07899000000010", "ean"),
            ProdutoCatalogo("C", None, None, EAN_CONDICIONADOR, "ean")]
    assert catalogos_confirmados(cats, SHAMPOO, CFG) == {"A", "B"}


def test_catalogo_por_termo_exige_brand_e_nome():
    nome_ok = "Kit Serra Clara Camomila Shampoo + Condicionador 300 mL"
    cats = [
        ProdutoCatalogo("OK", nome_ok, "SERRA CLARA", None, "termo"),
        ProdutoCatalogo("GEN", "Kit Escovas de Cabelo Camomila", "Genérica", None, "termo"),
        # BRAND certo, nome de outro produto da marca: não confirma (o kit não é o shampoo).
        ProdutoCatalogo("OUTRO", "Shampoo Serra Clara Camomila 300 mL", "Serra Clara", None, "termo"),
        ProdutoCatalogo("SEMBRAND", nome_ok, None, None, "termo"),
        ProdutoCatalogo("BRANDPARCIAL", nome_ok, "Serra", None, "termo"),
    ]
    assert catalogos_confirmados(cats, KIT, CFG) == {"OK"}


# --- vínculo ---------------------------------------------------------------------------------


def test_106_vinculado_por_catalogo_confirmado():
    r = avaliar_relevancia(_anuncio("Shampoo Camomila 300ml Similar", catalogo="MLB90000001"), SHAMPOO, CFG,
                           frozenset({"MLB90000001"}))
    assert r == Relevancia(CATALOGO_CONFIRMADO, None, False)


def test_gtin_fora_do_catalogo_vincula():
    r = avaliar_relevancia(_anuncio("Shampoo Camomila", gtin="07899000000010"), SHAMPOO, CFG)
    assert r == Relevancia(GTIN, None, False)


def test_gtin_de_outro_sku_cai_no_titulo():
    r = avaliar_relevancia(_anuncio("Shampoo Camomila", gtin=EAN_CONDICIONADOR), SHAMPOO, CFG)
    assert r.vinculo is None and r.motivo_descarte


def test_catalogo_nao_confirmado_cai_no_titulo():
    r = avaliar_relevancia(_anuncio("Kit Escovas Camomila", catalogo="MLB90000099"), KIT, CFG,
                           frozenset({"MLB90000005"}))
    assert r.vinculo is None and r.motivo_descarte


def test_catalogo_tem_precedencia_sobre_gtin():
    r = avaliar_relevancia(_anuncio("x", catalogo="C", gtin=EAN_SHAMPOO), SHAMPOO, CFG, frozenset({"C"}))
    assert r.vinculo == CATALOGO_CONFIRMADO


# --- sinal "título não contém a marca" -------------------------------------------------------


def test_sinal_titulo_sem_marca_so_com_vinculo_diferente_de_titulo():
    an = _anuncio("Shampoo Camomila")
    regras = ConfigRegras()
    assert "título não contém a marca" in sinais_extras(an, regras, Relevancia(GTIN, None, False))
    assert "título não contém a marca" in sinais_extras(an, regras, Relevancia(CATALOGO_CONFIRMADO, None, False))
    assert "título não contém a marca" not in sinais_extras(an, regras, Relevancia(TITULO, None, True))
    # Título ausente é dado não coletado: não vira sinal.
    assert "título não contém a marca" not in sinais_extras(an, regras, Relevancia(GTIN, None, None))
    assert "título não contém a marca" not in sinais_extras(an, regras, Relevancia(GTIN, None, True))


def test_titulo_sem_marca_sozinho_basta_como_sinal_de_suspeita():
    bom = Vendedor(seller_id=2, nivel="5_green", transacoes_concluidas=1000, reputacao_coletada=True)
    an = _anuncio("Shampoo Camomila", gtin=EAN_SHAMPOO, vendedor=bom, preco="20.00")
    rel = avaliar_relevancia(an, SHAMPOO, CFG)
    marcacoes, _ = aplicar_regras(an, SHAMPOO, Autorizados(), ConfigRegras(), rel)
    [susp] = [m for m in marcacoes if m.regra == SUSPEITA_FALSIFICACAO]
    assert "título não contém a marca" in susp.motivo
    sem_rel, _ = aplicar_regras(an, SHAMPOO, Autorizados(), ConfigRegras())
    assert SUSPEITA_FALSIFICACAO not in {m.regra for m in sem_rel}


# --- demo: totais intermediários do 12d ------------------------------------------------------


def test_demo_106_relevante_e_991_descartado():
    fonte = FonteFixtures(Config())
    avaliados = {}
    for p in ler_produtos(PRODUTOS_DEMO):
        for av in avaliar_coleta(fonte.coletar(p), None, Config()).avaliados:
            avaliados[av.anuncio.item_id[-3:]] = av
    a106, a991 = avaliados["106"], avaliados["991"]
    assert a106.relevante and a106.vinculo == CATALOGO_CONFIRMADO and a106.titulo_com_marca is False
    assert not a991.relevante and a991.vinculo is None and a991.motivo_descarte
    assert avaliados["501"].vinculo == CATALOGO_CONFIRMADO
    assert sum(av.relevante for av in avaliados.values()) == 15
