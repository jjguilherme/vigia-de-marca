import tomllib
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from vigia.textos import tokenizar


class ErroConfig(Exception):
    pass


STOPWORDS_PADRAO = (
    "a", "o", "as", "os", "e", "de", "da", "do", "das", "dos",
    "com", "sem", "para", "em", "no", "na", "por", "un", "und",
)


@dataclass(frozen=True)
class ConfigRegras:
    tolerancia: Decimal = Decimal("0.05")
    fator_suspeita: Decimal = Decimal("0.60")
    niveis_baixos: tuple[str, ...] = ("1_red", "2_orange")
    min_vendas: int = 10
    # Casam como sequência contígua de tokens inteiros, sem stemming: plurais e femininos entram aqui.
    termos_suspeitos: tuple[str, ...] = ("similar", "réplica", "primeira linha", "inspirado")
    # Na falta de preço no CSV: menor preço da loja oficial da marca, depois mediana dos autorizados.
    usar_referencia_estimada: bool = True
    min_amostra_mediana: int = 2
    # Preço < referência × fator marca suspeita mesmo sem sinal extra. Deve ficar entre 0 e fator_suspeita.
    fator_preco_extremo: Decimal = Decimal("0.30")


@dataclass(frozen=True)
class ConfigRelevancia:
    min_fracao_termos: Decimal = Decimal("0.6")
    stopwords: tuple[str, ...] = STOPWORDS_PADRAO


@dataclass(frozen=True)
class ConfigColeta:
    pausa_s: float = 0.25
    max_tentativas: int = 4
    timeout_s: float = 15
    max_anuncios_por_produto: int = 200
    max_produtos_catalogo_por_termo: int = 3
    usar_busca_publica: bool = True


@dataclass(frozen=True)
class ConfigArmazenamento:
    banco: str = "dados/vigia.db"


@dataclass(frozen=True)
class Config:
    regras: ConfigRegras = field(default_factory=ConfigRegras)
    relevancia: ConfigRelevancia = field(default_factory=ConfigRelevancia)
    coleta: ConfigColeta = field(default_factory=ConfigColeta)
    armazenamento: ConfigArmazenamento = field(default_factory=ConfigArmazenamento)


def _decimal(secao: str, chave: str, valor) -> Decimal:
    if isinstance(valor, bool) or not isinstance(valor, (int, float, str)):
        raise ErroConfig(f"[{secao}] {chave}: esperado número, veio {valor!r}")
    try:
        return Decimal(str(valor))
    except ArithmeticError as e:
        raise ErroConfig(f"[{secao}] {chave}: número inválido {valor!r}") from e


def _tipo(secao: str, chave: str, valor, tipo):
    if tipo in (int, float) and isinstance(valor, bool):
        raise ErroConfig(f"[{secao}] {chave}: esperado número, veio {valor!r}")
    if tipo is float and isinstance(valor, int):
        return float(valor)
    if not isinstance(valor, tipo):
        raise ErroConfig(f"[{secao}] {chave}: tipo inválido {valor!r}")
    return valor


def _lista_str(secao: str, chave: str, valor) -> tuple[str, ...]:
    if not isinstance(valor, list) or not all(isinstance(v, str) for v in valor):
        raise ErroConfig(f"[{secao}] {chave}: esperada lista de textos")
    return tuple(valor)


def carregar_config(caminho: Path | None = None) -> Config:
    """Lê o vigia.toml; chaves ausentes ficam com o padrão. Sem arquivo, tudo padrão."""
    if caminho is None or not Path(caminho).exists():
        return Config()
    try:
        with open(caminho, "rb") as f:
            dados = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ErroConfig(f"{caminho}: TOML inválido ({e})") from e

    padrao = Config()

    def ler(secao: str, chave: str, conversor):
        valor_padrao = getattr(getattr(padrao, secao), chave)
        bruto = dados.get(secao, {})
        if not isinstance(bruto, dict):
            raise ErroConfig(f"[{secao}] deveria ser uma seção")
        if chave not in bruto:
            return valor_padrao
        return conversor(secao, chave, bruto[chave])

    def tipo(t):
        return lambda secao, chave, valor: _tipo(secao, chave, valor, t)

    regras = ConfigRegras(
        tolerancia=ler("regras", "tolerancia", _decimal),
        fator_suspeita=ler("regras", "fator_suspeita", _decimal),
        niveis_baixos=ler("regras", "niveis_baixos", _lista_str),
        min_vendas=ler("regras", "min_vendas", tipo(int)),
        termos_suspeitos=ler("regras", "termos_suspeitos", _lista_str),
        usar_referencia_estimada=ler("regras", "usar_referencia_estimada", tipo(bool)),
        min_amostra_mediana=ler("regras", "min_amostra_mediana", tipo(int)),
        fator_preco_extremo=ler("regras", "fator_preco_extremo", _decimal),
    )
    for nome in ("tolerancia", "fator_suspeita"):
        if not (Decimal(0) <= getattr(regras, nome) < Decimal(1)):
            raise ErroConfig(f"[regras] {nome}: deve estar entre 0 e 1")
    if not (Decimal(0) < regras.fator_preco_extremo < regras.fator_suspeita):
        raise ErroConfig("[regras] fator_preco_extremo: deve ser maior que 0 e menor que fator_suspeita")
    if regras.min_amostra_mediana < 1:
        raise ErroConfig("[regras] min_amostra_mediana: deve ser pelo menos 1")
    for termo in regras.termos_suspeitos:
        if not tokenizar(termo):
            raise ErroConfig(f"[regras] termos_suspeitos: o termo {termo!r} não tem letras nem números")

    return Config(
        regras=regras,
        relevancia=ConfigRelevancia(
            min_fracao_termos=ler("relevancia", "min_fracao_termos", _decimal),
            stopwords=ler("relevancia", "stopwords", _lista_str),
        ),
        coleta=ConfigColeta(
            pausa_s=ler("coleta", "pausa_s", tipo(float)),
            max_tentativas=ler("coleta", "max_tentativas", tipo(int)),
            timeout_s=ler("coleta", "timeout_s", tipo(float)),
            max_anuncios_por_produto=ler("coleta", "max_anuncios_por_produto", tipo(int)),
            max_produtos_catalogo_por_termo=ler("coleta", "max_produtos_catalogo_por_termo", tipo(int)),
            usar_busca_publica=ler("coleta", "usar_busca_publica", tipo(bool)),
        ),
        armazenamento=ConfigArmazenamento(banco=ler("armazenamento", "banco", tipo(str))),
    )
