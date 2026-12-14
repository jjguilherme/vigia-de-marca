"""Passo 12e: termos suspeitos, referência estimada (loja oficial / mediana) e preço extremo."""

from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from vigia.cli import AUTORIZADOS_DEMO, PRODUTOS_DEMO
from vigia.coleta.fonte_fixtures import FonteFixtures
from vigia.config import Config, ConfigRegras
from vigia.entrada import ler_autorizados, ler_produtos
from vigia.modelos import (
    REFERENCIA_CSV,
    REFERENCIA_LOJA_OFICIAL,
    REFERENCIA_MEDIANA,
    Anuncio,
    Autorizados,
    LojaOficial,
    Produto,
    Referencia,
    ResultadoColeta,
    Vendedor,
)
from vigia.regras import (
    ABAIXO_DA_REFERENCIA,
    SUSPEITA_FALSIFICACAO,
    TERMO_SUSPEITO,
    aplicar_regras,
    avaliar_coleta,
    referencia_do_produto,
)

CFG = ConfigRegras()
MASCARA = Produto("Serra Clara", "SC-004", None, "Mascara Capilar Serra Clara Argan 250g", "mascara", None)
TITULO = "Máscara Capilar Serra Clara Argan 250g"
OFICIAL = Vendedor(seller_id=1, nickname="SERRACLARA_OFICIAL", nivel="5_green", transacoes_concluidas=999,
                   reputacao_coletada=True)
BOM = Vendedor(seller_id=2, nickname="BOA", nivel="5_green", transacoes_concluidas=999, reputacao_coletada=True)
LOJA = LojaOficial(4999, "Serra Clara", 1)
AUT = Autorizados(seller_ids=frozenset({"1", "2", "3"}))


def _an(preco, vendedor=BOM, loja=None, condicao="new", titulo=TITULO, item="MLB1"):
    return Anuncio(
        item_id=item, sku="SC-004", titulo=titulo, preco=None if preco is None else Decimal(preco),
        preco_original=None, moeda="BRL", condicao=condicao, permalink=None, status="active",
        catalog_product_id=None, gtin=None, marca_atributo=None, vendidos=None, disponiveis=None,
        vendedor=vendedor, origem="catalogo", coletado_em=datetime.now(timezone.utc), loja_oficial_id=loja,
    )


def _ref(anuncios, lojas=(LOJA,), autorizados=AUT, config=CFG, produto=MASCARA):
    return referencia_do_produto(produto, anuncios, tuple(lojas), autorizados, config)


def _vend(n):
    return Vendedor(seller_id=n, nickname=f"V{n}", nivel="5_green", transacoes_concluidas=999, reputacao_coletada=True)


# --- referência: precedência -----------------------------------------------------------------


def test_csv_tem_precedencia():
    produto = replace(MASCARA, preco_referencia=Decimal("70.00"))
    ref, avisos = _ref([_an("59.90", OFICIAL, 4999)], produto=produto)
    assert ref == Referencia(Decimal("70.00"), REFERENCIA_CSV) and avisos == []


def test_loja_oficial_antes_da_mediana_e_menor_preco_ignorando_usado():
    anuncios = [_an("65.00", OFICIAL, 4999), _an("59.90", OFICIAL, 4999), _an("30.00", OFICIAL, 4999, "used"),
                _an("80.00", _vend(2)), _an("90.00", _vend(3))]
    ref, avisos = _ref(anuncios)
    assert ref == Referencia(Decimal("59.90"), REFERENCIA_LOJA_OFICIAL, 2) and avisos == []


def test_mediana_dos_autorizados_quando_nao_ha_loja():
    ref, _ = _ref([_an("40.00", _vend(1)), _an("50.00", _vend(2))], lojas=())
    assert ref == Referencia(Decimal("45.00"), REFERENCIA_MEDIANA, 2)


def test_mediana_n_par_quantizada_e_n_impar():
    par = [_an(p, _vend(n)) for p, n in [("10.00", 1), ("10.01", 2), ("99.00", 3), ("1.00", 1)]]
    assert _ref(par, lojas=())[0].valor == Decimal("10.01")  # (10,00 + 10,01) / 2 = 10,005 → 10,01
    impar = [_an(p, _vend(n)) for p, n in [("10.00", 1), ("20.00", 2), ("90.00", 3)]]
    assert _ref(impar, lojas=())[0] == Referencia(Decimal("20.00"), REFERENCIA_MEDIANA, 3)


def test_mediana_ignora_nao_autorizados_e_usados():
    anuncios = [_an("40.00", _vend(1)), _an("1.00", _vend(9)), _an("2.00", _vend(2), condicao="used")]
    assert _ref(anuncios, lojas=())[0] is None  # sobra 1 < min_amostra_mediana


def test_mediana_com_n1_sem_referencia_e_min_amostra_configuravel():
    assert _ref([_an("40.00", _vend(1))], lojas=())[0] is None
    cfg = replace(CFG, min_amostra_mediana=1)
    assert _ref([_an("40.00", _vend(1))], lojas=(), config=cfg)[0].valor == Decimal("40.00")


def test_sem_lista_de_autorizados_nao_ha_mediana():
    assert _ref([_an("40.00", _vend(1)), _an("50.00", _vend(2))], lojas=(), autorizados=None)[0] is None


def test_interruptor_desligado():
    cfg = replace(CFG, usar_referencia_estimada=False)
    assert _ref([_an("59.90", OFICIAL, 4999)], config=cfg) == (None, [])


# --- referência: confirmação da loja ---------------------------------------------------------


def test_loja_oficial_de_outra_marca_e_ignorada_e_vai_para_mediana():
    anuncios = [_an("59.90", OFICIAL, 4999), _an("40.00", _vend(2)), _an("50.00", _vend(3))]
    ref, avisos = _ref(anuncios, lojas=[LojaOficial(4999, "Outra Marca", 1)])
    assert ref.fonte == REFERENCIA_MEDIANA and ref.valor == Decimal("50.00")  # 40, 50, 59,90 (autorizados)
    assert avisos == ["Loja oficial 4999 do vendedor SERRACLARA_OFICIAL não pôde ser confirmada como da marca"]


def test_loja_de_outro_vendedor_nao_confirma():
    # A loja 4999 pertence ao vendedor 1; o anúncio do vendedor 2 com a mesma loja não conta.
    ref, avisos = _ref([_an("59.90", BOM, 4999)])
    assert ref is None
    assert avisos == ["Loja oficial 4999 do vendedor BOA não pôde ser confirmada como da marca"]


def test_nickname_parecido_sem_official_store_id_e_ignorado():
    falso = Vendedor(seller_id=7, nickname="SERRA CLARA", nivel="5_green", reputacao_coletada=True)
    assert _ref([_an("59.90", falso)], lojas=())[0] is None


def test_brands_404_sem_loja_gera_aviso_e_sem_referencia():
    # O coletor não devolve loja nenhuma quando /brands falha.
    ref, avisos = _ref([_an("59.90", OFICIAL, 4999), _an("61.90", OFICIAL, 4999, item="MLB2")], lojas=())
    # Sem a loja confirmada, cai na mediana dos autorizados (o vendedor 1 está na lista).
    assert ref == Referencia(Decimal("60.90"), REFERENCIA_MEDIANA, 2)
    assert avisos == ["Loja oficial 4999 do vendedor SERRACLARA_OFICIAL não pôde ser confirmada como da marca"]


def test_loja_fora_da_lista_de_autorizados_usa_com_aviso():
    ref, avisos = _ref([_an("59.90", OFICIAL, 4999)], autorizados=Autorizados(seller_ids=frozenset({"2"})))
    assert ref == Referencia(Decimal("59.90"), REFERENCIA_LOJA_OFICIAL, 1, a_confirmar=True)
    assert avisos == [
        "Referência estimada pela loja oficial Serra Clara (vendedor SERRACLARA_OFICIAL), que não está na sua "
        "lista de autorizados: confirme se esse vendedor é da marca"
    ]


def test_loja_sem_lista_de_autorizados_usa_com_aviso():
    ref, avisos = _ref([_an("59.90", OFICIAL, 4999)], autorizados=None)
    assert ref.a_confirmar is True and ref.fonte == REFERENCIA_LOJA_OFICIAL
    assert len(avisos) == 1 and "confirme se esse vendedor é da marca" in avisos[0]


# --- preço extremo ---------------------------------------------------------------------------


def _marcas(preco, ref="59.90", fonte=REFERENCIA_LOJA_OFICIAL, config=CFG, vendedor=BOM, titulo=TITULO):
    referencia = None if ref is None else Referencia(Decimal(ref), fonte, 1)
    marcacoes, nao_avaliadas = aplicar_regras(_an(preco, vendedor, titulo=titulo), MASCARA, AUT, config,
                                              referencia=referencia)
    return {m.regra: m.motivo for m in marcacoes}, set(nao_avaliadas)


def test_preco_extremo_sem_sinais_marca():
    marcas, _ = _marcas("17.96")
    assert marcas[SUSPEITA_FALSIFICACAO] == (
        "preço extremo: R$ 17,96 é menos de 30% da referência estimada R$ 59,90 (loja oficial) (limite R$ 17,97)"
    )
    assert "referência estimada R$ 59,90 (loja oficial)" in marcas[ABAIXO_DA_REFERENCIA]
    assert "limite R$ 56,91" in marcas[ABAIXO_DA_REFERENCIA]


def test_exatamente_30_por_cento_nao_marca():
    # 50,00 × 0,30 = 15,00 exato; comparação estrita.
    assert SUSPEITA_FALSIFICACAO not in _marcas("15.00", ref="50.00")[0]
    assert SUSPEITA_FALSIFICACAO in _marcas("14.99", ref="50.00")[0]


def test_preco_extremo_com_referencia_do_csv():
    marcas, _ = _marcas("10.00", ref="50.00", fonte=REFERENCIA_CSV)
    assert "da referência R$ 50,00 (limite R$ 15,00)" in marcas[SUSPEITA_FALSIFICACAO]


def test_preco_extremo_e_sinais_juntos_no_motivo():
    novo = Vendedor(seller_id=2, nickname="N", nivel=None, reputacao_coletada=True)
    motivo = _marcas("10.00", vendedor=novo)[0][SUSPEITA_FALSIFICACAO]
    assert "sinais: vendedor sem reputação" in motivo and "preço extremo" in motivo


def test_preco_extremo_sem_referencia_nao_avaliado():
    marcas, nao_avaliadas = _marcas("1.00", ref=None)
    assert SUSPEITA_FALSIFICACAO not in marcas and SUSPEITA_FALSIFICACAO in nao_avaliadas


def test_fator_preco_extremo_configuravel():
    cfg = replace(CFG, fator_preco_extremo=Decimal("0.10"))
    assert SUSPEITA_FALSIFICACAO not in _marcas("10.00", config=cfg)[0]
    assert SUSPEITA_FALSIFICACAO in _marcas("5.00", config=cfg)[0]


# --- termos suspeitos ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "titulo, marca",
    [
        ("Máscara Serra Clara Argan 250g Similaridade", False),
        ("Máscara Serra Clara Argan 250g Primeira Linha", True),
        ("Máscara Serra Clara Argan 250g RÉPLICA", True),
        ("Máscara Serra Clara Argan 250g linha primeira", False),
        ("Máscara Serra Clara Argan 250g Inspirada", False),  # sem stemming: variantes vão no toml
    ],
)
def test_termos_por_token_inteiro(titulo, marca):
    marcas, _ = _marcas("59.90", titulo=titulo)
    assert (TERMO_SUSPEITO in marcas) is marca


def test_termo_marca_mesmo_com_preco_normal_e_nao_vira_suspeita_sozinho():
    marcas, _ = _marcas("59.90", titulo="Máscara Serra Clara Argan 250g Réplica")
    assert marcas[TERMO_SUSPEITO] == 'título contém o termo "réplica"'
    assert SUSPEITA_FALSIFICACAO not in marcas


def test_termo_e_sinal_extra_da_suspeita():
    motivo = _marcas("30.00", titulo="Máscara Serra Clara Argan 250g Similar")[0][SUSPEITA_FALSIFICACAO]
    assert 'sinais: termo "similar" no título' in motivo


def test_termo_presente_no_nome_do_produto_e_ignorado():
    produto = replace(MASCARA, nome_produto="Mascara Serra Clara Primeira Linha Argan")
    an = _an("59.90", titulo="Máscara Serra Clara Primeira Linha Argan")
    marcacoes, _ = aplicar_regras(an, produto, AUT, CFG)
    assert TERMO_SUSPEITO not in {m.regra for m in marcacoes}


def test_lista_vazia_deixa_regra_nao_avaliada():
    marcas, nao_avaliadas = _marcas("59.90", titulo="Máscara Serra Clara Similar",
                                    config=replace(CFG, termos_suspeitos=()))
    assert TERMO_SUSPEITO not in marcas and TERMO_SUSPEITO in nao_avaliadas


# --- demo ------------------------------------------------------------------------------------


def _demo(config):
    fonte = FonteFixtures(config)
    aut = ler_autorizados(AUTORIZADOS_DEMO)
    return {p.sku: avaliar_coleta(fonte.coletar(p), aut, config) for p in ler_produtos(PRODUTOS_DEMO)}


def test_demo_sc004_referencia_da_loja_oficial_sem_aviso():
    sc004 = _demo(Config())["SC-004"]
    assert sc004.referencia == Referencia(Decimal("59.90"), REFERENCIA_LOJA_OFICIAL, 1)
    assert sc004.avisos == ()
    a401 = next(a for a in sc004.avaliados if a.anuncio.item_id.endswith("401"))
    [susp] = [m.motivo for m in a401.marcacoes if m.regra == SUSPEITA_FALSIFICACAO]
    assert "preço extremo" in susp and "limite R$ 17,97" in susp and "sinais" not in susp


def test_demo_com_interruptor_desligado_sc004_volta_a_nao_avaliado():
    config = Config(regras=ConfigRegras(usar_referencia_estimada=False))
    sc004 = _demo(config)["SC-004"]
    assert sc004.referencia is None
    assert all(ABAIXO_DA_REFERENCIA in a.regras_nao_avaliadas for a in sc004.avaliados if a.relevante)


def test_demo_resultado_usa_lojas_da_coleta():
    # Sem as lojas da coleta (como se /brands tivesse falhado), não há referência pela loja.
    config = Config()
    fonte = FonteFixtures(config)
    sc004 = next(p for p in ler_produtos(PRODUTOS_DEMO) if p.sku == "SC-004")
    r = fonte.coletar(sc004)
    av = avaliar_coleta(ResultadoColeta(r.produto, r.anuncios, r.avisos, r.cobertura, r.anuncios_listados,
                                        r.catalogos, ()), ler_autorizados(AUTORIZADOS_DEMO), config)
    assert av.referencia is None
    assert av.avisos == ("Loja oficial 4999 do vendedor SERRACLARA_OFICIAL não pôde ser confirmada como da marca",)
