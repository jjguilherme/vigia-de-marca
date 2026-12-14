from datetime import datetime, timezone
from decimal import Decimal

import pytest

from vigia.config import Config, ConfigRegras
from vigia.modelos import Anuncio, Autorizados, Produto, ResultadoColeta, Vendedor
from vigia.regras import ABAIXO_DA_REFERENCIA, NAO_AUTORIZADO, SUSPEITA_FALSIFICACAO, aplicar_regras, avaliar_coleta, brl

CFG = ConfigRegras()
AUT = Autorizados(seller_ids=frozenset({"1"}), nicknames=frozenset({"beleza"}))
BOM = Vendedor(seller_id=2, nickname="X", nivel="5_green", transacoes_concluidas=1000, reputacao_coletada=True)
SEM_REP = Vendedor(seller_id=3, nickname="NOVA", nivel=None, transacoes_concluidas=50, reputacao_coletada=True)
NAO_COLETADO = Vendedor(seller_id=4, reputacao_coletada=False)


def _produto(ref):
    return Produto("M", "S", None, "P", "p", None if ref is None else Decimal(ref))


def _anuncio(preco, vendedor=BOM, condicao="new", vendidos=None):
    return Anuncio(
        item_id="MLB1", sku="S", titulo="t", preco=None if preco is None else Decimal(preco),
        preco_original=None, moeda="BRL", condicao=condicao, permalink=None, status="active",
        catalog_product_id=None, gtin=None, marca_atributo=None, vendidos=vendidos, disponiveis=None,
        vendedor=vendedor, origem="catalogo", coletado_em=datetime.now(timezone.utc),
    )


def _regras(preco, ref="39.90", autorizados=AUT, **kw):
    marcacoes, nao_avaliadas = aplicar_regras(_anuncio(preco, **kw), _produto(ref), autorizados, CFG)
    return {m.regra for m in marcacoes}, set(nao_avaliadas)


@pytest.mark.parametrize(
    "preco, abaixo",
    [("39.90", False), ("37.905", False), ("37.91", False), ("37.90", True)],
)
def test_borda_abaixo_da_referencia(preco, abaixo):
    regras, _ = _regras(preco)
    assert (ABAIXO_DA_REFERENCIA in regras) is abaixo


def test_borda_60_por_cento():
    assert SUSPEITA_FALSIFICACAO not in _regras("25.74", ref="42.90", condicao="used")[0]
    assert SUSPEITA_FALSIFICACAO in _regras("25.73", ref="42.90", condicao="used")[0]


def test_referencia_ausente():
    regras, nao_avaliadas = _regras("1.00", ref=None, vendedor=SEM_REP)
    assert regras == {NAO_AUTORIZADO}
    assert nao_avaliadas == {ABAIXO_DA_REFERENCIA, SUSPEITA_FALSIFICACAO}


def test_sem_reputacao_e_sinal():
    assert SUSPEITA_FALSIFICACAO in _regras("20.00", vendedor=SEM_REP)[0]


def test_reputacao_nao_coletada_nao_e_sinal():
    assert SUSPEITA_FALSIFICACAO not in _regras("20.00", vendedor=NAO_COLETADO)[0]


def test_usado_e_sinal():
    assert SUSPEITA_FALSIFICACAO in _regras("20.00", condicao="used")[0]


def test_poucas_vendas_no_anuncio_e_sinal():
    assert SUSPEITA_FALSIFICACAO in _regras("20.00", vendidos=3)[0]


def test_sem_sinal_nao_e_suspeita():
    assert SUSPEITA_FALSIFICACAO not in _regras("20.00")[0]


def test_lista_de_autorizados_ausente():
    regras, nao_avaliadas = _regras("39.90", autorizados=None)
    assert NAO_AUTORIZADO not in regras
    assert NAO_AUTORIZADO in nao_avaliadas


def test_autorizado_por_id_e_por_nickname_sem_caixa():
    assert NAO_AUTORIZADO not in _regras("39.90", vendedor=Vendedor(seller_id=1))[0]
    assert NAO_AUTORIZADO not in _regras("39.90", vendedor=Vendedor(seller_id=9, nickname="BeLeZa"))[0]
    assert NAO_AUTORIZADO in _regras("39.90", vendedor=Vendedor(seller_id=9, nickname="outro"))[0]


# --- bordas complementares -------------------------------------------------------------------


def test_preco_igual_a_referencia_nao_marca_nada_mesmo_com_sinais():
    regras, nao_avaliadas = _regras("39.90", vendedor=SEM_REP, condicao="used")
    assert regras == {NAO_AUTORIZADO}
    assert nao_avaliadas == set()


def test_preco_ausente_nao_avalia_regras_de_preco():
    regras, nao_avaliadas = _regras(None, vendedor=SEM_REP, condicao="used")
    assert ABAIXO_DA_REFERENCIA not in regras and SUSPEITA_FALSIFICACAO not in regras
    assert nao_avaliadas == {ABAIXO_DA_REFERENCIA, SUSPEITA_FALSIFICACAO}


def test_reputacao_baixa_e_sinal():
    laranja = Vendedor(seller_id=5, nivel="2_orange", transacoes_concluidas=500, reputacao_coletada=True)
    amarelo = Vendedor(seller_id=5, nivel="3_yellow", transacoes_concluidas=500, reputacao_coletada=True)
    assert SUSPEITA_FALSIFICACAO in _regras("20.00", vendedor=laranja)[0]
    assert SUSPEITA_FALSIFICACAO not in _regras("20.00", vendedor=amarelo)[0]


def test_poucas_vendas_do_vendedor_quando_anuncio_nao_informa():
    poucas = Vendedor(seller_id=5, nivel="5_green", transacoes_concluidas=9, reputacao_coletada=True)
    dez = Vendedor(seller_id=5, nivel="5_green", transacoes_concluidas=10, reputacao_coletada=True)
    assert SUSPEITA_FALSIFICACAO in _regras("20.00", vendedor=poucas)[0]
    assert SUSPEITA_FALSIFICACAO not in _regras("20.00", vendedor=dez)[0]  # min_vendas é estrito


def test_vendidos_do_anuncio_tem_prioridade_sobre_transacoes_do_vendedor():
    poucas = Vendedor(seller_id=5, nivel="5_green", transacoes_concluidas=2, reputacao_coletada=True)
    assert SUSPEITA_FALSIFICACAO not in _regras("20.00", vendedor=poucas, vendidos=50)[0]


def test_reputacao_nao_coletada_com_dados_residuais_nao_e_sinal():
    # Nem nível nem transações contam se a reputação não foi coletada (S4).
    v = Vendedor(seller_id=4, nivel=None, transacoes_concluidas=0, reputacao_coletada=False)
    assert SUSPEITA_FALSIFICACAO not in _regras("20.00", vendedor=v)[0]


def test_condicao_ausente_nao_e_sinal():
    assert SUSPEITA_FALSIFICACAO not in _regras("20.00", condicao=None)[0]


def test_vendedor_sem_id_nem_nickname_nao_avalia_autorizacao():
    regras, nao_avaliadas = _regras("39.90", vendedor=Vendedor(seller_id=None))
    assert NAO_AUTORIZADO not in regras
    assert NAO_AUTORIZADO in nao_avaliadas


def test_lista_de_autorizados_vazia_marca_todos():
    assert NAO_AUTORIZADO in _regras("39.90", autorizados=Autorizados())[0]


def test_motivo_mostra_limite_arredondado_para_cima():
    # Limite exato 37,905: exibido 37,91; 37,90 marca e 37,91 não.
    marcacoes, _ = aplicar_regras(_anuncio("37.90"), _produto("39.90"), AUT, CFG)
    [abaixo] = [m for m in marcacoes if m.regra == ABAIXO_DA_REFERENCIA]
    assert "limite R$ 37,91" in abaixo.motivo
    assert ABAIXO_DA_REFERENCIA not in _regras("37.91")[0]


def test_limite_de_suspeita_exato_continua_igual():
    # 42,90 × 0,60 = 25,74 (exato): 25,73 marca, 25,74 não.
    marcacoes, _ = aplicar_regras(_anuncio("25.73", vendedor=SEM_REP), _produto("42.90"), AUT, CFG)
    [susp] = [m for m in marcacoes if m.regra == SUSPEITA_FALSIFICACAO]
    assert "(R$ 25,74)" in susp.motivo
    assert SUSPEITA_FALSIFICACAO not in _regras("25.74", ref="42.90", vendedor=SEM_REP)[0]


@pytest.mark.parametrize(
    "valor, limite, esperado",
    [("37.905", True, "R$ 37,91"), ("37.901", True, "R$ 37,91"), ("37.90", True, "R$ 37,90"),
     ("37.905", False, "R$ 37,91"), ("37.904", False, "R$ 37,90"), ("10", False, "R$ 10,00")],
)
def test_brl(valor, limite, esperado):
    assert brl(Decimal(valor), limite=limite) == esperado


def test_descartado_por_relevancia_nao_recebe_regras():
    produto = Produto("Serra Clara", "S", None, "Shampoo Serra Clara", "t", Decimal("39.90"))
    an = _anuncio("1.00", vendedor=SEM_REP)
    an = Anuncio(**{**an.__dict__, "titulo": "Shampoo genérico"})
    [av] = avaliar_coleta(ResultadoColeta(produto, (an,), (), "catalogo"), AUT, Config()).avaliados
    assert av.relevante is False and av.marcacoes == () and av.motivo_descarte
