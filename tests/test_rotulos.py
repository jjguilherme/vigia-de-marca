from datetime import datetime, timezone

import pytest

from vigia.rotulos import (
    CONDICOES,
    COBERTURAS,
    FUSO_BRASILIA,
    NIVEIS,
    ORIGENS,
    POWER_SELLER,
    REGRAS,
    STATUS,
    VINCULOS,
    para_brasilia,
    rotulo,
)


@pytest.mark.parametrize(
    "codigo, esperado",
    [
        ("5_green", "Verde (excelente)"),
        ("4_light_green", "Verde-claro (boa)"),
        ("3_yellow", "Amarela (regular)"),
        ("2_orange", "Laranja (baixa)"),
        ("1_red", "Vermelha (muito baixa)"),
        (None, "Sem reputação (sem histórico)"),
    ],
)
def test_niveis(codigo, esperado):
    assert rotulo(NIVEIS, codigo) == esperado


@pytest.mark.parametrize(
    "codigo, esperado",
    [
        (None, "Não é MercadoLíder"),
        ("silver", "MercadoLíder"),
        ("gold", "MercadoLíder Gold"),
        ("platinum", "MercadoLíder Platinum"),
    ],
)
def test_power_seller(codigo, esperado):
    assert rotulo(POWER_SELLER, codigo) == esperado


@pytest.mark.parametrize(
    "codigo, esperado",
    [("new", "Novo"), ("used", "Usado"), ("refurbished", "Recondicionado"), ("not_specified", "Não especificada")],
)
def test_condicoes(codigo, esperado):
    assert rotulo(CONDICOES, codigo) == esperado


@pytest.mark.parametrize(
    "codigo, esperado",
    [
        ("active", "Ativo"),
        ("paused", "Pausado"),
        ("closed", "Finalizado"),
        ("under_review", "Em revisão"),
        ("inactive", "Inativo"),
    ],
)
def test_status(codigo, esperado):
    assert rotulo(STATUS, codigo) == esperado


@pytest.mark.parametrize(
    "tabela, codigo, esperado",
    [
        (ORIGENS, "catalogo", "Catálogo"),
        (ORIGENS, "busca_publica", "Busca pública"),
        (COBERTURAS, "catalogo", "Somente catálogo"),
        (COBERTURAS, "catalogo+busca_publica", "Catálogo e busca pública"),
        (VINCULOS, "catalogo_confirmado", "Produto de catálogo confirmado"),
        (VINCULOS, "gtin", "GTIN igual ao EAN"),
        (VINCULOS, "titulo", "Título"),
        (REGRAS, "abaixo_da_referencia", "Abaixo da referência"),
        (REGRAS, "nao_autorizado", "Não autorizado"),
        (REGRAS, "suspeita_falsificacao", "Anúncio suspeito, verificar"),
        (REGRAS, "termo_suspeito", "Termo suspeito no título"),
    ],
)
def test_outros_rotulos(tabela, codigo, esperado):
    assert rotulo(tabela, codigo) == esperado


def test_codigo_desconhecido_volta_cru():
    assert rotulo(NIVEIS, "6_purple") == "6_purple"
    assert rotulo(STATUS, "payment_required") == "payment_required"


def test_para_brasilia():
    convertido = para_brasilia(datetime(2026, 12, 14, 13, 0, tzinfo=timezone.utc))
    assert (convertido.hour, convertido.minute) == (10, 0)
    assert convertido.utcoffset() == FUSO_BRASILIA.utcoffset(None)


def test_para_brasilia_vira_o_dia():
    convertido = para_brasilia(datetime(2026, 12, 14, 1, 30, tzinfo=timezone.utc))
    assert (convertido.day, convertido.hour) == (13, 22)
