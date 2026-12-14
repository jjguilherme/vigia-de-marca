import re
import unicodedata


def normalizar(texto: str) -> str:
    """Minúsculas e sem acentos."""
    decomposto = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in decomposto if not unicodedata.combining(c))
    return sem_acento.lower()


def tokenizar(texto: str) -> list[str]:
    # Dígitos e letras viram tokens separados para "300ml" casar com "300 mL".
    return re.findall(r"[a-z]+|[0-9]+", normalizar(texto))


def contem_sequencia(tokens: list[str], sequencia: list[str]) -> bool:
    """`sequencia` aparece contígua em `tokens`, token a token (sem casar pedaço de palavra)."""
    n = len(sequencia)
    return n > 0 and any(tokens[i : i + n] == sequencia for i in range(len(tokens) - n + 1))


def so_digitos_sem_zeros(codigo: str | None) -> str | None:
    """GTIN/EAN comparável: só os dígitos, sem zeros à esquerda ("07899..." == "7899...")."""
    if codigo is None:
        return None
    digitos = "".join(c for c in codigo if c.isdigit()).lstrip("0")
    return digitos or None


def slug(texto: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", normalizar(texto))
    return s.strip("_")[:80]
