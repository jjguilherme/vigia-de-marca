from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from statistics import median

from vigia.config import Config, ConfigRegras
from vigia.modelos import (
    REFERENCIA_CSV,
    REFERENCIA_LOJA_OFICIAL,
    REFERENCIA_MEDIANA,
    Anuncio,
    AnuncioAvaliado,
    Autorizados,
    LojaOficial,
    Marcacao,
    Produto,
    Referencia,
    ResultadoColeta,
)
from vigia.relevancia import TITULO, Relevancia, avaliar_relevancia, catalogos_confirmados
from vigia.rotulos import CONDICOES, CORES_NIVEL, rotulo
from vigia.textos import contem_sequencia, tokenizar

ABAIXO_DA_REFERENCIA = "abaixo_da_referencia"
NAO_AUTORIZADO = "nao_autorizado"
SUSPEITA_FALSIFICACAO = "suspeita_falsificacao"
TERMO_SUSPEITO = "termo_suspeito"

# Caminhos da suspeita (Marcacao.caminhos).
CAMINHO_SINAIS = "sinais"
CAMINHO_PRECO_EXTREMO = "preco_extremo"

CENTAVO = Decimal("0.01")

# Como a fonte da referência aparece nos motivos.
_FONTE_NO_MOTIVO = {
    REFERENCIA_LOJA_OFICIAL: "loja oficial",
    REFERENCIA_MEDIANA: "mediana dos autorizados",
}

# Sentinela: sem `referencia` explícita, aplicar_regras usa o preço do CSV.
_DO_CSV = object()


def brl(valor: Decimal, limite: bool = False) -> str:
    """Sempre 2 casas. Um limite é exibido arredondado para cima no centavo: para preços em
    centavos, p < L equivale a p < teto(L), então o texto não esconde por que 37,91 não marcou
    (limite exato 37,905, exibido 37,91). A comparação continua sobre o valor exato."""
    modo = ROUND_CEILING if limite else ROUND_HALF_UP
    texto = f"{valor.quantize(CENTAVO, rounding=modo):.2f}"
    return "R$ " + texto.replace(".", ",")


def percentual(fracao: Decimal) -> str:
    return f"{(fracao * 100).normalize():f}%"


def descrever_referencia(referencia: Referencia) -> str:
    """"R$ 39,90" (CSV) ou "referência estimada R$ 59,90 (loja oficial)"."""
    if not referencia.estimada:
        return brl(referencia.valor)
    fonte = _FONTE_NO_MOTIVO.get(referencia.fonte, referencia.fonte)
    return f"referência estimada {brl(referencia.valor)} ({fonte})"


def autorizado(anuncio: Anuncio, autorizados: Autorizados) -> bool | None:
    """True/False; None se não dá para saber (vendedor sem id nem nickname)."""
    v = anuncio.vendedor
    if v.seller_id is not None and str(v.seller_id) in autorizados.seller_ids:
        return True
    if v.nickname and v.nickname.casefold() in autorizados.nicknames:
        return True
    if v.seller_id is None and not v.nickname:
        return None
    return False


# --- termos suspeitos ------------------------------------------------------------------------


def termos_no_titulo(titulo: str | None, produto: Produto, termos: tuple[str, ...]) -> list[str]:
    """Termos do toml presentes no título como sequência de tokens inteiros.

    Um termo cujos tokens aparecem todos no nome do produto é ignorado (o produto pode se chamar
    "... Primeira Linha")."""
    if not titulo:
        return []
    tokens = tokenizar(titulo)
    do_produto = set(tokenizar(produto.nome_produto))
    achados = []
    for termo in termos:
        seq = tokenizar(termo)
        if seq and not set(seq) <= do_produto and contem_sequencia(tokens, seq):
            achados.append(termo)
    return achados


# --- sinais extras da suspeita ---------------------------------------------------------------


def sinais_extras(
    anuncio: Anuncio,
    config: ConfigRegras,
    relevancia: Relevancia | None = None,
    termos: list[str] | None = None,
) -> list[str]:
    """Sinais avaliáveis de suspeita. Dado não coletado nunca vira sinal."""
    sinais = []
    v = anuncio.vendedor
    if v.reputacao_coletada:
        if v.nivel is None:
            sinais.append("vendedor sem reputação")
        elif v.nivel in config.niveis_baixos:
            sinais.append(f"reputação baixa ({rotulo(CORES_NIVEL, v.nivel)})")
    if anuncio.vendidos is not None:
        if anuncio.vendidos < config.min_vendas:
            sinais.append(f"poucas vendas no anúncio ({anuncio.vendidos})")
    elif v.reputacao_coletada and v.transacoes_concluidas is not None:
        if v.transacoes_concluidas < config.min_vendas:
            sinais.append(f"poucas vendas do vendedor ({v.transacoes_concluidas} concluídas)")
    if anuncio.condicao is not None and anuncio.condicao != "new":
        sinais.append(f"condição {rotulo(CONDICOES, anuncio.condicao).lower()}")
    # Vinculado por catálogo/GTIN mas sem a marca no título. Título ausente não conta (None).
    if relevancia is not None and relevancia.vinculo not in (None, TITULO) and relevancia.titulo_com_marca is False:
        sinais.append("título não contém a marca")
    for termo in termos or ():
        sinais.append(f'termo "{termo}" no título')
    return sinais


# --- referência ------------------------------------------------------------------------------


def _quem(anuncio: Anuncio) -> str:
    v = anuncio.vendedor
    return v.nickname or f"id {v.seller_id}"


def referencia_do_produto(
    produto: Produto,
    relevantes: list[Anuncio],
    lojas_oficiais: tuple[LojaOficial, ...],
    autorizados: Autorizados | None,
    config: ConfigRegras,
) -> tuple[Referencia | None, list[str]]:
    """(referência, avisos). Precedência: CSV > menor preço da loja oficial da marca > mediana
    dos autorizados > nenhuma.

    A loja oficial só conta se /users/{id}/brands do próprio vendedor devolver aquela loja com o
    nome igual à marca (nunca pelo nickname). Ela não precisa estar na lista de autorizados: nesse
    caso a referência é usada com aviso para confirmar. A amostra inclui o próprio anúncio
    (circularidade aceita: a comparação estrita impede que ele fique abaixo de si mesmo)."""
    if produto.preco_referencia is not None:
        return Referencia(produto.preco_referencia, REFERENCIA_CSV), []
    if not config.usar_referencia_estimada:
        return None, []

    avisos: list[str] = []
    marca = tokenizar(produto.marca)
    lojas_da_marca = {
        (loja.official_store_id, loja.seller_id)
        for loja in lojas_oficiais
        if marca and loja.nome is not None and tokenizar(loja.nome) == marca
    }
    nomes = {(loja.official_store_id, loja.seller_id): loja.nome for loja in lojas_oficiais}

    da_loja: list[Anuncio] = []
    avisadas: set[tuple[int, int | None]] = set()
    for a in relevantes:
        if a.loja_oficial_id is None:
            continue
        chave = (a.loja_oficial_id, a.vendedor.seller_id)
        if chave in lojas_da_marca:
            if a.condicao == "new" and a.preco is not None:
                da_loja.append(a)
        elif chave not in avisadas:
            avisadas.add(chave)
            avisos.append(
                f"Loja oficial {a.loja_oficial_id} do vendedor {_quem(a)} não pôde ser confirmada como da marca"
            )

    if da_loja:
        menor = min(da_loja, key=lambda a: a.preco)
        situacao = None if autorizados is None else autorizado(menor, autorizados)
        a_confirmar = situacao is not True
        if a_confirmar:
            nome = nomes.get((menor.loja_oficial_id, menor.vendedor.seller_id)) or menor.loja_oficial_id
            lista = (
                "e a lista de autorizados não foi informada"
                if autorizados is None
                else "que não está na sua lista de autorizados"
            )
            avisos.append(
                f"Referência estimada pela loja oficial {nome} (vendedor {_quem(menor)}), {lista}: "
                "confirme se esse vendedor é da marca"
            )
        valor = menor.preco.quantize(CENTAVO, rounding=ROUND_HALF_UP)
        return Referencia(valor, REFERENCIA_LOJA_OFICIAL, len(da_loja), a_confirmar), avisos

    if autorizados is not None:
        amostra = [
            a.preco
            for a in relevantes
            if a.condicao == "new" and a.preco is not None and autorizado(a, autorizados) is True
        ]
        if len(amostra) >= config.min_amostra_mediana:
            valor = Decimal(median(amostra)).quantize(CENTAVO, rounding=ROUND_HALF_UP)
            return Referencia(valor, REFERENCIA_MEDIANA, len(amostra)), avisos

    return None, avisos


# --- regras ----------------------------------------------------------------------------------


def aplicar_regras(
    anuncio: Anuncio,
    produto: Produto,
    autorizados: Autorizados | None,
    config: ConfigRegras,
    relevancia: Relevancia | None = None,
    referencia: Referencia | None = _DO_CSV,  # type: ignore[assignment]
) -> tuple[tuple[Marcacao, ...], tuple[str, ...]]:
    """(marcações, regras não avaliadas). Comparações estritas: preço igual ao limite não marca.

    Sem `referencia`, usa o preço do CSV (atalho para testes e chamadas avulsas)."""
    if referencia is _DO_CSV:
        referencia = (
            Referencia(produto.preco_referencia, REFERENCIA_CSV) if produto.preco_referencia is not None else None
        )
    marcacoes: list[Marcacao] = []
    nao_avaliadas: list[str] = []

    if config.termos_suspeitos and anuncio.titulo:
        termos = termos_no_titulo(anuncio.titulo, produto, config.termos_suspeitos)
        if termos:
            marcacoes.append(
                Marcacao(TERMO_SUSPEITO, "; ".join(f'título contém o termo "{t}"' for t in termos))
            )
    else:
        termos = []
        nao_avaliadas.append(TERMO_SUSPEITO)

    preco = anuncio.preco
    if referencia is None or preco is None:
        nao_avaliadas += [ABAIXO_DA_REFERENCIA, SUSPEITA_FALSIFICACAO]
    else:
        ref = referencia.valor
        desc = descrever_referencia(referencia)
        limite = ref * (Decimal(1) - config.tolerancia)
        if preco < limite:
            marcacoes.append(
                Marcacao(
                    ABAIXO_DA_REFERENCIA,
                    f"preço {brl(preco)} abaixo de {desc} − {percentual(config.tolerancia)}"
                    f" (limite {brl(limite, limite=True)})",
                )
            )
        partes, caminhos = [], []
        limite_suspeita = ref * config.fator_suspeita
        sinais = sinais_extras(anuncio, config, relevancia, termos)
        if preco < limite_suspeita and sinais:
            partes.append(
                f"preço {brl(preco)} abaixo de {percentual(config.fator_suspeita)} da"
                f" {desc if referencia.estimada else 'referência ' + desc}"
                f" ({brl(limite_suspeita, limite=True)}); sinais: {'; '.join(sinais)}"
            )
            caminhos.append(CAMINHO_SINAIS)
        limite_extremo = ref * config.fator_preco_extremo
        if preco < limite_extremo:
            partes.append(
                f"preço extremo: {brl(preco)} é menos de {percentual(config.fator_preco_extremo)} da"
                f" {desc if referencia.estimada else 'referência ' + desc}"
                f" (limite {brl(limite_extremo, limite=True)})"
            )
            caminhos.append(CAMINHO_PRECO_EXTREMO)
        if partes:
            marcacoes.append(Marcacao(SUSPEITA_FALSIFICACAO, " | ".join(partes), tuple(caminhos)))

    if autorizados is None:
        nao_avaliadas.append(NAO_AUTORIZADO)
    else:
        situacao = autorizado(anuncio, autorizados)
        if situacao is None:
            nao_avaliadas.append(NAO_AUTORIZADO)
        elif not situacao:
            marcacoes.append(Marcacao(NAO_AUTORIZADO, f"vendedor {_quem(anuncio)} fora da lista de autorizados"))

    return tuple(marcacoes), tuple(nao_avaliadas)


@dataclass(frozen=True)
class Avaliacao:
    referencia: Referencia | None
    avaliados: list[AnuncioAvaliado]
    avisos: tuple[str, ...] = ()


def avaliar_coleta(resultado: ResultadoColeta, autorizados: Autorizados | None, config: Config) -> Avaliacao:
    """Duas passagens: relevância de todos → referência do SKU (pede os relevantes) → regras."""
    produto = resultado.produto
    confirmados = catalogos_confirmados(resultado.catalogos, produto, config.relevancia)
    relevancias = [
        (a, avaliar_relevancia(a, produto, config.relevancia, confirmados)) for a in resultado.anuncios
    ]
    referencia, avisos = referencia_do_produto(
        produto,
        [a for a, rel in relevancias if rel.relevante],
        resultado.lojas_oficiais,
        autorizados,
        config.regras,
    )
    avaliados = []
    for anuncio, rel in relevancias:
        if not rel.relevante:
            avaliados.append(
                AnuncioAvaliado(anuncio, relevante=False, motivo_descarte=rel.motivo_descarte,
                                titulo_com_marca=rel.titulo_com_marca)
            )
            continue
        marcacoes, nao_avaliadas = aplicar_regras(anuncio, produto, autorizados, config.regras, rel, referencia)
        avaliados.append(
            AnuncioAvaliado(anuncio, relevante=True, marcacoes=marcacoes, regras_nao_avaliadas=nao_avaliadas,
                            vinculo=rel.vinculo, titulo_com_marca=rel.titulo_com_marca)
        )
    return Avaliacao(referencia, avaliados, tuple(avisos))
