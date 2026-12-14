from decimal import Decimal

import pytest

from vigia.config import Config, ErroConfig, carregar_config
from vigia.textos import normalizar, slug, tokenizar


def test_normalizar_tira_acento_e_caixa():
    assert normalizar("Óleo MÁSCARA Ação") == "oleo mascara acao"


def test_tokenizar_separa_digito_de_letra():
    assert tokenizar("Shampoo 300ml") == ["shampoo", "300", "ml"]
    assert tokenizar("300 mL") == ["300", "ml"]


def test_slug():
    assert slug("  Kit Serra Clara: Camomila!! ") == "kit_serra_clara_camomila"
    assert slug("Óleo  Argan") == "oleo_argan"
    assert len(slug("a" * 200)) == 80


def test_config_padrao():
    c = Config()
    assert c.regras.tolerancia == Decimal("0.05")
    assert c.regras.fator_suspeita == Decimal("0.60")
    assert c.regras.niveis_baixos == ("1_red", "2_orange")
    assert c.regras.min_vendas == 10
    assert c.regras.termos_suspeitos == ("similar", "réplica", "primeira linha", "inspirado")
    assert c.regras.usar_referencia_estimada is True
    assert c.regras.min_amostra_mediana == 2
    assert c.regras.fator_preco_extremo == Decimal("0.30")
    assert c.coleta.usar_busca_publica is True


def test_config_sem_arquivo_usa_padrao(tmp_path):
    assert carregar_config(tmp_path / "nao_existe.toml") == Config()


def test_config_toml_parcial(tmp_path):
    arq = tmp_path / "vigia.toml"
    arq.write_text("[regras]\ntolerancia = 0.1\n", encoding="utf-8")
    c = carregar_config(arq)
    assert c.regras.tolerancia == Decimal("0.1")
    assert c.regras.fator_suspeita == Decimal("0.60")


def test_config_invalida(tmp_path):
    arq = tmp_path / "vigia.toml"
    arq.write_text("[regras]\ntolerancia = 'x'\n", encoding="utf-8")
    with pytest.raises(ErroConfig):
        carregar_config(arq)


def test_vigia_toml_do_projeto_igual_ao_padrao():
    from pathlib import Path

    assert carregar_config(Path(__file__).parent.parent / "vigia.toml") == Config()


def _toml(tmp_path, regras: str):
    arq = tmp_path / "vigia.toml"
    arq.write_text("[regras]\n" + regras + "\n", encoding="utf-8")
    return arq


def test_config_v02_lida_do_toml(tmp_path):
    c = carregar_config(_toml(
        tmp_path,
        'termos_suspeitos = ["cópia", "tipo original"]\nusar_referencia_estimada = false\n'
        "min_amostra_mediana = 3\nfator_preco_extremo = 0.25",
    ))
    assert c.regras.termos_suspeitos == ("cópia", "tipo original")
    assert c.regras.usar_referencia_estimada is False
    assert c.regras.min_amostra_mediana == 3
    assert c.regras.fator_preco_extremo == Decimal("0.25")


def test_config_termos_vazios_aceitos(tmp_path):
    assert carregar_config(_toml(tmp_path, "termos_suspeitos = []")).regras.termos_suspeitos == ()


@pytest.mark.parametrize(
    "regras",
    [
        'termos_suspeitos = ["similar", "!!!"]',
        'termos_suspeitos = "similar"',
        "termos_suspeitos = [1]",
        'usar_referencia_estimada = "sim"',
        "min_amostra_mediana = 1.5",
        "min_amostra_mediana = 0",
        "fator_preco_extremo = 0.60",
        "fator_preco_extremo = 0.7",
        "fator_preco_extremo = 0",
        "fator_preco_extremo = 0.3\nfator_suspeita = 0.2",
        "fator_preco_extremo = true",
    ],
)
def test_config_v02_invalida(tmp_path, regras):
    with pytest.raises(ErroConfig):
        carregar_config(_toml(tmp_path, regras))
