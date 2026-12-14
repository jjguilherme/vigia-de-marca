from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from vigia.coleta.coletor_ml import AVISO_BUSCA_PUBLICA_403
from vigia.config import Config
from vigia.modelos import (
    REFERENCIA_LOJA_OFICIAL,
    REFERENCIA_MEDIANA,
    AnuncioAvaliado,
    Autorizados,
    Produto,
    Referencia,
    ResultadoColeta,
    Vendedor,
)
from vigia.regras import (
    ABAIXO_DA_REFERENCIA,
    CAMINHO_PRECO_EXTREMO,
    CAMINHO_SINAIS,
    NAO_AUTORIZADO,
    SUSPEITA_FALSIFICACAO,
    TERMO_SUSPEITO,
    Avaliacao,
    autorizado,
    percentual,
    sinais_extras,
    termos_no_titulo,
)
from vigia.relevancia import Relevancia
from vigia.rotulos import (
    CONDICOES,
    COBERTURAS,
    NIVEIS,
    ORIGENS,
    POWER_SELLER,
    REGRAS,
    STATUS,
    VINCULOS,
    para_brasilia,
    rotulo,
)

AVISO_DEMO = "DADOS FICTÍCIOS – DEMONSTRAÇÃO"
NAO_COLETADO = "não coletado"
NAO_AVALIADO = "não avaliado"
COBERTURA_COMPLETA = "catalogo+busca_publica"
SEM_REFERENCIA = "Sem referência"


def exibir(valor: Any) -> Any:
    """Único ponto em que dado ausente (None) vira texto no relatório (Excel e texto)."""
    return NAO_COLETADO if valor is None else valor


def exibir_nivel(vendedor: Vendedor) -> str:
    """Reputação legível. Não coletada ≠ coletada sem histórico (level_id null)."""
    if not vendedor.reputacao_coletada:
        return exibir(None)
    return rotulo(NIVEIS, vendedor.nivel)


def exibir_power_seller(vendedor: Vendedor) -> str:
    if not vendedor.reputacao_coletada:
        return exibir(None)
    return rotulo(POWER_SELLER, vendedor.power_seller)


def nome_vendedor(vendedor: Vendedor) -> str:
    return vendedor.nickname or f"id {vendedor.seller_id}"


def _chave_vendedor(vendedor: Vendedor) -> str:
    return str(vendedor.seller_id) if vendedor.seller_id is not None else f"nick:{vendedor.nickname}"


def _situacao_regra(avaliado: AnuncioAvaliado, regra: str) -> str:
    if not avaliado.relevante:
        return "descartado"
    if regra in avaliado.regras_nao_avaliadas:
        return NAO_AVALIADO
    return "sim" if avaliado.tem(regra) else "não"


def _sim_nao(valor: bool | None) -> str:
    return exibir(None) if valor is None else ("sim" if valor else "não")


def _n(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


def caminhos_suspeita(avaliado: AnuncioAvaliado) -> tuple[str, ...]:
    for m in avaliado.marcacoes:
        if m.regra == SUSPEITA_FALSIFICACAO:
            return m.caminhos
    return ()


def descrever_fonte_referencia(referencia: Referencia | None) -> str:
    """Coluna "Fonte da referência" (Resumo e Anuncios)."""
    if referencia is None:
        return SEM_REFERENCIA
    if referencia.fonte == REFERENCIA_LOJA_OFICIAL:
        texto = (
            "Referência estimada: menor preço da loja oficial "
            f"({_n(referencia.amostra, 'anúncio', 'anúncios')})"
        )
    elif referencia.fonte == REFERENCIA_MEDIANA:
        texto = (
            f"Referência estimada: mediana de {_n(referencia.amostra, 'anúncio', 'anúncios')} "
            "de vendedores autorizados"
        )
    else:
        texto = "Tabela da marca (CSV)"
    return texto + (" – confirmar" if referencia.a_confirmar else "")


def diferenca_abaixo(avaliado: AnuncioAvaliado, referencia: Referencia | None) -> Decimal | None:
    """Fração abaixo da referência (0,624 = 62,4% abaixo); None se não está abaixo ou não dá para calcular."""
    preco = avaliado.anuncio.preco
    if referencia is None or preco is None or not avaliado.tem(ABAIXO_DA_REFERENCIA) or referencia.valor <= 0:
        return None
    return (referencia.valor - preco) / referencia.valor


def formatar_fracao(fracao: Decimal) -> str:
    """0,6241 → "62,4%" (texto: a aba BPP junta tudo numa frase)."""
    return f"{(fracao * 100).quantize(Decimal('0.1'))}%".replace(".", ",")


def sinais_observados(avaliado: AnuncioAvaliado, produto: Produto, referencia: Referencia | None,
                      config: Config) -> str:
    """Frase única da aba BPP: "preço 62,4% abaixo da referência; reputação baixa (Laranja); ...".

    Reaproveita os sinais da regra de suspeita: o texto é o mesmo dos motivos."""
    partes = []
    diferenca = diferenca_abaixo(avaliado, referencia)
    if diferenca is not None:
        estimada = " estimada" if referencia is not None and referencia.estimada else ""
        partes.append(f"preço {formatar_fracao(diferenca)} abaixo da referência{estimada}")
    if CAMINHO_PRECO_EXTREMO in caminhos_suspeita(avaliado):
        partes.append(
            f"preço extremo (menos de {percentual(config.regras.fator_preco_extremo)} da referência)"
        )
    relevancia = Relevancia(avaliado.vinculo, avaliado.motivo_descarte, avaliado.titulo_com_marca)
    termos = termos_no_titulo(avaliado.anuncio.titulo, produto, config.regras.termos_suspeitos)
    partes += sinais_extras(avaliado.anuncio, config.regras, relevancia, termos)
    return "; ".join(partes)


@dataclass(frozen=True)
class ResumoProduto:
    produto: Produto
    listados: int
    detalhados: int
    descartados: int
    relevantes: int
    vendedores_distintos: int
    abaixo: int
    suspeitos: int
    nao_autorizados: int
    menor_preco: Decimal | None
    cobertura: str
    avisos: tuple[str, ...]
    referencia: Referencia | None = None
    termo_suspeito: int = 0


@dataclass(frozen=True)
class LinhaVendedor:
    vendedor: Vendedor
    autorizado: bool | None
    anuncios: int
    suspeitos: int
    termo: int
    nao_autorizados: int
    abaixo: int
    maior_diferenca: Decimal | None
    skus: tuple[str, ...]
    item_ids: tuple[str, ...]

    @property
    def nome(self) -> str:
        return nome_vendedor(self.vendedor)


@dataclass(frozen=True)
class Levantamento:
    marca: str
    fonte: str
    demo: bool
    coletado_em: datetime
    config: Config
    autorizados: Autorizados | None
    produtos: tuple[ResumoProduto, ...]
    avaliados: tuple[AnuncioAvaliado, ...]

    def _soma(self, campo: str) -> int:
        return sum(getattr(p, campo) for p in self.produtos)

    @property
    def listados(self) -> int:
        return self._soma("listados")

    @property
    def detalhados(self) -> int:
        return self._soma("detalhados")

    @property
    def descartados(self) -> int:
        return self._soma("descartados")

    @property
    def relevantes(self) -> int:
        return self._soma("relevantes")

    @property
    def abaixo(self) -> int:
        return self._soma("abaixo")

    @property
    def suspeitos(self) -> int:
        return self._soma("suspeitos")

    @property
    def nao_autorizados(self) -> int:
        return self._soma("nao_autorizados")

    @property
    def termo_suspeito(self) -> int:
        return self._soma("termo_suspeito")

    @property
    def nao_detalhados(self) -> int:
        return self.listados - self.detalhados

    @property
    def coletado_em_brasilia(self) -> datetime:
        return para_brasilia(self.coletado_em)

    def referencia_do_sku(self, sku: str) -> Referencia | None:
        resumo = self.resumo_do_sku(sku)
        return resumo.referencia if resumo is not None else None

    def resumo_do_sku(self, sku: str) -> "ResumoProduto | None":
        for p in self.produtos:
            if p.produto.sku == sku:
                return p
        return None

    def _vendedores(self, regra: str | None = None) -> int:
        return len(
            {
                _chave_vendedor(a.anuncio.vendedor)
                for a in self.avaliados
                if a.relevante and (regra is None or a.tem(regra))
            }
        )

    @property
    def vendedores_distintos(self) -> int:
        return self._vendedores()

    @property
    def vendedores_nao_autorizados(self) -> int:
        return self._vendedores(NAO_AUTORIZADO)

    @property
    def produtos_sem_referencia(self) -> int:
        return sum(1 for p in self.produtos if p.referencia is None)

    def _produtos_com_fonte(self, fonte: str) -> int:
        return sum(1 for p in self.produtos if p.referencia is not None and p.referencia.fonte == fonte)

    @property
    def produtos_referencia_loja(self) -> int:
        return self._produtos_com_fonte(REFERENCIA_LOJA_OFICIAL)

    @property
    def produtos_referencia_mediana(self) -> int:
        return self._produtos_com_fonte(REFERENCIA_MEDIANA)

    @property
    def produtos_referencia_estimada(self) -> int:
        return self.produtos_referencia_loja + self.produtos_referencia_mediana

    @property
    def cobertura(self) -> str:
        if self.produtos and all(p.cobertura == COBERTURA_COMPLETA for p in self.produtos):
            return COBERTURA_COMPLETA
        return "catalogo"

    @property
    def avisos(self) -> list[str]:
        # O 403 da busca pública desliga a estratégia para a execução inteira, não só para um SKU.
        return [
            aviso if aviso == AVISO_BUSCA_PUBLICA_403 else f"{p.produto.sku}: {aviso}"
            for p in self.produtos
            for aviso in p.avisos
        ]

    @property
    def avisos_referencia_a_confirmar(self) -> list[str]:
        return [
            f"{p.produto.sku}: {aviso}"
            for p in self.produtos
            if p.referencia is not None and p.referencia.a_confirmar
            for aviso in p.avisos
            if aviso.startswith("Referência estimada pela loja oficial")
        ]

    def ranking_vendedores(self) -> list[LinhaVendedor]:
        """Uma linha por vendedor com anúncio relevante. Ordem lexicográfica, sem pesos:
        suspeitos ↓, termo ↓, não autorizados ↓, abaixo ↓, nome ↑."""
        grupos: dict[str, list[AnuncioAvaliado]] = {}
        for a in self.avaliados:
            if a.relevante:
                grupos.setdefault(_chave_vendedor(a.anuncio.vendedor), []).append(a)
        linhas = []
        for lista in grupos.values():
            vendedor = lista[0].anuncio.vendedor
            diferencas = [
                d for a in lista if (d := diferenca_abaixo(a, self.referencia_do_sku(a.anuncio.sku))) is not None
            ]
            linhas.append(
                LinhaVendedor(
                    vendedor=vendedor,
                    autorizado=None if self.autorizados is None else autorizado(lista[0].anuncio, self.autorizados),
                    anuncios=len(lista),
                    suspeitos=sum(a.tem(SUSPEITA_FALSIFICACAO) for a in lista),
                    termo=sum(a.tem(TERMO_SUSPEITO) for a in lista),
                    nao_autorizados=sum(a.tem(NAO_AUTORIZADO) for a in lista),
                    abaixo=sum(a.tem(ABAIXO_DA_REFERENCIA) for a in lista),
                    maior_diferenca=max(diferencas) if diferencas else None,
                    skus=tuple(dict.fromkeys(a.anuncio.sku for a in lista)),
                    item_ids=tuple(a.anuncio.item_id for a in lista),
                )
            )
        linhas.sort(key=lambda v: (-v.suspeitos, -v.termo, -v.nao_autorizados, -v.abaixo, v.nome.casefold()))
        return linhas

    @property
    def para_verificar(self) -> list[AnuncioAvaliado]:
        """Relevantes com suspeita ou termo suspeito, na ordem do ranking de vendedores."""
        posicao = {_chave_vendedor(v.vendedor): i for i, v in enumerate(self.ranking_vendedores())}
        escolhidos = [
            a for a in self.avaliados if a.relevante and (a.tem(SUSPEITA_FALSIFICACAO) or a.tem(TERMO_SUSPEITO))
        ]
        # sort é estável: dentro do mesmo vendedor, mantém a ordem da coleta.
        return sorted(escolhidos, key=lambda a: posicao[_chave_vendedor(a.anuncio.vendedor)])

    def frases_resumo(self) -> list[str]:
        """Bloco "Em resumo": linguagem simples, nenhuma frase começa com SKU, TOTAL ou código."""
        momento = self.coletado_em_brasilia
        frases = [
            f"Analisamos {_n(len(self.produtos), 'produto', 'produtos')} da marca {self.marca} no Mercado Livre "
            f"em {momento:%d/%m/%Y} às {momento:%H:%M} (horário de Brasília).",
            f"Encontramos {_n(self.relevantes, 'anúncio', 'anúncios')} desses produtos, de "
            f"{_n(self.vendedores_distintos, 'vendedor diferente', 'vendedores diferentes')}.",
        ]

        abaixo = (
            f"{self.abaixo} anúncio está abaixo do preço de referência."
            if self.abaixo == 1
            else f"{self.abaixo} anúncios estão abaixo do preço de referência."
        )
        estimadas = []
        if self.produtos_referencia_loja:
            estimadas.append(("o preço da loja oficial", self.produtos_referencia_loja))
        if self.produtos_referencia_mediana:
            estimadas.append(("a mediana dos vendedores autorizados", self.produtos_referencia_mediana))
        for como, n in estimadas:
            abaixo += (
                f" Em {_n(n, 'produto', 'produtos')} a planilha não trazia preço, e usamos como referência "
                f"estimada {como}."
            )
        if self.produtos_sem_referencia:
            abaixo += (
                f" Em {_n(self.produtos_sem_referencia, 'produto', 'produtos')} não havia preço de referência, "
                "e as regras de preço não foram avaliadas."
            )
        frases.append(abaixo)
        frases += [f"Atenção: {aviso}." for aviso in self.avisos_referencia_a_confirmar]

        if self.autorizados is None:
            frases.append(
                "A lista de vendedores autorizados não foi informada, então quem está fora dela não foi verificado."
            )
        else:
            frases.append(
                f"{_n(self.nao_autorizados, 'anúncio é', 'anúncios são')} de "
                f"{_n(self.vendedores_nao_autorizados, 'vendedor que não está', 'vendedores que não estão')} "
                "na sua lista de autorizados."
            )

        verificar = self.para_verificar
        if verificar:
            grupos = []
            sinais = sum(CAMINHO_SINAIS in caminhos_suspeita(a) for a in verificar)
            extremo = sum(CAMINHO_PRECO_EXTREMO in caminhos_suspeita(a) for a in verificar)
            termo = sum(a.tem(TERMO_SUSPEITO) for a in verificar)
            if sinais:
                grupos.append(f"preço muito abaixo da referência junto com outro sinal ({sinais})")
            if extremo:
                fator = percentual(self.config.regras.fator_preco_extremo)
                grupos.append(f"preço extremo, menos de {fator} da referência ({extremo})")
            if termo:
                exemplos = " e ".join(f"'{t}'" for t in self.config.regras.termos_suspeitos[:2])
                grupos.append(f"termos como {exemplos} no título ({termo})")
            lista = grupos[0] if len(grupos) == 1 else ", ".join(grupos[:-1]) + ", ou " + grupos[-1]
            frases.append(
                f"{_n(len(verificar), 'anúncio tem', 'anúncios têm')} sinais que merecem verificação: {lista}. "
                f"{'Ele está' if len(verificar) == 1 else 'Eles estão'} na aba 'Evidencias BPP'."
            )
        else:
            frases.append("Nenhum anúncio tem sinais que mereçam verificação.")

        if self.descartados:
            frases.append(
                f"{_n(self.descartados, 'anúncio encontrado não parecia', 'anúncios encontrados não pareciam')} "
                f"ser o produto e {'ficou' if self.descartados == 1 else 'ficaram'} de fora da contagem."
            )
        frases.append(descricao_cobertura(self.cobertura))
        frases.append("Estes são sinais para verificação, não acusações.")
        return frases


def resumir_produto(resultado: ResultadoColeta, avaliacao: Avaliacao) -> ResumoProduto:
    avaliados = avaliacao.avaliados
    relevantes = [a for a in avaliados if a.relevante]
    precos = [a.anuncio.preco for a in relevantes if a.anuncio.preco is not None]
    return ResumoProduto(
        produto=resultado.produto,
        listados=resultado.anuncios_listados,
        detalhados=len(avaliados),
        descartados=len(avaliados) - len(relevantes),
        relevantes=len(relevantes),
        vendedores_distintos=len({_chave_vendedor(a.anuncio.vendedor) for a in relevantes}),
        abaixo=sum(1 for a in relevantes if a.tem(ABAIXO_DA_REFERENCIA)),
        suspeitos=sum(1 for a in relevantes if a.tem(SUSPEITA_FALSIFICACAO)),
        nao_autorizados=sum(1 for a in relevantes if a.tem(NAO_AUTORIZADO)),
        menor_preco=min(precos) if precos else None,
        cobertura=resultado.cobertura,
        avisos=resultado.avisos + avaliacao.avisos,
        referencia=avaliacao.referencia,
        termo_suspeito=sum(1 for a in relevantes if a.tem(TERMO_SUSPEITO)),
    )


def montar_levantamento(
    resultados: list[tuple[ResultadoColeta, Avaliacao]],
    *,
    fonte: str,
    demo: bool,
    coletado_em: datetime,
    config: Config,
    autorizados: Autorizados | None,
) -> Levantamento:
    marca = resultados[0][0].produto.marca if resultados else ""
    return Levantamento(
        marca=marca,
        fonte=fonte,
        demo=demo,
        coletado_em=coletado_em,
        config=config,
        autorizados=autorizados,
        produtos=tuple(resumir_produto(r, a) for r, a in resultados),
        avaliados=tuple(a for _, av in resultados for a in av.avaliados),
    )


# --- aba Resumo ------------------------------------------------------------------------------

COLUNAS_RESUMO = (
    "SKU", "Produto", "EAN", "Preço de referência", "Fonte da referência", "Anúncios listados",
    "Anúncios detalhados", "Descartados", "Relevantes", "Vendedores distintos", "Menor preço",
    "Abaixo da referência", "Não autorizados", "Anúncios suspeitos, verificar",
    "Com termo suspeito no título", "Cobertura",
)


def linha_resumo(r: ResumoProduto, autorizados: Autorizados | None, config: Config) -> list[Any]:
    sem_referencia = r.referencia is None
    return [
        r.produto.sku,
        r.produto.nome_produto,
        r.produto.ean or "",
        r.referencia.valor if not sem_referencia else "sem referência",
        descrever_fonte_referencia(r.referencia),
        r.listados,
        r.detalhados,
        r.descartados,
        r.relevantes,
        r.vendedores_distintos,
        exibir(r.menor_preco),
        NAO_AVALIADO if sem_referencia else r.abaixo,
        NAO_AVALIADO if autorizados is None else r.nao_autorizados,
        NAO_AVALIADO if sem_referencia else r.suspeitos,
        NAO_AVALIADO if not config.regras.termos_suspeitos else r.termo_suspeito,
        rotulo(COBERTURAS, r.cobertura),
    ]


def linha_total(lev: Levantamento) -> list[Any]:
    return [
        "TOTAL", f"{len(lev.produtos)} produtos", "", "", "", lev.listados, lev.detalhados,
        lev.descartados, lev.relevantes, lev.vendedores_distintos, "", lev.abaixo,
        NAO_AVALIADO if lev.autorizados is None else lev.nao_autorizados, lev.suspeitos,
        NAO_AVALIADO if not lev.config.regras.termos_suspeitos else lev.termo_suspeito,
        rotulo(COBERTURAS, lev.cobertura),
    ]


# --- aba Anuncios ----------------------------------------------------------------------------

# As marcações vêm primeiro; a leitura (inclusive nos testes) é sempre pelo nome da coluna.
COLUNAS_ANUNCIOS = (
    "Anúncio suspeito, verificar", "Termo suspeito", "Não autorizado", "Abaixo da referência",
    "SKU", "Item", "Título", "Preço", "Preço de referência", "Fonte da referência", "Motivos",
    "Vendedor (nickname)", "Vendedor (id)", "Reputação", "MercadoLíder", "Vendas concluídas", "Vendidos",
    "Condição", "Relevante", "Vínculo", "Título contém a marca", "Motivo do descarte",
    "Regras não avaliadas", "Link", "Loja oficial", "Preço original", "Moeda", "Disponíveis", "GTIN",
    "Marca (atributo)", "Produto de catálogo", "Origem", "Status", "Coletado em (Brasília)",
)


def linha_anuncio(a: AnuncioAvaliado, referencia: Referencia | None) -> list[Any]:
    an = a.anuncio
    v = an.vendedor
    return [
        _situacao_regra(a, SUSPEITA_FALSIFICACAO),
        _situacao_regra(a, TERMO_SUSPEITO),
        _situacao_regra(a, NAO_AUTORIZADO),
        _situacao_regra(a, ABAIXO_DA_REFERENCIA),
        an.sku,
        an.item_id,
        exibir(an.titulo),
        exibir(an.preco),
        referencia.valor if referencia is not None else "sem referência",
        descrever_fonte_referencia(referencia),
        " | ".join(m.motivo for m in a.marcacoes),
        exibir(v.nickname),
        exibir(v.seller_id),
        exibir_nivel(v),
        exibir_power_seller(v),
        exibir(v.transacoes_concluidas),
        exibir(an.vendidos),
        exibir(None) if an.condicao is None else rotulo(CONDICOES, an.condicao),
        "sim" if a.relevante else "não",
        rotulo(VINCULOS, a.vinculo) if a.vinculo else "",
        _sim_nao(a.titulo_com_marca),
        a.motivo_descarte or "",
        ", ".join(rotulo(REGRAS, r) for r in a.regras_nao_avaliadas),
        exibir(an.permalink),
        an.loja_oficial_id if an.loja_oficial_id is not None else "",
        an.preco_original if an.preco_original is not None else "",
        exibir(an.moeda),
        exibir(an.disponiveis),
        exibir(an.gtin),
        exibir(an.marca_atributo),
        exibir(an.catalog_product_id),
        rotulo(ORIGENS, an.origem),
        exibir(None) if an.status is None else rotulo(STATUS, an.status),
        # Excel não guarda fuso: datetime "ingênuo" já convertido para Brasília.
        para_brasilia(an.coletado_em).replace(tzinfo=None),
    ]


# --- aba Vendedores --------------------------------------------------------------------------

COLUNAS_VENDEDORES = (
    "Posição", "Vendedor", "id", "Autorizado", "Reputação", "MercadoLíder", "Vendas concluídas",
    "Anúncios encontrados", "Anúncios suspeitos (verificar)", "Com termo suspeito no título",
    "Não autorizados", "Abaixo da referência", "Maior diferença abaixo da referência (%)", "SKUs", "IDs",
)


def linha_vendedor(posicao: int, v: LinhaVendedor) -> list[Any]:
    return [
        posicao,
        v.nome,
        exibir(v.vendedor.seller_id),
        NAO_AVALIADO if v.autorizado is None else ("sim" if v.autorizado else "não"),
        exibir_nivel(v.vendedor),
        exibir_power_seller(v.vendedor),
        exibir(v.vendedor.transacoes_concluidas),
        v.anuncios,
        v.suspeitos,
        v.termo,
        v.nao_autorizados,
        v.abaixo,
        v.maior_diferenca if v.maior_diferenca is not None else "",
        ", ".join(v.skus),
        ", ".join(v.item_ids),
    ]


def descricao_cobertura(cobertura: str) -> str:
    if cobertura == COBERTURA_COMPLETA:
        return (
            "Cobertura: anúncios do catálogo do Mercado Livre e da busca pública da API oficial, "
            "pesquisados por EAN ou termo de busca."
        )
    return (
        "Cobertura: somente anúncios vinculados ao catálogo do Mercado Livre (a busca pública da API "
        "não estava disponível). Anúncios fora do catálogo não entraram, então os números podem "
        "estar subestimados."
    )
