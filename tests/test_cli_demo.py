
import openpyxl
import pytest

from vigia.cli import main
from vigia.relatorio.agregacao import NAO_COLETADO, COLUNAS_ANUNCIOS
from vigia.relatorio.excel import celula_segura



@pytest.fixture
def demo(tmp_path, capsys):
    assert main(["demo", "--saida", str(tmp_path)]) == 0
    [xlsx] = tmp_path.glob("*.xlsx")
    [txt] = tmp_path.glob("*.txt")
    return xlsx, txt, capsys.readouterr().out


def _linha_total(ws):
    for row in ws.iter_rows(values_only=True):
        if row[0] == "TOTAL":
            return row
    raise AssertionError("sem linha TOTAL")


def test_totais_esperados(demo):
    xlsx, _, _ = demo
    wb = openpyxl.load_workbook(xlsx)
    assert wb.sheetnames == ["Resumo", "Anuncios", "Vendedores", "Evidencias BPP", "Sobre a coleta"]
    resumo = wb["Resumo"]
    cab = None
    for row in resumo.iter_rows(values_only=True):
        if row[0] == "SKU":
            cab = row
    total = dict(zip(cab, _linha_total(resumo)))
    assert total["Anúncios listados"] == 17
    assert total["Anúncios detalhados"] == 16
    assert total["Descartados"] == 1
    assert total["Relevantes"] == 15
    assert total["Vendedores distintos"] == 6
    assert total["Abaixo da referência"] == 9
    assert total["Anúncios suspeitos, verificar"] == 5
    assert total["Não autorizados"] == 9
    assert sum(1 for r in resumo.iter_rows(values_only=True) if str(r[0]).startswith("SC-")) == 5


def _anuncios(xlsx):
    ws = openpyxl.load_workbook(xlsx)["Anuncios"]
    linhas = list(ws.iter_rows(values_only=True))
    # Cabeçalho localizado e lido pelo nome: a ordem das colunas pode mudar sem quebrar o teste.
    i = next(n for n, r in enumerate(linhas) if "Item" in r)
    cab = linhas[i]
    assert tuple(cab) == COLUNAS_ANUNCIOS
    return {dict(zip(cab, r))["Item"]: dict(zip(cab, r)) for r in linhas[i + 1 :]}


def test_marcacoes_por_item(demo):
    an = _anuncios(demo[0])
    sufixo = lambda col, valor: sorted(k[-3:] for k, v in an.items() if v[col] == valor)
    assert sufixo("Abaixo da referência", "sim") == ["103", "104", "106", "202", "203", "204", "302", "401", "502"]
    assert sufixo("Anúncio suspeito, verificar", "sim") == ["104", "106", "202", "401", "502"]
    assert sufixo("Não autorizado", "sim") == ["103", "104", "106", "202", "203", "204", "302", "401", "502"]
    assert sufixo("Relevante", "não") == ["991"]
    assert an["MLB5000000401"]["Abaixo da referência"] == "sim"
    assert an["MLB5000000402"]["Abaixo da referência"] == "não"
    assert an["MLB5000000401"]["Preço de referência"] == 59.9


def test_nao_coletado(demo):
    an = _anuncios(demo[0])
    assert an["MLB5000000302"]["Vendidos"] == NAO_COLETADO
    assert an["MLB5000000301"]["Vendidos"] == 150
    assert an["MLB5000000203"]["Reputação"] == NAO_COLETADO
    assert an["MLB5000000203"]["Vendedor (nickname)"] == NAO_COLETADO
    assert an["MLB5000000104"]["Reputação"] == "Sem reputação (sem histórico)"
    assert an["MLB5000000106"]["Reputação"] == "Laranja (baixa)"


def test_marcacao_demo_e_sobre(demo):
    wb = openpyxl.load_workbook(demo[0])
    for ws in wb:
        assert ws["A1"].value == "DADOS FICTÍCIOS – DEMONSTRAÇÃO"
    textos = [str(c) for r in wb["Sobre a coleta"].iter_rows(values_only=True) for c in r if c]
    assert any("Busca pública indisponível (HTTP 403)" in t for t in textos)
    assert any("1 anúncio não pôde ser detalhado" in t for t in textos)


def test_texto(demo):
    _, txt, saida = demo
    texto = txt.read_text(encoding="utf-8")
    assert "DADOS FICTÍCIOS – DEMONSTRAÇÃO" in texto
    assert "5 anúncios suspeitos, verificar" in texto
    assert "15 anúncios de 6 vendedores distintos" in texto
    assert "somente anúncios vinculados ao catálogo" in texto
    assert "5 anúncios suspeitos, verificar" in saida


def test_demo_grava_banco_separado_na_saida(demo):
    xlsx, txt, saida = demo
    banco = xlsx.parent / "vigia_demo.db"
    assert banco.is_file()
    assert f"Banco de dados: {banco}" in saida
    assert f"Planilha: {xlsx}" in saida and f"Resumo em texto: {txt}" in saida


@pytest.mark.parametrize("valor", ["=HYPERLINK(\"x\")", "+1", "-1", "@SUM(A1)", "\tx", "\rx"])
def test_protecao_contra_formula(valor):
    assert celula_segura(valor) == "'" + valor


def test_protecao_nao_mexe_no_resto():
    assert celula_segura("Shampoo") == "Shampoo"
    assert celula_segura(-1) == -1


def test_help_lista_subcomandos(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    saida = capsys.readouterr().out
    assert "demo" in saida and "levantar" in saida


# --- Teste de aceitação (PLANO.md, "Totais esperados") ---------------------------------------

ESPERADO = {
    "relevantes": {"101", "102", "103", "104", "106", "201", "202", "203", "204", "301", "302", "401", "402", "501", "502"},
    "descartados": {"991"},
    "abaixo": {"103", "104", "106", "202", "203", "204", "302", "401", "502"},
    "suspeitos": {"104", "106", "202", "401", "502"},
    "nao_autorizados": {"103", "104", "106", "202", "203", "204", "302", "401", "502"},
    "sem_referencia": set(),
}


def _ids(anuncios, coluna, valor):
    return {k[-3:] for k, v in anuncios.items() if v[coluna] == valor}


def test_aceitacao_demo_ponta_a_ponta(demo):
    xlsx, txt, saida = demo
    wb = openpyxl.load_workbook(xlsx)

    # Resumo: 5 produtos + linha TOTAL coerente com a soma por produto
    linhas = list(wb["Resumo"].iter_rows(values_only=True))
    cab = next(r for r in linhas if r[0] == "SKU")
    por_sku = {r[0]: dict(zip(cab, r)) for r in linhas if r[0] and str(r[0]).startswith("SC-")}
    total = dict(zip(cab, _linha_total(wb["Resumo"])))
    assert sorted(por_sku) == ["SC-001", "SC-002", "SC-003", "SC-004", "SC-005"]
    assert total["Produto"] == "5 produtos"
    esperado_total = {"Anúncios listados": 17, "Anúncios detalhados": 16, "Descartados": 1, "Relevantes": 15,
                      "Vendedores distintos": 6, "Abaixo da referência": 9, "Não autorizados": 9,
                      "Anúncios suspeitos, verificar": 5}
    assert {k: total[k] for k in esperado_total} == esperado_total
    for coluna in ("Anúncios listados", "Anúncios detalhados", "Descartados", "Relevantes", "Não autorizados"):
        assert sum(p[coluna] for p in por_sku.values()) == total[coluna], coluna
    assert por_sku["SC-004"]["Abaixo da referência"] == 1
    assert por_sku["SC-004"]["Anúncios suspeitos, verificar"] == 1
    assert por_sku["SC-004"]["Preço de referência"] == 59.9

    # Anuncios: 16 detalhados (303 não), conjuntos exatos de IDs por regra
    an = _anuncios(xlsx)
    assert len(an) == 16
    assert "MLB5000000303" not in an
    assert _ids(an, "Relevante", "sim") == ESPERADO["relevantes"]
    assert _ids(an, "Relevante", "não") == ESPERADO["descartados"]
    assert _ids(an, "Abaixo da referência", "sim") == ESPERADO["abaixo"]
    assert _ids(an, "Anúncio suspeito, verificar", "sim") == ESPERADO["suspeitos"]
    assert _ids(an, "Não autorizado", "sim") == ESPERADO["nao_autorizados"]
    # O complemento também é exato: nenhum relevante ficou "não avaliado" por engano
    assert _ids(an, "Não autorizado", "não") == ESPERADO["relevantes"] - ESPERADO["nao_autorizados"]
    assert _ids(an, "Abaixo da referência", "não avaliado") == ESPERADO["sem_referencia"]
    assert _ids(an, "Abaixo da referência", "não") == (
        ESPERADO["relevantes"] - ESPERADO["abaixo"] - ESPERADO["sem_referencia"]
    )
    assert _ids(an, "Abaixo da referência", "descartado") == ESPERADO["descartados"]
    vendedores = {v["Vendedor (id)"] for v in an.values() if v["Relevante"] == "sim"}
    assert vendedores == {900001, 900002, 900003, 900004, 900005, 900006}

    # Texto: os mesmos números, no arquivo e na saída do comando
    texto = txt.read_text(encoding="utf-8")
    assert texto in saida
    for trecho in (
        "Analisei 5 produtos da marca Serra Clara",
        "- 15 anúncios de 6 vendedores distintos;",
        "- 9 anúncios abaixo do preço de referência (1 produto com referência estimada pelo preço da loja oficial);",
        "- 1 anúncio com termo suspeito no título",
        "Os 5 anúncios com sinais para verificação estão na aba 'Evidencias BPP'",
        ", horário de Brasília)",
        "- 9 anúncios de 4 vendedores fora da lista de autorizados;",
        "- 5 anúncios suspeitos, verificar.",
        "1 anúncio descartado por não corresponder ao produto",
        "1 anúncio não pôde ser detalhado",
    ):
        assert trecho in texto, trecho
    listados_no_texto = {l.split(" | ")[1][-3:] for l in texto.splitlines() if l.startswith("- SC-")}
    assert listados_no_texto == ESPERADO["suspeitos"]


def test_demo_com_fixture_faltando_sai_com_codigo_2_sem_gerar_relatorio(tmp_path, monkeypatch, capsys):
    import vigia.cli as cli
    from vigia.coleta.fonte_fixtures import FonteFixtures

    vazia = tmp_path / "fixtures_vazias"
    vazia.mkdir()
    monkeypatch.setattr(cli, "FonteFixtures", lambda config: FonteFixtures(config, vazia))
    saida = tmp_path / "saida"
    assert main(["demo", "--saida", str(saida)]) == 2
    err = capsys.readouterr().err
    assert "Fixture ausente" in err and "ean_7899000000010.json" in err
    assert not saida.exists() or not any(saida.iterdir())


def test_aceitacao_v02_secao_c(demo):
    """PLANO.md, seção C (v0.2): o que o teste acima não cobre, lido dos arquivos gerados."""
    import sqlite3
    from contextlib import closing

    xlsx, txt, _ = demo
    wb = openpyxl.load_workbook(xlsx)
    assert wb.sheetnames == ["Resumo", "Anuncios", "Vendedores", "Evidencias BPP", "Sobre a coleta"]

    # Resumo: termo, referência estimada, nenhum produto sem referência, linhas por SKU
    linhas = list(wb["Resumo"].iter_rows(values_only=True))
    cab = next(r for r in linhas if r[0] == "SKU")
    por_sku = {r[0]: dict(zip(cab, r)) for r in linhas if r[0] and str(r[0]).startswith("SC-")}
    total = dict(zip(cab, _linha_total(wb["Resumo"])))
    assert total["Com termo suspeito no título"] == 1
    assert [s for s, p in por_sku.items() if p["Fonte da referência"].startswith("Referência estimada")] == ["SC-004"]
    assert not any(p["Preço de referência"] == "sem referência" for p in por_sku.values())
    assert por_sku["SC-004"]["Fonte da referência"] == "Referência estimada: menor preço da loja oficial (1 anúncio)"
    sc1 = por_sku["SC-001"]
    assert {k: sc1[k] for k in ("Relevantes", "Descartados", "Vendedores distintos", "Abaixo da referência",
                                "Anúncios suspeitos, verificar", "Não autorizados",
                                "Com termo suspeito no título", "Menor preço")} == {
        "Relevantes": 5, "Descartados": 0, "Vendedores distintos": 5, "Abaixo da referência": 3,
        "Anúncios suspeitos, verificar": 2, "Não autorizados": 3, "Com termo suspeito no título": 1,
        "Menor preço": 15,
    }
    assert por_sku["SC-005"]["Descartados"] == 1

    an = _anuncios(xlsx)
    assert _ids(an, "Termo suspeito", "sim") == {"106"}
    assert an["MLB5000000106"]["Vínculo"] == "Produto de catálogo confirmado"
    assert an["MLB5000000991"]["Relevante"] == "não"

    # Vendedores: ranking da seção C (suspeitos, termo, não autorizados, abaixo)
    vend = list(wb["Vendedores"].iter_rows(values_only=True))
    i = next(n for n, r in enumerate(vend) if r[0] == "Posição")
    cab_v = vend[i]
    ranking = [dict(zip(cab_v, r)) for r in vend[i + 1 :] if r[0] is not None]
    assert [(r["Posição"], r["Vendedor"], r["Anúncios suspeitos (verificar)"], r["Com termo suspeito no título"],
             r["Não autorizados"], r["Abaixo da referência"]) for r in ranking] == [
        (1, "PROMO_IMPORTS", 2, 1, 2, 2),
        (2, "LOJA_NOVA_2026", 2, 0, 2, 2),
        (3, "MEGA_OFERTAS_BR", 1, 0, 4, 4),
        (4, "id 900006", 0, 0, 1, 1),
        (5, "BELEZA_DISTRIBUIDORA", 0, 0, 0, 0),
        (6, "SERRACLARA_OFICIAL", 0, 0, 0, 0),
    ]

    # Evidencias BPP: 5 linhas, as mesmas dos suspeitos + termo
    bpp = list(wb["Evidencias BPP"].iter_rows(values_only=True))
    j = next(n for n, r in enumerate(bpp) if r[0] == "Nº")
    ids_bpp = {r[1][-3:] for r in bpp[j + 1 :] if r[0] is not None}
    assert ids_bpp == {"104", "106", "202", "401", "502"}

    # Resumo em texto: "Em resumo" na planilha, sem aviso "confirmar" (loja da demo é autorizada)
    frases = [r[0] for r in linhas if isinstance(r[0], str)]
    assert "Encontramos 15 anúncios desses produtos, de 6 vendedores diferentes." in frases
    assert not any(f.startswith("Atenção:") for f in frases)
    assert "Atenção:" not in txt.read_text(encoding="utf-8")

    # Banco: v2 com as colunas novas preenchidas
    with closing(sqlite3.connect(xlsx.parent / "vigia_demo.db")) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
        fontes = dict(conn.execute("SELECT sku, referencia_fonte FROM anuncios GROUP BY sku").fetchall())
    assert fontes == {"SC-001": "csv", "SC-002": "csv", "SC-003": "csv", "SC-004": "loja_oficial", "SC-005": "csv"}
