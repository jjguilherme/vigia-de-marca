from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class Produto:
    marca: str
    sku: str
    ean: str | None
    nome_produto: str
    termo_busca: str | None
    preco_referencia: Decimal | None


@dataclass(frozen=True)
class Vendedor:
    seller_id: int | None
    nickname: str | None = None
    nivel: str | None = None
    power_seller: str | None = None
    transacoes_total: int | None = None
    transacoes_concluidas: int | None = None
    avaliacoes_negativas: Decimal | None = None
    reputacao_coletada: bool = False


@dataclass(frozen=True)
class Anuncio:
    item_id: str
    sku: str
    titulo: str | None
    preco: Decimal | None
    preco_original: Decimal | None
    moeda: str | None
    condicao: str | None
    permalink: str | None
    status: str | None
    catalog_product_id: str | None
    gtin: str | None
    marca_atributo: str | None
    vendidos: int | None
    disponiveis: int | None
    vendedor: Vendedor
    origem: str
    coletado_em: datetime
    loja_oficial_id: int | None = None


@dataclass(frozen=True)
class ProdutoCatalogo:
    """Produto de catálogo como veio de /products/search. `via`: "ean" ou "termo".

    O coletor só relata; quem decide se o catálogo é mesmo do produto é a relevância."""

    product_id: str
    nome: str | None
    marca: str | None
    gtin: str | None
    via: str


@dataclass(frozen=True)
class LojaOficial:
    """Entrada de GET /users/{seller_id}/brands: a loja oficial que a API atribui ao vendedor."""

    official_store_id: int
    nome: str | None
    seller_id: int


@dataclass(frozen=True)
class ResultadoColeta:
    produto: Produto
    anuncios: tuple[Anuncio, ...]
    avisos: tuple[str, ...]
    cobertura: str
    anuncios_listados: int = 0
    catalogos: tuple[ProdutoCatalogo, ...] = ()
    lojas_oficiais: tuple[LojaOficial, ...] = ()


REFERENCIA_CSV = "csv"
REFERENCIA_LOJA_OFICIAL = "loja_oficial"
REFERENCIA_MEDIANA = "mediana_autorizados"


@dataclass(frozen=True)
class Referencia:
    """Preço de referência de um SKU e de onde ele veio.

    `amostra`: anúncios usados na estimativa (0 para o CSV). `a_confirmar`: a loja oficial que deu a
    referência não está na lista de autorizados (ou a lista não foi informada)."""

    valor: Decimal
    fonte: str
    amostra: int = 0
    a_confirmar: bool = False

    @property
    def estimada(self) -> bool:
        return self.fonte != REFERENCIA_CSV


@dataclass(frozen=True)
class Marcacao:
    regra: str
    motivo: str
    # Só na suspeita: por qual caminho ela veio ("sinais" e/ou "preco_extremo").
    caminhos: tuple[str, ...] = ()


@dataclass(frozen=True)
class AnuncioAvaliado:
    anuncio: Anuncio
    relevante: bool
    motivo_descarte: str | None = None
    marcacoes: tuple[Marcacao, ...] = ()
    regras_nao_avaliadas: tuple[str, ...] = ()
    vinculo: str | None = None  # "catalogo_confirmado" | "gtin" | "titulo"; None se descartado
    titulo_com_marca: bool | None = None

    def tem(self, regra: str) -> bool:
        return any(m.regra == regra for m in self.marcacoes)


@dataclass(frozen=True)
class Autorizados:
    seller_ids: frozenset[str] = field(default_factory=frozenset)
    nicknames: frozenset[str] = field(default_factory=frozenset)
