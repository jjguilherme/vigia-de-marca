"""Passo 12f: agregação (ranking, frases do "Em resumo", para_verificar) e texto da v0.2."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from vigia.cli import AUTORIZADOS_DEMO, PRODUTOS_DEMO, executar_levantamento
from vigia.coleta.fonte_fixtures import FonteFixtures
from vigia.config import Config
from vigia.entrada import ler_autorizados, ler_produtos
from vigia.modelos import Anuncio, Autorizados, LojaOficial, Produto, ResultadoColeta, Vendedor
from vigia.regras import avaliar_coleta
from vigia.relatorio.agregacao import (
    COLUNAS_ANUNCIOS,
    COLUNAS_RESUMO,
    COLUNAS_VENDEDORES,
    linha_anuncio,
    linha_resumo,
    linha_vendedor,
    montar_levantamento,
)
from vigia.relatorio.texto import gerar_texto

MOMENTO = datetime(2026, 12, 14, 13, 32, tzinfo=timezone.utc)  # 10:32 em Brasília


@pytest.fixture(scope="module")
def lev():
    config = Config()
    lev = executar_levantamento(
        ler_produtos(PRODUTOS_DEMO), ler_autorizados(AUTORIZADOS_DEMO), FonteFixtures(config), config, demo=True
    )
    return replace(lev, coletado_em=MOMENTO)


def _por_item(lev):
    return {a.anuncio.item_id[-3:]: a for a in lev.avaliados}


# --- totais e ranking (seção C) --------------------------------------------------------------


def test_totais_novos(lev):
    assert lev.termo_suspeito == 1
    assert lev.produtos_referencia_estimada == lev.produtos_referencia_loja == 1
    assert lev.produtos_referencia_mediana == 0 and lev.produtos_sem_referencia == 0
    assert {a.anuncio.item_id[-3:] for a in lev.para_verificar} == {"104", "106", "202", "401", "502"}


def test_ranking_de_vendedores(lev):
    ranking = [(v.nome, v.suspeitos, v.termo, v.nao_autorizados, v.abaixo) for v in lev.ranking_vendedores()]
    assert ranking == [
        ("PROMO_IMPORTS", 2, 1, 2, 2),
        ("LOJA_NOVA_2026", 2, 0, 2, 2),
        ("MEGA_OFERTAS_BR", 1, 0, 4, 4),
        ("id 900006", 0, 0, 1, 1),
        ("BELEZA_DISTRIBUIDORA", 0, 0, 0, 0),
        ("SERRACLARA_OFICIAL", 0, 0, 0, 0),
    ]


def test_linha_do_vendedor(lev):
    primeiro = lev.ranking_vendedores()[0]
    linha = dict(zip(COLUNAS_VENDEDORES, linha_vendedor(1, primeiro)))
    assert linha["Posição"] == 1 and linha["id"] == 900005
    assert linha["Autorizado"] == "não"
    assert linha["Reputação"] == "Laranja (baixa)"
    assert linha["MercadoLíder"] == "Não é MercadoLíder"
    # 106: (39,90 − 15,00) / 39,90 = 62,4%
    assert linha["Maior diferença abaixo da referência (%)"].quantize(Decimal("0.001")) == Decimal("0.624")
    assert linha["SKUs"] == "SC-001, SC-002"
    assert linha["IDs"] == "MLB5000000106, MLB5000000202"
    oficial = dict(zip(COLUNAS_VENDEDORES, linha_vendedor(6, lev.ranking_vendedores()[-1])))
    assert oficial["Autorizado"] == "sim" and oficial["Maior diferença abaixo da referência (%)"] == ""


def test_para_verificar_segue_o_ranking(lev):
    assert [a.anuncio.item_id[-3:] for a in lev.para_verificar] == ["106", "202", "104", "502", "401"]


# --- frases do "Em resumo" -------------------------------------------------------------------


def test_frases_resumo_da_demo(lev):
    frases = lev.frases_resumo()
    assert frases[:6] == [
        "Analisamos 5 produtos da marca Serra Clara no Mercado Livre em 14/12/2026 às 10:32 (horário de Brasília).",
        "Encontramos 15 anúncios desses produtos, de 6 vendedores diferentes.",
        "9 anúncios estão abaixo do preço de referência. Em 1 produto a planilha não trazia preço, e usamos "
        "como referência estimada o preço da loja oficial.",
        "9 anúncios são de 4 vendedores que não estão na sua lista de autorizados.",
        "5 anúncios têm sinais que merecem verificação: preço muito abaixo da referência junto com outro sinal "
        "(4), preço extremo, menos de 30% da referência (1), ou termos como 'similar' e 'réplica' no título (1). "
        "Eles estão na aba 'Evidencias BPP'.",
        "1 anúncio encontrado não parecia ser o produto e ficou de fora da contagem.",
    ]
    assert frases[6].startswith("Cobertura:")
    assert frases[-1] == "Estes são sinais para verificação, não acusações."
    assert not any(f.startswith(("SKU", "TOTAL", "SC-")) for f in frases)


def test_frases_sem_lista_de_autorizados(lev):
    frases = replace(lev, autorizados=None).frases_resumo()
    assert "A lista de vendedores autorizados não foi informada, então quem está fora dela não foi verificado." in frases


# --- colunas ---------------------------------------------------------------------------------


def test_colunas_novas_da_aba_anuncios(lev):
    an = _por_item(lev)
    ref = {p.produto.sku: p.referencia for p in lev.produtos}
    linha = lambda n: dict(zip(COLUNAS_ANUNCIOS, linha_anuncio(an[n], ref[an[n].anuncio.sku])))
    l106, l401, l202, l991 = linha("106"), linha("401"), linha("202"), linha("991")
    assert COLUNAS_ANUNCIOS[:4] == ("Anúncio suspeito, verificar", "Termo suspeito", "Não autorizado",
                                    "Abaixo da referência")
    assert l106["Termo suspeito"] == "sim"
    assert l106["Vínculo"] == "Produto de catálogo confirmado" and l106["Título contém a marca"] == "não"
    assert l106["Fonte da referência"] == "Tabela da marca (CSV)"
    assert l401["Fonte da referência"] == "Referência estimada: menor preço da loja oficial (1 anúncio)"
    assert l401["Preço de referência"] == Decimal("59.90")
    assert l202["Condição"] == "Usado" and l202["Status"] == "Ativo" and l202["Origem"] == "Catálogo"
    assert l991["Vínculo"] == "" and l991["Termo suspeito"] == "descartado"
    assert linha("101")["Loja oficial"] == 4999 and l202["Loja oficial"] == ""
    # Excel não guarda fuso: datetime sem tzinfo, já 3 horas antes do UTC.
    coletado = l106["Coletado em (Brasília)"]
    utc = an["106"].anuncio.coletado_em.astimezone(timezone.utc).replace(tzinfo=None)
    assert coletado.tzinfo is None and coletado == utc - timedelta(hours=3)


def test_resumo_traz_fonte_e_termo(lev):
    linhas = {p.produto.sku: dict(zip(COLUNAS_RESUMO, linha_resumo(p, lev.autorizados, lev.config)))
              for p in lev.produtos}
    assert linhas["SC-004"]["Fonte da referência"].startswith("Referência estimada: menor preço da loja oficial")
    assert linhas["SC-001"]["Com termo suspeito no título"] == 1
    assert linhas["SC-001"]["Cobertura"] == "Somente catálogo"


def test_termos_vazios_viram_nao_avaliado_no_resumo_e_no_texto():
    config = Config(regras=replace(Config().regras, termos_suspeitos=()))
    lev = executar_levantamento(
        ler_produtos(PRODUTOS_DEMO), ler_autorizados(AUTORIZADOS_DEMO), FonteFixtures(config), config, demo=True
    )
    linha = dict(zip(COLUNAS_RESUMO, linha_resumo(lev.produtos[0], lev.autorizados, lev.config)))
    assert linha["Com termo suspeito no título"] == "não avaliado"
    assert "termos suspeitos no título: não avaliado" in gerar_texto(lev)


# --- loja oficial fora da lista: aviso "confirmar" em todas as saídas ------------------------

PRODUTO = Produto("Serra Clara", "SC-004", None, "Mascara Capilar Serra Clara Argan 250g", "mascara", None)
OFICIAL = Vendedor(seller_id=1, nickname="SC_OFICIAL", nivel="5_green", transacoes_concluidas=999,
                   reputacao_coletada=True)


def _an(item, preco, vendedor=OFICIAL, loja=4999):
    return Anuncio(
        item_id=item, sku="SC-004", titulo="Máscara Capilar Serra Clara Argan 250g", preco=Decimal(preco),
        preco_original=None, moeda="BRL", condicao="new", permalink=None, status="active",
        catalog_product_id=None, gtin=None, marca_atributo=None, vendidos=None, disponiveis=None,
        vendedor=vendedor, origem="catalogo", coletado_em=MOMENTO, loja_oficial_id=loja,
    )


def test_loja_fora_da_lista_aparece_com_confirmar():
    config = Config()
    aut = Autorizados(seller_ids=frozenset({"2"}))
    r = ResultadoColeta(PRODUTO, (_an("MLB1", "59.90"),), (), "catalogo", 1, (), (LojaOficial(4999, "Serra Clara", 1),))
    lev = montar_levantamento([(r, avaliar_coleta(r, aut, config))], fonte="demo", demo=False,
                              coletado_em=MOMENTO, config=config, autorizados=aut)
    linha = dict(zip(COLUNAS_RESUMO, linha_resumo(lev.produtos[0], aut, config)))
    assert linha["Fonte da referência"].endswith(" – confirmar")
    aviso = ("SC-004: Referência estimada pela loja oficial Serra Clara (vendedor SC_OFICIAL), que não está na "
             "sua lista de autorizados: confirme se esse vendedor é da marca")
    assert aviso in lev.avisos
    assert f"Atenção: {aviso}." in lev.frases_resumo()
    assert f"Atenção: {aviso}." in gerar_texto(lev)


# --- texto -----------------------------------------------------------------------------------


def test_texto_da_demo(lev):
    texto = gerar_texto(lev)
    for trecho in (
        "Levantamento Mercado Livre: Serra Clara (14/12/2026 10:32, horário de Brasília)",
        "- 15 anúncios de 6 vendedores distintos;",
        "- 9 anúncios abaixo do preço de referência (1 produto com referência estimada pelo preço da loja oficial);",
        "- 9 anúncios de 4 vendedores fora da lista de autorizados;",
        "- 1 anúncio com termo suspeito no título;",
        "- 5 anúncios suspeitos, verificar.",
        "1 anúncio descartado por não corresponder ao produto",
        "Os 5 anúncios com sinais para verificação estão na aba 'Evidencias BPP'",
        "O Vigia de Marca não envia nada ao Mercado Livre.",
        "(reputação: Laranja (baixa))",
    ):
        assert trecho in texto, trecho
    assert "Atenção:" not in texto
