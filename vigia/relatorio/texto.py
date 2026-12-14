from pathlib import Path

from vigia.regras import SUSPEITA_FALSIFICACAO, brl
from vigia.relatorio.agregacao import (
    AVISO_DEMO,
    Levantamento,
    descricao_cobertura,
    exibir,
    exibir_nivel,
)


def _n(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


def _origem_das_referencias(lev: Levantamento) -> str:
    """"(1 produto com referência estimada pelo preço da loja oficial)" etc.; vazio se todas vêm do CSV."""
    partes = []
    if lev.produtos_referencia_loja:
        partes.append(
            _n(lev.produtos_referencia_loja, "produto com referência estimada", "produtos com referência estimada")
            + " pelo preço da loja oficial"
        )
    if lev.produtos_referencia_mediana:
        partes.append(
            _n(lev.produtos_referencia_mediana, "produto com referência estimada",
               "produtos com referência estimada")
            + " pela mediana dos vendedores autorizados"
        )
    if lev.produtos_sem_referencia:
        partes.append(
            _n(lev.produtos_sem_referencia, "produto sem referência não avaliado",
               "produtos sem referência não avaliados")
        )
    return f" ({'; '.join(partes)})" if partes else ""


def gerar_texto(lev: Levantamento) -> str:
    linhas: list[str] = []
    if lev.demo:
        linhas += [AVISO_DEMO, ""]
    momento = lev.coletado_em_brasilia
    linhas.append(f"Levantamento Mercado Livre: {lev.marca} ({momento:%d/%m/%Y %H:%M}, horário de Brasília)")
    linhas.append("")
    linhas.append(
        f"Analisei {_n(len(lev.produtos), 'produto', 'produtos')} da marca {lev.marca} no Mercado Livre e encontrei:"
    )
    linhas.append(
        f"- {_n(lev.relevantes, 'anúncio', 'anúncios')} de "
        f"{_n(lev.vendedores_distintos, 'vendedor distinto', 'vendedores distintos')};"
    )
    linhas.append(
        f"- {_n(lev.abaixo, 'anúncio abaixo', 'anúncios abaixo')} do preço de referência"
        f"{_origem_das_referencias(lev)};"
    )
    if lev.autorizados is None:
        linhas.append("- vendedores autorizados: não avaliado (lista não fornecida);")
    else:
        linhas.append(
            f"- {_n(lev.nao_autorizados, 'anúncio', 'anúncios')} de "
            f"{_n(lev.vendedores_nao_autorizados, 'vendedor fora', 'vendedores fora')} da lista de autorizados;"
        )
    if lev.config.regras.termos_suspeitos:
        linhas.append(f"- {_n(lev.termo_suspeito, 'anúncio', 'anúncios')} com termo suspeito no título;")
    else:
        linhas.append("- termos suspeitos no título: não avaliado (lista de termos vazia);")
    linhas.append(
        f"- {_n(lev.suspeitos, 'anúncio suspeito, verificar', 'anúncios suspeitos, verificar')}."
    )
    for aviso in lev.avisos_referencia_a_confirmar:
        linhas.append(f"Atenção: {aviso}.")

    suspeitos = [a for a in lev.avaliados if a.relevante and a.tem(SUSPEITA_FALSIFICACAO)]
    if suspeitos:
        linhas += ["", "Anúncios suspeitos, verificar (sinais, não acusação):"]
        for a in suspeitos:
            an = a.anuncio
            preco = brl(an.preco) if an.preco is not None else exibir(None)
            linhas.append(
                f"- {an.sku} | {an.item_id} | {preco} | vendedor {exibir(an.vendedor.nickname)}"
                f" (reputação: {exibir_nivel(an.vendedor)}) | {exibir(an.permalink)}"
            )
    if lev.para_verificar:
        n = len(lev.para_verificar)
        quem = "O anúncio com sinais para verificação está" if n == 1 else (
            f"Os {n} anúncios com sinais para verificação estão"
        )
        linhas += [
            "",
            f"{quem} na aba 'Evidencias BPP' da planilha, como material de apoio para o titular da marca revisar e, se "
            "concordar, denunciar manualmente no Brand Protection Program. O Vigia de Marca não envia nada "
            "ao Mercado Livre.",
        ]

    linhas += ["", descricao_cobertura(lev.cobertura)]
    observacoes = []
    if lev.descartados:
        observacoes.append(
            f"{_n(lev.descartados, 'anúncio descartado', 'anúncios descartados')} por não corresponder ao produto"
        )
    if lev.nao_detalhados:
        observacoes.append(
            _n(lev.nao_detalhados, "anúncio não pôde ser detalhado", "anúncios não puderam ser detalhados")
        )
    if observacoes:
        linhas.append("Também: " + "; ".join(observacoes) + ".")
    linhas.append(
        "Os números apontam sinais para verificação, não acusações. "
        "Dados que a API não forneceu aparecem como 'não coletado'."
    )
    return "\n".join(linhas) + "\n"


def gravar_texto(lev: Levantamento, destino: Path) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(gerar_texto(lev), encoding="utf-8")
    return destino
