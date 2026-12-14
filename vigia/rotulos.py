"""Tradução dos códigos da API para o relatório. O banco guarda o código cru."""

from datetime import datetime, timedelta, timezone

# Offset fixo: sem horário de verão desde 2019, e o zoneinfo no Windows sem tzdata falha.
FUSO_BRASILIA = timezone(timedelta(hours=-3), "BRT")

CORES_NIVEL = {
    "5_green": "Verde",
    "4_light_green": "Verde-claro",
    "3_yellow": "Amarela",
    "2_orange": "Laranja",
    "1_red": "Vermelha",
}

# None = reputação coletada, mas o vendedor não tem histórico.
NIVEIS: dict[str | None, str] = {
    "5_green": "Verde (excelente)",
    "4_light_green": "Verde-claro (boa)",
    "3_yellow": "Amarela (regular)",
    "2_orange": "Laranja (baixa)",
    "1_red": "Vermelha (muito baixa)",
    None: "Sem reputação (sem histórico)",
}

POWER_SELLER: dict[str | None, str] = {
    None: "Não é MercadoLíder",
    "silver": "MercadoLíder",
    "gold": "MercadoLíder Gold",
    "platinum": "MercadoLíder Platinum",
}

CONDICOES = {
    "new": "Novo",
    "used": "Usado",
    "refurbished": "Recondicionado",
    "not_specified": "Não especificada",
}

STATUS = {
    "active": "Ativo",
    "paused": "Pausado",
    "closed": "Finalizado",
    "under_review": "Em revisão",
    "inactive": "Inativo",
}

ORIGENS = {
    "catalogo": "Catálogo",
    "busca_publica": "Busca pública",
}

COBERTURAS = {
    "catalogo": "Somente catálogo",
    "catalogo+busca_publica": "Catálogo e busca pública",
}

VINCULOS = {
    "catalogo_confirmado": "Produto de catálogo confirmado",
    "gtin": "GTIN igual ao EAN",
    "titulo": "Título",
}

REGRAS = {
    "abaixo_da_referencia": "Abaixo da referência",
    "nao_autorizado": "Não autorizado",
    "suspeita_falsificacao": "Anúncio suspeito, verificar",
    "termo_suspeito": "Termo suspeito no título",
}


def rotulo(tabela: dict, codigo):
    """Rótulo legível; código desconhecido volta cru."""
    return tabela.get(codigo, codigo)


def para_brasilia(momento: datetime) -> datetime:
    return momento.astimezone(FUSO_BRASILIA)
