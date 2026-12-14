"""Passo 12g: planilha da v0.2 (Em resumo, Vendedores, Evidencias BPP, formatos, Brasília)."""

from datetime import datetime, timezone
from decimal import Decimal

import openpyxl
import pytest

from vigia.cli import AUTORIZADOS_DEMO, PRODUTOS_DEMO, executar_levantamento
from vigia.coleta.fonte_fixtures import FonteFixtures
from vigia.config import Config
from vigia.entrada import ler_autorizados, ler_produtos
from vigia.modelos import Anuncio, Autorizados, Produto, ResultadoColeta, Vendedor
from vigia.regras import avaliar_coleta
from vigia.relatorio.agregacao import AVISO_DEMO, COLUNAS_VENDEDORES, montar_levantamento
from vigia.relatorio.excel import (
    ABAS,
    COLUNAS_BPP,
    COLUNAS_DO_TITULAR,
    FORMATO_DATA,
    FORMATO_PERCENTUAL,
    FORMATO_PRECO,
    TIPOS_DE_INFRACAO,
    gerar_excel,
)

MOMENTO = datetime(2026, 12, 14, 13, 32, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def wb(tmp_path_factory):
    config = Config()
    lev = executar_levantamento(
        ler_produtos(PRODUTOS_DEMO), ler_autorizados(AUTORIZADOS_DEMO), FonteFixtures(config), config, demo=True
    )
    destino = tmp_path_factory.mktemp("xlsx") / "demo.xlsx"
    return openpyxl.load_workbook(gerar_excel(lev, destino))


def _tabela(ws, primeira_coluna):
    """(cabeçalho, linhas como dict de células), achando o cabeçalho pelo nome da 1ª coluna."""
    linhas = list(ws.iter_rows())
    i = next(n for n, r in enumerate(linhas) if r[0].value == primeira_coluna)
    cab = [c.value for c in linhas[i]]
    return cab, [dict(zip(cab, r)) for r in linhas[i + 1 :] if r[0].value is not None], i + 1


def _textos(ws):
    return [c.value for r in ws.iter_rows() for c in r if isinstance(c.value, str)]


def test_ordem_das_abas_e_faixa_de_demo(wb):
    assert tuple(wb.sheetnames) == ABAS == ("Resumo", "Anuncios", "Vendedores", "Evidencias BPP", "Sobre a coleta")
    for ws in wb:
        assert ws["A1"].value == AVISO_DEMO, ws.title


def test_bloco_em_resumo_no_topo(wb):
    ws = wb["Resumo"]
    assert ws["A3"].value == "Em resumo"
    assert ws["A4"].value.startswith("Analisamos 5 produtos da marca Serra Clara")
    assert ws["A5"].value == "Encontramos 15 anúncios desses produtos, de 6 vendedores diferentes."
    textos = _textos(ws)
    assert "Estes são sinais para verificação, não acusações." in textos
    # A tabela continua abaixo, com a linha TOTAL.
    _, linhas, _ = _tabela(ws, "SKU")
    assert [l["SKU"].value for l in linhas] == ["SC-001", "SC-002", "SC-003", "SC-004", "SC-005", "TOTAL"]


def test_formatos_de_preco_percentual_e_data(wb):
    _, linhas, _ = _tabela(wb["Resumo"], "SKU")
    assert linhas[0]["Preço de referência"].number_format == FORMATO_PRECO
    _, anuncios, _ = _tabela(wb["Anuncios"], "Anúncio suspeito, verificar")
    a102 = next(l for l in anuncios if l["Item"].value == "MLB5000000102")
    assert a102["Preço"].value == pytest.approx(37.91) and a102["Preço"].number_format == FORMATO_PRECO
    assert isinstance(a102["Coletado em (Brasília)"].value, datetime)
    assert a102["Coletado em (Brasília)"].number_format == FORMATO_DATA
    _, vendedores, _ = _tabela(wb["Vendedores"], "Posição")
    dif = vendedores[0]["Maior diferença abaixo da referência (%)"]
    assert dif.number_format == FORMATO_PERCENTUAL and dif.value == pytest.approx(0.624, abs=0.001)


def test_congelamento_da_aba_anuncios_em_h(wb):
    ws = wb["Anuncios"]
    _, _, linha_cab = _tabela(ws, "Anúncio suspeito, verificar")
    assert ws.freeze_panes == f"H{linha_cab + 1}"


def test_aba_vendedores(wb):
    cab, linhas, _ = _tabela(wb["Vendedores"], "Posição")
    assert tuple(cab) == COLUNAS_VENDEDORES
    assert [l["Vendedor"].value for l in linhas] == [
        "PROMO_IMPORTS", "LOJA_NOVA_2026", "MEGA_OFERTAS_BR", "id 900006", "BELEZA_DISTRIBUIDORA",
        "SERRACLARA_OFICIAL",
    ]
    assert [l["Posição"].value for l in linhas] == [1, 2, 3, 4, 5, 6]


def test_aba_bpp(wb):
    ws = wb["Evidencias BPP"]
    textos = _textos(ws)
    assert any("NÃO é uma denúncia" in t for t in textos)
    assert any(t.startswith("Não envie estes anúncios ao Mercado Livre") for t in textos)
    assert any("Colunas provisórias" in t for t in textos)
    cab, linhas, _ = _tabela(ws, "Nº")
    assert tuple(cab) == COLUNAS_BPP
    assert len(linhas) == 5
    assert {l["ID do anúncio"].value[-3:] for l in linhas} == {"104", "106", "202", "401", "502"}
    for l in linhas:
        for coluna in COLUNAS_DO_TITULAR:
            assert l[coluna].value is None, coluna
        assert l["Link"].data_type == "s" and l["Link"].hyperlink is None
    l106 = next(l for l in linhas if l["ID do anúncio"].value.endswith("106"))
    assert l106["Sinais observados"].value == (
        'preço 62,4% abaixo da referência; reputação baixa (Laranja); poucas vendas do vendedor (3 concluídas); '
        'título não contém a marca; termo "similar" no título'
    )
    assert l106["Produto (SKU – nome)"].value == "SC-001 – Shampoo Serra Clara Camomila 300ml"
    assert l106["Vendedor autorizado?"].value == "não"
    l401 = next(l for l in linhas if l["ID do anúncio"].value.endswith("401"))
    assert "preço extremo (menos de 30% da referência)" in l401["Sinais observados"].value
    assert l401["Preço de referência e fonte"].value.startswith("R$ 59,90 – Referência estimada")


def test_bpp_validacao_estatica_na_coluna_do_tipo(wb):
    ws = wb["Evidencias BPP"]
    [dv] = ws.data_validations.dataValidation
    assert dv.type == "list"
    assert dv.formula1 == '"' + ",".join(TIPOS_DE_INFRACAO) + '"'
    _, _, linha_cab = _tabela(ws, "Nº")
    coluna = openpyxl.utils.get_column_letter(COLUNAS_BPP.index("Tipo de infração escolhido") + 1)
    assert str(dv.sqref) == f"{coluna}{linha_cab + 1}:{coluna}{linha_cab + 5}"


def test_sobre_a_coleta_explica_o_que_mudou(wb):
    ws = wb["Sobre a coleta"]
    chaves = [r[0].value for r in ws.iter_rows()]
    for chave in ("Data da coleta (Brasília)", "Vínculo com o produto", "Como os termos são procurados",
                  "Referência estimada", "Arredondamento", "Fuso horário", "Reputação (do melhor para o pior)",
                  "Preço extremo", "Lista de termos suspeitos"):
        assert chave in chaves, chave


# --- proteção contra fórmula nas abas novas --------------------------------------------------

PRODUTO = Produto("=Marca", "SC-001", "7899000000010", "Shampoo Marca Camomila", None, Decimal("40.00"))


def test_texto_hostil_nas_abas_novas_nao_vira_formula(tmp_path):
    config = Config(regras=Config().regras.__class__(termos_suspeitos=("=1+1", "similar")))
    vendedor = Vendedor(seller_id=9, nickname="=1+1", nivel=None, transacoes_concluidas=0, reputacao_coletada=True)
    an = Anuncio(
        item_id="MLB1", sku="SC-001", titulo="=1+1 Shampoo Marca Camomila similar", preco=Decimal("10.00"),
        preco_original=None, moeda="BRL", condicao="new", permalink="=HYPERLINK(\"http://x\")", status="active",
        catalog_product_id=None, gtin="7899000000010", marca_atributo=None, vendidos=None, disponiveis=None,
        vendedor=vendedor, origem="catalogo", coletado_em=datetime(2026, 12, 14, tzinfo=timezone.utc),
    )
    r = ResultadoColeta(PRODUTO, (an,), (), "catalogo", 1)
    aut = Autorizados()
    lev = montar_levantamento([(r, avaliar_coleta(r, aut, config))], fonte="demo", demo=False,
                              coletado_em=datetime(2026, 12, 14, tzinfo=timezone.utc), config=config,
                              autorizados=aut)
    wb = openpyxl.load_workbook(gerar_excel(lev, tmp_path / "h.xlsx"))
    for nome in ABAS:
        for row in wb[nome].iter_rows():
            for c in row:
                assert c.data_type != "f", (nome, c.coordinate, c.value)
    _, linhas, _ = _tabela(wb["Evidencias BPP"], "Nº")
    assert linhas[0]["Link"].value == "'=HYPERLINK(\"http://x\")"
    assert linhas[0]["Título"].value == "'=1+1 Shampoo Marca Camomila similar"
    _, vendedores, _ = _tabela(wb["Vendedores"], "Posição")
    assert vendedores[0]["Vendedor"].value == "'=1+1"
    textos = _textos(wb["Resumo"])
    assert any(t.startswith("Analisamos 1 produto da marca =Marca") for t in textos)  # no meio do texto: seguro
    assert "'Marca: =Marca" not in textos and "Marca: =Marca" in textos


def test_bpp_vazia_ainda_abre(tmp_path):
    config = Config()
    r = ResultadoColeta(PRODUTO, (), (), "catalogo", 0)
    lev = montar_levantamento([(r, avaliar_coleta(r, None, config))], fonte="demo", demo=False,
                              coletado_em=datetime(2026, 12, 14, tzinfo=timezone.utc), config=config,
                              autorizados=None)
    wb = openpyxl.load_workbook(gerar_excel(lev, tmp_path / "v.xlsx"))
    _, linhas, _ = _tabela(wb["Evidencias BPP"], "Nº")
    assert linhas == []
    assert "Nenhum anúncio tem sinais que mereçam verificação." in _textos(wb["Resumo"])
