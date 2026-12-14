import logging
import sqlite3
from pathlib import Path

import openpyxl
import pytest

from vigia.cli import MSG_API_NAO_IMPLEMENTADA, MSG_SEM_CREDENCIAIS, main
from vigia.credenciais import Credenciais, carregar_credenciais
from vigia.relatorio.agregacao import AVISO_DEMO, COLUNAS_ANUNCIOS

RAIZ = Path(__file__).resolve().parent.parent
DEMO = RAIZ / "vigia" / "demo"
FIXTURES = DEMO / "ml"
PRODUTOS = DEMO / "produtos_serra_clara.csv"
AUTORIZADOS = DEMO / "autorizados_serra_clara.csv"

TOKEN = "APP_USR-123456-segredo-de-teste-XYZ"


@pytest.fixture(autouse=True)
def _isolar(tmp_path, monkeypatch):
    # Diretório atual vazio: nem o vigia.toml nem o .env reais do projeto entram no teste.
    trabalho = tmp_path / "cwd"
    trabalho.mkdir()
    monkeypatch.chdir(trabalho)


def _rodar(args, tmp_path, *, env_texto=None, ambiente=None):
    arquivo_env = tmp_path / "teste.env"
    if env_texto is not None:
        arquivo_env.write_text(env_texto, encoding="utf-8")
    return main(args, arquivo_env=arquivo_env, ambiente=ambiente or {})


def _base(tmp_path, *extra):
    return [
        "levantar",
        "--produtos", str(PRODUTOS),
        "--autorizados", str(AUTORIZADOS),
        "--saida", str(tmp_path / "saida"),
        "--banco", str(tmp_path / "teste.db"),
        *extra,
    ]


def _total(xlsx):
    linhas = list(openpyxl.load_workbook(xlsx)["Resumo"].iter_rows(values_only=True))
    cab = next(r for r in linhas if r[0] == "SKU")
    return dict(zip(cab, next(r for r in linhas if r[0] == "TOTAL")))


def _anuncios(xlsx):
    linhas = list(openpyxl.load_workbook(xlsx)["Anuncios"].iter_rows(values_only=True))
    # Cabeçalho localizado e lido pelo nome: a ordem das colunas pode mudar sem quebrar o teste.
    i = next(n for n, r in enumerate(linhas) if "Item" in r)
    cab = linhas[i]
    assert tuple(cab) == COLUNAS_ANUNCIOS
    return {dict(zip(cab, r))["Item"]: dict(zip(cab, r)) for r in linhas[i + 1 :]}


def test_fonte_demo_reproduz_totais_da_demo_e_grava_no_banco_indicado(tmp_path, capsys):
    assert _rodar(_base(tmp_path, "--fonte", "demo", "--fixtures", str(FIXTURES)), tmp_path) == 0
    saida = capsys.readouterr().out
    [xlsx] = (tmp_path / "saida").glob("*.xlsx")
    [txt] = (tmp_path / "saida").glob("*.txt")
    assert {k: _total(xlsx)[k] for k in (
        "Anúncios listados", "Anúncios detalhados", "Descartados", "Relevantes", "Vendedores distintos",
        "Abaixo da referência", "Não autorizados", "Anúncios suspeitos, verificar",
    )} == {
        "Anúncios listados": 17, "Anúncios detalhados": 16, "Descartados": 1, "Relevantes": 15,
        "Vendedores distintos": 6, "Abaixo da referência": 9, "Não autorizados": 9,
        "Anúncios suspeitos, verificar": 5,
    }
    # Fixtures nunca podem ser confundidas com dado real.
    assert AVISO_DEMO in txt.read_text(encoding="utf-8")
    assert AVISO_DEMO in saida
    assert openpyxl.load_workbook(xlsx)["Resumo"]["A1"].value == AVISO_DEMO

    banco = tmp_path / "teste.db"
    with sqlite3.connect(banco) as conn:
        assert conn.execute("SELECT fonte FROM coletas").fetchall() == [("demo",)]
        assert conn.execute("SELECT COUNT(*) FROM anuncios").fetchone()[0] == 16
    assert not (tmp_path / "saida" / "vigia_demo.db").exists()
    assert not (tmp_path / "cwd" / "dados").exists()


def test_sem_banco_usa_o_do_config(tmp_path):
    config = tmp_path / "vigia.toml"
    banco = tmp_path / "outro" / "historico.db"
    config.write_text(f"[armazenamento]\nbanco = '{banco.as_posix()}'\n", encoding="utf-8")
    args = [
        "levantar", "--produtos", str(PRODUTOS), "--saida", str(tmp_path / "saida"),
        "--fonte", "demo", "--fixtures", str(FIXTURES), "--config", str(config),
    ]
    assert _rodar(args, tmp_path) == 0
    assert banco.is_file()


def test_sem_banco_e_sem_config_usa_dados_vigia_db_do_diretorio_atual(tmp_path):
    args = [
        "levantar", "--produtos", str(PRODUTOS), "--saida", str(tmp_path / "saida"),
        "--fonte", "demo", "--fixtures", str(FIXTURES),
    ]
    assert _rodar(args, tmp_path) == 0
    assert (tmp_path / "cwd" / "dados" / "vigia.db").is_file()


def test_vigia_toml_do_diretorio_atual_e_lido_sem_config(tmp_path):
    (tmp_path / "cwd" / "vigia.toml").write_text("[regras]\ntolerancia = 0\n", encoding="utf-8")
    assert _rodar(_base(tmp_path, "--fonte", "demo", "--fixtures", str(FIXTURES)), tmp_path) == 0
    [xlsx] = (tmp_path / "saida").glob("*.xlsx")
    assert _anuncios(xlsx)["MLB5000000102"]["Abaixo da referência"] == "sim"


def test_fonte_api_sem_credenciais_sai_com_codigo_2(tmp_path, capsys):
    assert _rodar(_base(tmp_path, "--fonte", "api"), tmp_path) == 2
    cap = capsys.readouterr()
    assert MSG_SEM_CREDENCIAIS in cap.err
    assert "python -m vigia demo" in cap.err
    assert not (tmp_path / "saida").exists()
    assert not (tmp_path / "teste.db").exists()


def test_auto_sem_credenciais_e_sem_fixtures_sai_com_codigo_2(tmp_path, capsys):
    assert _rodar(_base(tmp_path), tmp_path) == 2
    assert MSG_SEM_CREDENCIAIS in capsys.readouterr().err
    assert not (tmp_path / "saida").exists()


def test_auto_sem_credenciais_com_fixtures_usa_demo(tmp_path):
    assert _rodar(_base(tmp_path, "--fixtures", str(FIXTURES)), tmp_path) == 0
    [xlsx] = (tmp_path / "saida").glob("*.xlsx")
    assert _total(xlsx)["Relevantes"] == 15


def test_credenciais_incompletas_contam_como_ausentes(tmp_path, capsys):
    env = "ML_CLIENT_ID=123\nML_CLIENT_SECRET=\nML_REFRESH_TOKEN=\nML_ACCESS_TOKEN=\n"
    assert _rodar(_base(tmp_path, "--fonte", "api"), tmp_path, env_texto=env) == 2
    assert MSG_SEM_CREDENCIAIS in capsys.readouterr().err
    assert _rodar(_base(tmp_path, "--fonte", "api"), tmp_path, ambiente={"ML_CLIENT_ID": "123"}) == 2


def test_auto_com_credenciais_incompletas_e_fixtures_usa_demo(tmp_path):
    args = _base(tmp_path, "--fixtures", str(FIXTURES))
    assert _rodar(args, tmp_path, ambiente={"ML_CLIENT_ID": "123", "ML_CLIENT_SECRET": "x"}) == 0


@pytest.mark.parametrize("fonte", ["api", "auto"])
@pytest.mark.parametrize("origem", ["env", "ambiente", "trio_env"])
def test_com_credenciais_api_nao_implementada_sem_vazar_token(tmp_path, capsys, caplog, fonte, origem):
    caplog.set_level(logging.DEBUG)
    kwargs = {
        "env": {"env_texto": f"ML_ACCESS_TOKEN={TOKEN}\n"},
        "ambiente": {"ambiente": {"ML_ACCESS_TOKEN": TOKEN}},
        "trio_env": {"env_texto": f"ML_CLIENT_ID=123\nML_CLIENT_SECRET={TOKEN}\nML_REFRESH_TOKEN=TG-{TOKEN}\n"},
    }[origem]
    # Com --fixtures também: credenciais completas fazem o auto escolher a API, não as fixtures.
    args = _base(tmp_path, "--fonte", fonte, "--fixtures", str(FIXTURES))
    assert _rodar(args, tmp_path, **kwargs) == 2
    cap = capsys.readouterr()
    assert MSG_API_NAO_IMPLEMENTADA in cap.err
    for texto in (cap.out, cap.err, caplog.text):
        assert TOKEN not in texto
    assert not (tmp_path / "saida").exists()


def test_ambiente_tem_prioridade_sobre_o_env(tmp_path):
    arquivo = tmp_path / "x.env"
    arquivo.write_text("ML_ACCESS_TOKEN=do_arquivo\nML_CLIENT_ID=id_arquivo\n", encoding="utf-8")
    cred = carregar_credenciais(arquivo, {"ML_ACCESS_TOKEN": "do_ambiente"})
    assert cred.access_token == "do_ambiente"
    assert cred.client_id == "id_arquivo"


def test_carregar_credenciais_nao_grava_em_os_environ(tmp_path, monkeypatch):
    monkeypatch.delenv("ML_ACCESS_TOKEN", raising=False)
    arquivo = tmp_path / "x.env"
    arquivo.write_text(f"ML_ACCESS_TOKEN={TOKEN}\n", encoding="utf-8")
    assert carregar_credenciais(arquivo, {}).completas
    import os
    assert "ML_ACCESS_TOKEN" not in os.environ


def test_env_inexistente_da_credenciais_vazias(tmp_path):
    assert not carregar_credenciais(tmp_path / "nao_existe.env", {}).completas


def test_repr_das_credenciais_nao_mostra_segredos():
    cred = Credenciais(client_id="123", client_secret=TOKEN, refresh_token=TOKEN, access_token=TOKEN)
    assert TOKEN not in repr(cred)


def test_fonte_demo_sem_fixtures_sai_com_codigo_2(tmp_path, capsys):
    assert _rodar(_base(tmp_path, "--fonte", "demo"), tmp_path) == 2
    assert "--fixtures" in capsys.readouterr().err


def test_fixtures_inexistente_sai_com_codigo_2(tmp_path):
    args = _base(tmp_path, "--fonte", "demo", "--fixtures", str(tmp_path / "nao_existe"))
    assert _rodar(args, tmp_path) == 2


def test_config_com_tolerancia_zero_marca_o_102(tmp_path):
    config = tmp_path / "tol0.toml"
    config.write_text("[regras]\ntolerancia = 0\n", encoding="utf-8")
    args = _base(tmp_path, "--fonte", "demo", "--fixtures", str(FIXTURES), "--config", str(config))
    assert _rodar(args, tmp_path) == 0
    [xlsx] = (tmp_path / "saida").glob("*.xlsx")
    an = _anuncios(xlsx)
    assert an["MLB5000000102"]["Abaixo da referência"] == "sim"
    assert _total(xlsx)["Abaixo da referência"] == 10


def test_config_informado_inexistente_sai_com_codigo_2(tmp_path, capsys):
    args = _base(tmp_path, "--fonte", "demo", "--fixtures", str(FIXTURES), "--config", str(tmp_path / "nada.toml"))
    assert _rodar(args, tmp_path) == 2
    assert "nada.toml" in capsys.readouterr().err


def test_config_invalido_sai_com_codigo_2(tmp_path):
    config = tmp_path / "ruim.toml"
    config.write_text("[regras]\ntolerancia = 'muito'\n", encoding="utf-8")
    args = _base(tmp_path, "--fonte", "demo", "--fixtures", str(FIXTURES), "--config", str(config))
    assert _rodar(args, tmp_path) == 2


def test_csv_invalido_sai_com_codigo_1(tmp_path, capsys):
    csv = tmp_path / "produtos.csv"
    csv.write_text("marca,sku,ean,nome_produto,termo_busca,preco_referencia\nX,A1,7.899E+12,Nome,termo,10\n",
                   encoding="utf-8")
    args = [
        "levantar", "--produtos", str(csv), "--saida", str(tmp_path / "saida"),
        "--banco", str(tmp_path / "teste.db"), "--fonte", "demo", "--fixtures", str(FIXTURES),
    ]
    assert _rodar(args, tmp_path) == 1
    assert "Erro no CSV" in capsys.readouterr().err
    assert not (tmp_path / "teste.db").exists()
