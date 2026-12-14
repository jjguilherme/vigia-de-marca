from decimal import Decimal

import pytest

from vigia.cli import AUTORIZADOS_DEMO, PRODUTOS_DEMO
from vigia.entrada import ErroEntrada, ler_autorizados, ler_produtos

CABECALHO = "marca,sku,ean,nome_produto,termo_busca,preco_referencia\n"


def _csv(tmp_path, conteudo, encoding="utf-8"):
    arq = tmp_path / "p.csv"
    arq.write_text(conteudo, encoding=encoding)
    return arq


def test_csv_da_demo_carrega_5_produtos():
    produtos = ler_produtos(PRODUTOS_DEMO)
    assert [p.sku for p in produtos] == ["SC-001", "SC-002", "SC-003", "SC-004", "SC-005"]
    assert produtos[0].preco_referencia == Decimal("39.90")
    assert produtos[3].preco_referencia is None
    assert produtos[4].ean is None and produtos[4].termo_busca == "kit serra clara camomila"


def test_autorizados_da_demo():
    a = ler_autorizados(AUTORIZADOS_DEMO)
    assert a.seller_ids == frozenset({"900001"})
    assert a.nicknames == frozenset({"beleza_distribuidora"})


def test_ponto_e_virgula_bom_e_preco_com_virgula(tmp_path):
    conteudo = "marca;sku;ean;nome_produto;termo_busca;preco_referencia\nX;A1;7899000000010;Prod;;39,90\n"
    arq = _csv(tmp_path, conteudo, encoding="utf-8-sig")
    [p] = ler_produtos(arq)
    assert p.preco_referencia == Decimal("39.90")
    assert p.ean == "7899000000010"


def test_ean_notacao_cientifica_da_erro_com_linha(tmp_path):
    arq = _csv(tmp_path, CABECALHO + "X,A1,7.899E+12,Prod,,10\n")
    with pytest.raises(ErroEntrada, match="linha 2.*notação científica"):
        ler_produtos(arq)


def test_sku_repetido(tmp_path):
    arq = _csv(tmp_path, CABECALHO + "X,A1,,Prod,t,10\nX,A1,,Prod,t,10\n")
    with pytest.raises(ErroEntrada, match="linha 3.*repetido"):
        ler_produtos(arq)


def test_sem_ean_nem_termo(tmp_path):
    arq = _csv(tmp_path, CABECALHO + "X,A1,,Prod,,10\n")
    with pytest.raises(ErroEntrada, match="linha 2.*ean ou termo_busca"):
        ler_produtos(arq)


def test_preco_invalido(tmp_path):
    arq = _csv(tmp_path, CABECALHO + "X,A1,,Prod,t,abc\n")
    with pytest.raises(ErroEntrada, match="linha 2"):
        ler_produtos(arq)


# --- bordas complementares -------------------------------------------------------------------


def test_csv_em_cp1252_da_erro_amigavel(tmp_path):
    arq = _csv(tmp_path, CABECALHO + "X,A1,,Óleo,t,10\n", encoding="cp1252")
    with pytest.raises(ErroEntrada, match="UTF-8"):
        ler_produtos(arq)


def test_colunas_ausentes(tmp_path):
    arq = _csv(tmp_path, "marca,sku,nome_produto\nX,A1,Prod\n")
    with pytest.raises(ErroEntrada, match="colunas ausentes: ean, termo_busca, preco_referencia"):
        ler_produtos(arq)


def test_cabecalho_com_caixa_e_espacos(tmp_path):
    arq = _csv(tmp_path, " Marca , SKU ,EAN,Nome_Produto,termo_busca,Preco_Referencia\nX,A1,,Prod,t,10\n")
    [p] = ler_produtos(arq)
    assert p.sku == "A1" and p.preco_referencia == Decimal("10")


def test_mais_de_uma_marca(tmp_path):
    arq = _csv(tmp_path, CABECALHO + "X,A1,,Prod,t,10\nY,A2,,Prod,t,10\n")
    with pytest.raises(ErroEntrada, match="única marca"):
        ler_produtos(arq)


def test_ean_com_zeros_a_esquerda_fica_texto(tmp_path):
    [p] = ler_produtos(_csv(tmp_path, CABECALHO + "X,A1,00012345,Prod,,10\n"))
    assert p.ean == "00012345"


@pytest.mark.parametrize("ean", ["789900000001X", "1234567", "123456789012345"])
def test_ean_invalido(tmp_path, ean):
    with pytest.raises(ErroEntrada, match="linha 2.*EAN inválido"):
        ler_produtos(_csv(tmp_path, CABECALHO + f"X,A1,{ean},Prod,,10\n"))


@pytest.mark.parametrize("bruto, esperado", [("R$ 1.234,56", "1234.56"), ("39.90", "39.90"), ("", None)])
def test_formatos_de_preco(tmp_path, bruto, esperado):
    [p] = ler_produtos(_csv(tmp_path, CABECALHO + f'X,A1,,Prod,t,"{bruto}"\n'))
    assert p.preco_referencia == (None if esperado is None else Decimal(esperado))


@pytest.mark.parametrize("bruto", ["0", "-10", "NaN", "Infinity"])
def test_preco_nao_positivo_ou_nao_finito(tmp_path, bruto):
    with pytest.raises(ErroEntrada, match="linha 2"):
        ler_produtos(_csv(tmp_path, CABECALHO + f"X,A1,,Prod,t,{bruto}\n"))


def test_preco_com_milhar_americano_nao_vira_valor_errado(tmp_path):
    arq = _csv(tmp_path, CABECALHO + 'X,A1,,Prod,t,"1,234.56"\n')
    try:
        [p] = ler_produtos(arq)
    except ErroEntrada:
        return
    assert p.preco_referencia == Decimal("1234.56")


def test_linhas_em_branco_sao_ignoradas_e_numero_da_linha_e_do_arquivo(tmp_path):
    arq = _csv(tmp_path, CABECALHO + "X,A1,,Prod,t,10\n,,,,,\n\nX,A2,,Prod,,10\n")
    with pytest.raises(ErroEntrada, match="linha 5.*ean ou termo_busca"):
        ler_produtos(arq)


def test_autorizados_seller_id_invalido(tmp_path):
    arq = tmp_path / "a.csv"
    arq.write_text("seller_id,nickname\n9000x1,\n", encoding="utf-8")
    with pytest.raises(ErroEntrada, match="linha 2.*seller_id inválido"):
        ler_autorizados(arq)


def test_autorizados_sem_coluna_reconhecida(tmp_path):
    arq = tmp_path / "a.csv"
    arq.write_text("vendedor\nX\n", encoding="utf-8")
    with pytest.raises(ErroEntrada, match="seller_id ou nickname"):
        ler_autorizados(arq)


def test_arquivo_inexistente_e_vazio(tmp_path):
    with pytest.raises(ErroEntrada, match="não encontrado"):
        ler_produtos(tmp_path / "nao_existe.csv")
    with pytest.raises(ErroEntrada, match="vazio"):
        ler_produtos(_csv(tmp_path, "\n\n"))
