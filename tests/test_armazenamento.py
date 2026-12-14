import dataclasses
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

import pytest

from vigia.armazenamento import VERSAO_SCHEMA, ErroArmazenamento, abrir_banco, salvar_coleta
from vigia.cli import AUTORIZADOS_DEMO, PRODUTOS_DEMO, executar_levantamento, main
from vigia.coleta.fonte_fixtures import FonteFixtures
from vigia.config import Config
from vigia.entrada import ler_autorizados, ler_produtos

ITEM = "MLB5000000{}".format


@pytest.fixture(scope="module")
def levantamento():
    config = Config()
    return executar_levantamento(
        ler_produtos(PRODUTOS_DEMO), ler_autorizados(AUTORIZADOS_DEMO), FonteFixtures(config), config, demo=True
    )


def _consulta(banco, sql, params=()):
    with closing(sqlite3.connect(banco)) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(sql, params).fetchall()


def _contagem(banco, tabela):
    # Nome da tabela vem só das constantes dos testes.
    return _consulta(banco, f"SELECT COUNT(*) AS n FROM {tabela}")[0]["n"]


def _anuncio(banco, item):
    [linha] = _consulta(banco, "SELECT * FROM anuncios WHERE item_id = ?", (ITEM(item),))
    return linha


def test_duas_execucoes_da_demo_geram_duas_coletas(tmp_path, capsys):
    assert main(["demo", "--saida", str(tmp_path)]) == 0
    assert main(["demo", "--saida", str(tmp_path)]) == 0
    banco = tmp_path / "vigia_demo.db"
    assert _contagem(banco, "coletas") == 2
    assert _contagem(banco, "anuncios") == 32
    assert _contagem(banco, "produtos") == 5
    por_coleta = _consulta(banco, "SELECT coleta_id, COUNT(*) AS n FROM anuncios GROUP BY coleta_id")
    assert [r["n"] for r in por_coleta] == [16, 16]
    assert f"Banco de dados: {banco}" in capsys.readouterr().out


def test_coleta_gravada(tmp_path, levantamento):
    banco = tmp_path / "v.db"
    fim = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
    coleta_id = salvar_coleta(banco, levantamento, fim)

    [coleta] = _consulta(banco, "SELECT * FROM coletas")
    assert coleta["id"] == coleta_id
    assert coleta["marca"] == "Serra Clara"
    assert coleta["fonte"] == "demo"
    assert coleta["cobertura"] == "catalogo"
    assert coleta["finalizada_em"] == "2026-12-13T12:00:00+00:00"
    assert coleta["iniciada_em"].endswith("+00:00")
    avisos = json.loads(coleta["avisos_json"])
    assert any("Busca pública indisponível (HTTP 403)" in a for a in avisos)
    assert any("1 anúncio não pôde ser detalhado" in a and ITEM(303) in a for a in avisos)
    params = json.loads(coleta["parametros_json"])
    assert params["regras"] == {
        "tolerancia": "0.05", "fator_suspeita": "0.60", "niveis_baixos": ["1_red", "2_orange"], "min_vendas": 10,
        "termos_suspeitos": ["similar", "réplica", "primeira linha", "inspirado"],
        "usar_referencia_estimada": True, "min_amostra_mediana": 2, "fator_preco_extremo": "0.30",
    }

    assert _contagem(banco, "anuncios") == 16
    assert not _consulta(banco, "SELECT 1 FROM anuncios WHERE item_id = ?", (ITEM(303),))

    a302, a301, a102 = _anuncio(banco, 302), _anuncio(banco, 301), _anuncio(banco, 102)
    assert a302["vendidos"] is None
    assert a301["vendidos"] == 150
    assert a102["preco"] == "37.91"
    assert _consulta(banco, "SELECT typeof(preco) AS t FROM anuncios WHERE item_id = ?", (ITEM(102),))[0]["t"] == "text"

    relevantes = {r["item_id"][-3:] for r in _consulta(banco, "SELECT item_id FROM anuncios WHERE relevante = 0")}
    assert relevantes == {"991"}
    assert _anuncio(banco, 991)["motivo_descarte"]

    regras_104 = {m["regra"] for m in json.loads(_anuncio(banco, 104)["marcacoes_json"])}
    assert regras_104 == {"abaixo_da_referencia", "nao_autorizado", "suspeita_falsificacao"}
    assert json.loads(_anuncio(banco, 101)["marcacoes_json"]) == []
    # SC-004 não tem preço no CSV: o 401 é avaliado pela referência estimada (loja oficial).
    assert json.loads(_anuncio(banco, 401)["regras_nao_avaliadas_json"]) == []
    regras_401 = {m["regra"] for m in json.loads(_anuncio(banco, 401)["marcacoes_json"])}
    assert regras_401 == {"abaixo_da_referencia", "nao_autorizado", "suspeita_falsificacao"}
    regras_106 = {m["regra"] for m in json.loads(_anuncio(banco, 106)["marcacoes_json"])}
    assert "termo_suspeito" in regras_106

    a203 = _anuncio(banco, 203)
    assert a203["vendedor_reputacao_coletada"] == 0
    assert a203["vendedor_nickname"] is None
    assert a203["vendedor_id"] == 900006
    a104 = _anuncio(banco, 104)
    assert a104["vendedor_reputacao_coletada"] == 1
    assert a104["vendedor_nivel"] is None

    [sc4] = _consulta(banco, "SELECT * FROM produtos WHERE sku = ?", ("SC-004",))
    assert sc4["preco_referencia"] is None
    [sc1] = _consulta(banco, "SELECT * FROM produtos WHERE sku = ?", ("SC-001",))
    assert sc1["preco_referencia"] == "39.90"
    assert sc1["ean"] == "7899000000010"


def test_falha_no_meio_nao_deixa_coleta_pela_metade(tmp_path, levantamento):
    banco = tmp_path / "v.db"
    salvar_coleta(banco, levantamento, datetime.now(timezone.utc))
    # Anúncio repetido viola a PK depois que produtos, coleta e parte dos anúncios já foram inseridos.
    quebrado = dataclasses.replace(levantamento, avaliados=levantamento.avaliados + levantamento.avaliados[:1])
    with pytest.raises(sqlite3.IntegrityError):
        salvar_coleta(banco, quebrado, datetime.now(timezone.utc))
    assert _contagem(banco, "coletas") == 1
    assert _contagem(banco, "anuncios") == 16
    assert _contagem(banco, "produtos") == 5


def test_falha_em_banco_novo_nao_deixa_nada(tmp_path, levantamento):
    banco = tmp_path / "v.db"
    quebrado = dataclasses.replace(levantamento, avaliados=levantamento.avaliados + levantamento.avaliados[-1:])
    with pytest.raises(sqlite3.IntegrityError):
        salvar_coleta(banco, quebrado, datetime.now(timezone.utc))
    for tabela in ("coletas", "anuncios", "produtos"):
        assert _contagem(banco, tabela) == 0, tabela


def test_schema_idempotente_e_versionado(tmp_path):
    banco = tmp_path / "v.db"
    for _ in range(2):
        with closing(abrir_banco(banco)) as conn:
            assert conn.execute("PRAGMA user_version").fetchone()[0] == VERSAO_SCHEMA == 2


def test_versao_desconhecida_gera_erro_claro(tmp_path, levantamento):
    banco = tmp_path / "futuro.db"
    with closing(sqlite3.connect(banco)) as conn:
        conn.execute("PRAGMA user_version = 3")
    with pytest.raises(ErroArmazenamento, match="versão 3 do schema.*até a 2"):
        salvar_coleta(banco, levantamento, datetime.now(timezone.utc))
    # A conexão foi fechada: no Windows o arquivo ficaria travado se não fosse.
    banco.unlink()


def test_demo_com_banco_de_versao_futura_sai_com_codigo_2(tmp_path, capsys):
    with closing(sqlite3.connect(tmp_path / "vigia_demo.db")) as conn:
        conn.execute("PRAGMA user_version = 99")
    assert main(["demo", "--saida", str(tmp_path)]) == 2
    assert "versão 99 do schema" in capsys.readouterr().err
    assert not list(tmp_path.glob("*.xlsx"))


@pytest.mark.parametrize(
    "titulo", ["Shampoo \"Serra Clara\" d'água", "x'); DROP TABLE anuncios; --", "Robert'); DROP TABLE coletas;--"]
)
def test_titulo_malicioso_gravado_literalmente(tmp_path, levantamento, titulo):
    banco = tmp_path / "v.db"
    primeiro = levantamento.avaliados[0]
    anuncio = dataclasses.replace(primeiro.anuncio, titulo=titulo)
    lev = dataclasses.replace(levantamento, avaliados=(dataclasses.replace(primeiro, anuncio=anuncio),))
    salvar_coleta(banco, lev, datetime.now(timezone.utc))
    [linha] = _consulta(banco, "SELECT titulo FROM anuncios")
    assert linha["titulo"] == titulo
    assert _contagem(banco, "coletas") == 1


# --- schema v2 (passo 12h) -------------------------------------------------------------------


def test_colunas_v2_gravadas(tmp_path, levantamento):
    banco = tmp_path / "v.db"
    salvar_coleta(banco, levantamento, datetime.now(timezone.utc))
    a106, a401, a991, a101 = (_anuncio(banco, n) for n in (106, 401, 991, 101))
    assert a106["vinculo"] == "catalogo_confirmado"
    assert (a106["referencia"], a106["referencia_fonte"]) == ("39.90", "csv")
    assert (a401["referencia"], a401["referencia_fonte"]) == ("59.90", "loja_oficial")
    assert a401["vinculo"] == "catalogo_confirmado" and a101["loja_oficial_id"] == 4999
    assert a991["vinculo"] is None and a991["loja_oficial_id"] is None
    marcacoes_106 = {m["regra"]: m for m in json.loads(a106["marcacoes_json"])}
    assert "termo_suspeito" in marcacoes_106
    assert marcacoes_106["suspeita_falsificacao"]["caminhos"] == ["sinais"]
    assert "caminhos" not in marcacoes_106["abaixo_da_referencia"]
    susp_401 = next(m for m in json.loads(a401["marcacoes_json"]) if m["regra"] == "suspeita_falsificacao")
    assert susp_401["caminhos"] == ["preco_extremo"]


# DDL da v1 congelado: não importar do código, que só conhece a versão atual.
_DDL_V1 = """
CREATE TABLE produtos (
    marca TEXT NOT NULL, sku TEXT NOT NULL, ean TEXT, nome_produto TEXT NOT NULL, termo_busca TEXT,
    preco_referencia TEXT, atualizado_em TEXT NOT NULL, PRIMARY KEY (marca, sku)
);
CREATE TABLE coletas (
    id INTEGER PRIMARY KEY, iniciada_em TEXT NOT NULL, finalizada_em TEXT NOT NULL, marca TEXT NOT NULL,
    fonte TEXT NOT NULL, cobertura TEXT NOT NULL, avisos_json TEXT NOT NULL, parametros_json TEXT NOT NULL
);
CREATE TABLE anuncios (
    coleta_id INTEGER NOT NULL REFERENCES coletas(id), item_id TEXT NOT NULL, sku TEXT NOT NULL, titulo TEXT,
    preco TEXT, preco_original TEXT, moeda TEXT, condicao TEXT, permalink TEXT, status TEXT,
    catalog_product_id TEXT, gtin TEXT, marca_atributo TEXT, vendidos INTEGER, disponiveis INTEGER,
    origem TEXT NOT NULL, coletado_em TEXT NOT NULL, vendedor_id INTEGER, vendedor_nickname TEXT,
    vendedor_nivel TEXT, vendedor_power_seller TEXT, vendedor_transacoes_total INTEGER,
    vendedor_transacoes_concluidas INTEGER, vendedor_avaliacoes_negativas TEXT,
    vendedor_reputacao_coletada INTEGER NOT NULL, relevante INTEGER NOT NULL, motivo_descarte TEXT,
    marcacoes_json TEXT NOT NULL, regras_nao_avaliadas_json TEXT NOT NULL,
    PRIMARY KEY (coleta_id, item_id, sku)
);
INSERT INTO produtos VALUES ('Serra Clara', 'SC-001', '7899000000010', 'Shampoo', NULL, '39.90', '2026-12-13T12:00:00+00:00');
INSERT INTO coletas VALUES (1, '2026-12-13T11:59:00+00:00', '2026-12-13T12:00:00+00:00', 'Serra Clara', 'demo',
                            'catalogo', '[]', '{}');
INSERT INTO anuncios (coleta_id, item_id, sku, titulo, preco, origem, coletado_em, vendedor_reputacao_coletada,
                      relevante, marcacoes_json, regras_nao_avaliadas_json)
VALUES (1, 'MLB5000000101', 'SC-001', 'Shampoo Serra Clara', '39.90', 'catalogo', '2026-12-13T12:00:00+00:00',
        1, 1, '[]', '[]');
PRAGMA user_version = 1;
"""


def _banco_v1(caminho, extra=""):
    with closing(sqlite3.connect(caminho)) as conn:
        conn.executescript(_DDL_V1 + extra)


def _colunas(banco):
    return [r["name"] for r in _consulta(banco, "PRAGMA table_info(anuncios)")]


def test_banco_v1_migra_com_linhas_intactas(tmp_path, levantamento):
    banco = tmp_path / "v1.db"
    _banco_v1(banco)
    salvar_coleta(banco, levantamento, datetime.now(timezone.utc))
    [versao] = _consulta(banco, "PRAGMA user_version")
    assert versao[0] == 2
    assert _colunas(banco)[-4:] == ["vinculo", "loja_oficial_id", "referencia", "referencia_fonte"]
    [antiga] = _consulta(banco, "SELECT * FROM anuncios WHERE coleta_id = 1")
    assert (antiga["item_id"], antiga["titulo"], antiga["preco"]) == ("MLB5000000101", "Shampoo Serra Clara", "39.90")
    assert all(antiga[c] is None for c in ("vinculo", "loja_oficial_id", "referencia", "referencia_fonte"))
    assert _contagem(banco, "coletas") == 2
    assert _contagem(banco, "anuncios") == 1 + 16
    # Reabrir um banco já migrado não faz nada.
    with closing(abrir_banco(banco)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2


def test_migracao_que_falha_no_meio_nao_deixa_nada(tmp_path):
    # Banco v1 "estranho" que já tem a 3ª coluna: o 3º ALTER falha e os dois primeiros são desfeitos.
    banco = tmp_path / "v1.db"
    _banco_v1(banco, "ALTER TABLE anuncios ADD COLUMN referencia TEXT;")
    with pytest.raises(sqlite3.OperationalError, match="duplicate column"):
        abrir_banco(banco)
    assert "vinculo" not in _colunas(banco) and "loja_oficial_id" not in _colunas(banco)
    [versao] = _consulta(banco, "PRAGMA user_version")
    assert versao[0] == 1
    banco.unlink()  # a conexão foi fechada mesmo com o erro


def test_banco_novo_nasce_v2(tmp_path):
    banco = tmp_path / "novo.db"
    with closing(abrir_banco(banco)):
        pass
    assert _colunas(banco)[-4:] == ["vinculo", "loja_oficial_id", "referencia", "referencia_fonte"]
    assert _consulta(banco, "PRAGMA user_version")[0][0] == 2


def test_codigo_nao_reescreve_versao_1_no_script():
    from pathlib import Path

    import vigia.armazenamento as arm

    fonte = Path(arm.__file__).read_text(encoding="utf-8")
    assert "user_version = 1" not in fonte
