from dataclasses import dataclass
from decimal import Decimal

from vigia.config import ConfigRelevancia
from vigia.modelos import Anuncio, Produto, ProdutoCatalogo
from vigia.textos import contem_sequencia, so_digitos_sem_zeros, tokenizar

CATALOGO_CONFIRMADO = "catalogo_confirmado"
GTIN = "gtin"
TITULO = "titulo"


@dataclass(frozen=True)
class Relevancia:
    """`vinculo` diz por que o anúncio é do produto (None se descartado).

    `titulo_com_marca` é None quando o anúncio não tem título (dado não coletado)."""

    vinculo: str | None
    motivo_descarte: str | None
    titulo_com_marca: bool | None

    @property
    def relevante(self) -> bool:
        return self.motivo_descarte is None


def termos_do_produto(produto: Produto, config: ConfigRelevancia) -> list[str]:
    """Tokens de nome_produto sem a marca e sem stopwords, sem repetição, na ordem."""
    marca = set(tokenizar(produto.marca))
    stopwords = set(config.stopwords)
    termos: list[str] = []
    for t in tokenizar(produto.nome_produto):
        if t not in marca and t not in stopwords and t not in termos:
            termos.append(t)
    return termos


def _motivo_pelo_titulo(titulo: str | None, produto: Produto, config: ConfigRelevancia) -> str | None:
    """Critério de título: None se o texto é do produto; senão o motivo."""
    if not titulo:
        return "anúncio sem título"
    tokens = tokenizar(titulo)
    marca = tokenizar(produto.marca)
    if marca and not contem_sequencia(tokens, marca):
        return f"título não contém a marca {produto.marca!r}"
    termos = termos_do_produto(produto, config)
    if not termos:
        return None
    presentes = set(tokens)
    encontrados = sum(1 for t in termos if t in presentes)
    fracao = Decimal(encontrados) / Decimal(len(termos))
    if fracao < config.min_fracao_termos:
        faltam = ", ".join(t for t in termos if t not in presentes)
        return f"título tem {encontrados} de {len(termos)} termos do produto (faltam: {faltam})"
    return None


def catalogos_confirmados(
    catalogos: tuple[ProdutoCatalogo, ...] | list[ProdutoCatalogo], produto: Produto, config: ConfigRelevancia
) -> frozenset[str]:
    """IDs dos catálogos que são mesmo deste produto.

    - via EAN: o GTIN do catálogo está ausente ou é igual ao EAN;
    - via termo: o BRAND normalizado é a marca **e** o nome passa no critério de título.
      O BRAND sozinho não basta: o termo do kit pode devolver o shampoo da mesma marca.
    """
    ean = so_digitos_sem_zeros(produto.ean)
    marca = tokenizar(produto.marca)
    confirmados = set()
    for c in catalogos:
        if c.via == "ean":
            gtin = so_digitos_sem_zeros(c.gtin)
            if ean is not None and (gtin is None or gtin == ean):
                confirmados.add(c.product_id)
        elif c.via == "termo":
            if marca and c.marca is not None and tokenizar(c.marca) == marca:
                if _motivo_pelo_titulo(c.nome, produto, config) is None:
                    confirmados.add(c.product_id)
    return frozenset(confirmados)


def avaliar_relevancia(
    anuncio: Anuncio,
    produto: Produto,
    config: ConfigRelevancia,
    confirmados: frozenset[str] = frozenset(),
) -> Relevancia:
    """Precedência: catálogo confirmado > GTIN igual ao EAN deste SKU > critério de título.

    Um GTIN de outro SKU indica outro produto, então só o EAN deste SKU vincula."""
    marca = tokenizar(produto.marca)
    titulo_com_marca = None
    if anuncio.titulo:
        titulo_com_marca = (not marca) or contem_sequencia(tokenizar(anuncio.titulo), marca)

    if anuncio.catalog_product_id is not None and anuncio.catalog_product_id in confirmados:
        return Relevancia(CATALOGO_CONFIRMADO, None, titulo_com_marca)
    ean = so_digitos_sem_zeros(produto.ean)
    if ean is not None and so_digitos_sem_zeros(anuncio.gtin) == ean:
        return Relevancia(GTIN, None, titulo_com_marca)
    motivo = _motivo_pelo_titulo(anuncio.titulo, produto, config)
    return Relevancia(TITULO if motivo is None else None, motivo, titulo_com_marca)
