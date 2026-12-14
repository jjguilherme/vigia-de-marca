"""Relatório (Excel + texto) com levantamentos montados à mão: cenários que a demo não tem."""

from datetime import datetime, timezone
from decimal import Decimal

import openpyxl
import pytest

from vigia.config import Config
from vigia.modelos import Anuncio, Autorizados, Produto, ResultadoColeta, Vendedor
from vigia.regras import avaliar_coleta
from vigia.relatorio.agregacao import COLUNAS_ANUNCIOS, COLUNAS_RESUMO, NAO_AVALIADO, NAO_COLETADO, montar_levantamento
from vigia.relatorio.excel import gerar_excel
from vigia.relatorio.texto import gerar_texto

AGORA = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
PRODUTO = Produto("Serra Clara", "SC-001", "7899000000010", "Shampoo Serra Clara Camomila 300ml", None, Decimal("39.90"))
TITULO_OK = "Shampoo Serra Clara Camomila 300ml"
AUT = Autorizados(seller_ids=frozenset({"1"}))


def _anuncio(item_id, titulo=TITULO_OK, preco="39.90", vendedor=None, **kw):
    campos = dict(
        item_id=item_id, sku=PRODUTO.sku, titulo=titulo, preco=None if preco is None else Decimal(preco),
        preco_original=None, moeda="BRL", condicao="new", permalink=f"https://x/{item_id}", status="active",
        catalog_product_id="MLB90000001", gtin=None, marca_atributo=None, vendidos=None, disponiveis=None,
        vendedor=vendedor or Vendedor(seller_id=1, nickname="OFICIAL", nivel="5_green", reputacao_coletada=True),
        origem="catalogo", coletado_em=AGORA,
    )
    campos.update(kw)
    return Anuncio(**campos)


def _levantamento(anuncios, autorizados=AUT, produto=PRODUTO, avisos=()):
    config = Config()
    r = ResultadoColeta(produto, tuple(anuncios), tuple(avisos), "catalogo", anuncios_listados=len(anuncios))
    return montar_levantamento(
        [(r, avaliar_coleta(r, autorizados, config))],
        fonte="demo", demo=False, coletado_em=AGORA, config=config, autorizados=autorizados,
    )


def _abas(lev, tmp_path):
    wb = openpyxl.load_workbook(gerar_excel(lev, tmp_path / "r.xlsx"))
    linhas = list(wb["Anuncios"].iter_rows())
    i = next(n for n, r in enumerate(linhas) if "Item" in [c.value for c in r])
    cab = [c.value for c in linhas[i]]
    assert tuple(cab) == COLUNAS_ANUNCIOS
    anuncios = {dict(zip(cab, r))["Item"].value: dict(zip(cab, r)) for r in linhas[i + 1 :]}
    resumo = {}
    cab = None
    for row in wb["Resumo"].iter_rows(values_only=True):
        if row[0] == "SKU":
            cab = row
        elif cab and row[0] is not None:
            resumo[row[0]] = dict(zip(cab, row))
    return wb, anuncios, resumo


# --- proteção contra fórmula no arquivo gerado ----------------------------------------------

HOSTIS = ['=HYPERLINK("http://evil","x")', "+55 11 9999", "-1+1", "@SUM(A1:A2)", "\t=1+1", "\r=1+1"]


@pytest.mark.parametrize("hostil", HOSTIS)
def test_titulo_e_nickname_hostis_nao_viram_formula_no_xlsx(tmp_path, hostil):
    vendedor = Vendedor(seller_id=9, nickname=hostil, nivel="5_green", reputacao_coletada=True)
    # Título hostil mas relevante (contém marca e termos), para aparecer com marcações.
    an = _anuncio("MLB1", titulo=hostil + " " + TITULO_OK, vendedor=vendedor)
    _, anuncios, _ = _abas(_levantamento([an]), tmp_path)
    linha = anuncios["MLB1"]
    for coluna, original in [("Título", hostil + " " + TITULO_OK), ("Vendedor (nickname)", hostil)]:
        celula = linha[coluna]
        assert celula.data_type == "s", coluna
        assert celula.value.startswith("'"), coluna
        assert celula.value[1:].strip() == original.strip(), coluna
    # O nickname hostil também entra no texto do motivo, que não começa com o caractere perigoso.
    assert linha["Motivos"].data_type == "s"


def test_sku_e_nome_de_produto_hostis_no_resumo(tmp_path):
    produto = Produto("Serra Clara", "=SKU()", None, "-Shampoo Serra Clara", "t", Decimal("10"))
    an = _anuncio("MLB1", titulo="Shampoo Serra Clara", sku="=SKU()")
    wb = openpyxl.load_workbook(gerar_excel(_levantamento([an], produto=produto), tmp_path / "r.xlsx"))
    valores = [c for r in wb["Resumo"].iter_rows() for c in r if isinstance(c.value, str)]
    assert all(c.data_type == "s" for c in valores)
    assert any(c.value == "'=SKU()" for c in valores)
    assert any(c.value == "'-Shampoo Serra Clara" for c in valores)


def test_aviso_hostil_na_aba_sobre(tmp_path):
    lev = _levantamento([_anuncio("MLB1")], avisos=["=1+1"])
    wb = openpyxl.load_workbook(gerar_excel(lev, tmp_path / "r.xlsx"))
    # Avisos ganham prefixo "SKU: ", então não podem iniciar fórmula; garante que nada virou fórmula.
    assert all(c.data_type != "f" for r in wb["Sobre a coleta"].iter_rows() for c in r)


def test_caractere_de_controle_no_titulo_nao_derruba_o_excel(tmp_path):
    an = _anuncio("MLB1", titulo="Shampoo Serra Clara\x0bCamomila 300ml")
    _, anuncios, _ = _abas(_levantamento([an]), tmp_path)
    assert "Shampoo Serra Clara" in anuncios["MLB1"]["Título"].value


# --- None -> "não coletado" -----------------------------------------------------------------


def _suspeito_sem_dados():
    # Suspeito por "used" (o único sinal avaliável), com tudo do vendedor e o link ausentes.
    return _anuncio(
        "MLB2", preco="10.00", condicao="used", permalink=None,
        vendedor=Vendedor(seller_id=7, reputacao_coletada=False),
    )


def test_none_vira_nao_coletado_no_excel(tmp_path):
    _, anuncios, _ = _abas(_levantamento([_suspeito_sem_dados()]), tmp_path)
    linha = {k: c.value for k, c in anuncios["MLB2"].items()}
    for coluna in ("Vendedor (nickname)", "Reputação", "MercadoLíder", "Vendas concluídas",
                   "Vendidos", "Disponíveis", "GTIN", "Marca (atributo)", "Link"):
        assert linha[coluna] == NAO_COLETADO, coluna
    assert linha["Anúncio suspeito, verificar"] == "sim"
    assert linha["Vendedor (id)"] == 7


def test_none_vira_nao_coletado_no_texto():
    texto = gerar_texto(_levantamento([_suspeito_sem_dados()]))
    linha = next(l for l in texto.splitlines() if "MLB2" in l)
    assert f"vendedor {NAO_COLETADO} (reputação: {NAO_COLETADO}) | {NAO_COLETADO}" in linha
    assert "None" not in texto


def test_preco_e_titulo_ausentes(tmp_path):
    sem_titulo = _anuncio("MLB3", titulo=None)
    sem_preco = _anuncio("MLB4", preco=None)
    _, anuncios, resumo = _abas(_levantamento([sem_titulo, sem_preco]), tmp_path)
    assert anuncios["MLB3"]["Título"].value == NAO_COLETADO
    assert anuncios["MLB3"]["Relevante"].value == "não"
    assert anuncios["MLB4"]["Preço"].value == NAO_COLETADO
    assert anuncios["MLB4"]["Abaixo da referência"].value == NAO_AVALIADO
    assert resumo["SC-001"]["Menor preço"] == NAO_COLETADO  # o único relevante não tem preço


def test_produto_sem_anuncios_nao_quebra_relatorio(tmp_path):
    lev = _levantamento([], avisos=["Anúncios do produto de catálogo MLB90000001 não coletados (HTTP 403)"])
    wb, anuncios, resumo = _abas(lev, tmp_path)
    assert anuncios == {}
    assert resumo["SC-001"]["Relevantes"] == 0
    assert resumo["SC-001"]["Menor preço"] == NAO_COLETADO
    textos = [c for r in wb["Sobre a coleta"].iter_rows(values_only=True) for c in r if c]
    assert "SC-001: Anúncios do produto de catálogo MLB90000001 não coletados (HTTP 403)" in textos
    assert "0 anúncios de 0 vendedores distintos" in gerar_texto(lev)


# --- lista de autorizados ausente e produto sem referência -----------------------------------


def test_sem_lista_de_autorizados_vira_nao_avaliado(tmp_path):
    lev = _levantamento([_anuncio("MLB1", vendedor=Vendedor(seller_id=5, reputacao_coletada=True))],
                        autorizados=None)
    _, anuncios, resumo = _abas(lev, tmp_path)
    assert anuncios["MLB1"]["Não autorizado"].value == NAO_AVALIADO
    assert resumo["SC-001"]["Não autorizados"] == NAO_AVALIADO
    assert resumo["TOTAL"]["Não autorizados"] == NAO_AVALIADO
    assert "vendedores autorizados: não avaliado (lista não fornecida)" in gerar_texto(lev)


def test_produto_sem_referencia_no_resumo_e_no_texto(tmp_path):
    produto = Produto("Serra Clara", "SC-004", None, "Shampoo Serra Clara", "t", None)
    an = _anuncio("MLB1", titulo="Shampoo Serra Clara", preco="1.00", sku="SC-004",
                  vendedor=Vendedor(seller_id=5, nivel=None, reputacao_coletada=True))
    lev = _levantamento([an], produto=produto)
    _, anuncios, resumo = _abas(lev, tmp_path)
    assert resumo["SC-004"]["Preço de referência"] == "sem referência"
    assert resumo["SC-004"]["Abaixo da referência"] == NAO_AVALIADO
    assert resumo["SC-004"]["Anúncios suspeitos, verificar"] == NAO_AVALIADO
    assert anuncios["MLB1"]["Anúncio suspeito, verificar"].value == NAO_AVALIADO
    assert anuncios["MLB1"]["Não autorizado"].value == "sim"
    assert "0 anúncios abaixo do preço de referência (1 produto sem referência não avaliado)" in gerar_texto(lev)


def test_colunas_do_resumo_sao_as_declaradas(tmp_path):
    _, _, resumo = _abas(_levantamento([_anuncio("MLB1")]), tmp_path)
    assert tuple(resumo["TOTAL"].keys()) == COLUNAS_RESUMO
