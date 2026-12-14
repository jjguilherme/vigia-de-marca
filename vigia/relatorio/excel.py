from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet

from vigia.regras import NAO_AUTORIZADO, SUSPEITA_FALSIFICACAO, brl, percentual
from vigia.relatorio.agregacao import (
    AVISO_DEMO,
    COLUNAS_ANUNCIOS,
    COLUNAS_RESUMO,
    COLUNAS_VENDEDORES,
    Levantamento,
    descrever_fonte_referencia,
    descricao_cobertura,
    diferenca_abaixo,
    exibir,
    linha_anuncio,
    linha_resumo,
    linha_total,
    linha_vendedor,
    nome_vendedor,
    sinais_observados,
)
from vigia.rotulos import NIVEIS, VINCULOS, para_brasilia

_INICIO_FORMULA = ("=", "+", "-", "@", "\t", "\r")
FORMATO_PRECO = "#,##0.00"
FORMATO_PERCENTUAL = "0.0%"
FORMATO_DATA = "dd/mm/yyyy hh:mm:ss"
_NEGRITO = Font(bold=True)
_CABECALHO = PatternFill("solid", fgColor="DDEBF7")
_DESTAQUE_DEMO = Font(bold=True, color="C00000", size=14)
_TITULO = Font(bold=True, size=12)
_QUEBRA = Alignment(wrap_text=True, vertical="top")

ABAS = ("Resumo", "Anuncios", "Vendedores", "Evidencias BPP", "Sobre a coleta")

CABECALHO_BPP = (
    "Material de apoio para o Brand Protection Program (BPP) do Mercado Livre.",
    "Esta aba NÃO é uma denúncia e o Vigia de Marca não envia nada ao Mercado Livre. Cabe ao titular da "
    "marca, ou a um representante autorizado, verificar cada anúncio e, se concordar, preencher e enviar "
    "a denúncia manualmente pelo programa.",
    "Os sinais foram observados automaticamente e podem ter explicação legítima.",
    "Colunas provisórias: confirme os campos exigidos no formulário oficial do BPP antes de enviar.",
)
AVISO_BPP_DEMO = "Não envie estes anúncios ao Mercado Livre: são dados fictícios de demonstração."

COLUNAS_BPP = (
    "Nº", "ID do anúncio", "Link", "Título", "Vendedor (nickname e id)", "Produto (SKU – nome)", "EAN",
    "Preço anunciado", "Preço de referência e fonte", "Diferença (%)", "Sinais observados",
    "Vendedor autorizado?", "Coletado em (Brasília)", "Categoria possível (o titular decide)",
    # Em branco, para o titular:
    "Tipo de infração escolhido", "Justificativa", "Verificado pelo titular", "Data do envio", "Nº do protocolo",
)
COLUNAS_DO_TITULAR = COLUNAS_BPP[-5:]
TIPOS_DE_INFRACAO = ("Falsificação", "Uso indevido de marca", "Direito autoral", "Outro", "Não denunciar")


def celula_segura(valor: Any) -> Any:
    """Títulos e nicknames vêm de terceiros: texto que o Excel leria como fórmula ganha um `'`."""
    if not isinstance(valor, str):
        return valor
    # Limpa antes do teste de prefixo: senão "\x0b=..." escaparia da proteção contra fórmula.
    valor = ILLEGAL_CHARACTERS_RE.sub("", valor)
    if valor.startswith(_INICIO_FORMULA):
        return "'" + valor
    return valor


def _escrever(ws: Worksheet, linha: int, valores: list[Any], percentuais: frozenset[int] = frozenset()) -> None:
    """Toda escrita passa por aqui (celula_segura). Formato por tipo; `percentuais` = colunas (1-based) em %."""
    for coluna, valor in enumerate(valores, start=1):
        celula = ws.cell(row=linha, column=coluna, value=celula_segura(valor))
        if coluna in percentuais and isinstance(valor, Decimal):
            celula.number_format = FORMATO_PERCENTUAL
        elif isinstance(valor, Decimal):
            celula.number_format = FORMATO_PRECO
        elif isinstance(valor, datetime):
            celula.number_format = FORMATO_DATA


def _texto(ws: Worksheet, linha: int, texto: str, fonte: Font | None = None, coluna: int = 1) -> None:
    celula = ws.cell(row=linha, column=coluna, value=celula_segura(texto))
    if fonte is not None:
        celula.font = fonte


def _cabecalho(ws: Worksheet, linha: int, colunas: tuple[str, ...]) -> None:
    _escrever(ws, linha, list(colunas))
    for coluna in range(1, len(colunas) + 1):
        celula = ws.cell(row=linha, column=coluna)
        celula.font = _NEGRITO
        celula.fill = _CABECALHO
        celula.alignment = _QUEBRA


def _larguras(ws: Worksheet, minimo: int = 8, maximo: int = 60, desde: int = 1) -> None:
    larguras: dict[int, int] = {}
    for linha in ws.iter_rows(min_row=desde):
        for celula in linha:
            if celula.value is not None:
                tamanho = 19 if isinstance(celula.value, datetime) else len(str(celula.value))
                larguras[celula.column] = max(larguras.get(celula.column, 0), tamanho)
    for coluna, largura in larguras.items():
        ws.column_dimensions[get_column_letter(coluna)].width = max(minimo, min(maximo, largura + 2))


def _faixa_demo(ws: Worksheet, lev: Levantamento) -> int:
    """Escreve o aviso de demo na linha 1, se for o caso. Devolve a próxima linha livre."""
    if not lev.demo:
        return 1
    ws.cell(row=1, column=1, value=AVISO_DEMO).font = _DESTAQUE_DEMO
    return 3


def _indice(colunas: tuple[str, ...], *nomes: str) -> frozenset[int]:
    return frozenset(colunas.index(n) + 1 for n in nomes)


# --- abas ------------------------------------------------------------------------------------


def _aba_resumo(ws: Worksheet, lev: Levantamento) -> None:
    ws.title = "Resumo"
    linha = _faixa_demo(ws, lev)
    _texto(ws, linha, "Em resumo", _TITULO)
    for frase in lev.frases_resumo():
        linha += 1
        _texto(ws, linha, frase)
    linha += 2
    _texto(ws, linha, f"Marca: {lev.marca}", _NEGRITO)
    linha += 2
    inicio_tabela = linha
    _cabecalho(ws, linha, COLUNAS_RESUMO)
    ws.freeze_panes = ws.cell(row=linha + 1, column=1)
    for resumo in lev.produtos:
        linha += 1
        _escrever(ws, linha, linha_resumo(resumo, lev.autorizados, lev.config))
    linha += 1
    _escrever(ws, linha, linha_total(lev))
    for coluna in range(1, len(COLUNAS_RESUMO) + 1):
        ws.cell(row=linha, column=coluna).font = _NEGRITO
    # As frases ocupam a coluna A sem quebrar: a largura vem só da tabela.
    _larguras(ws, maximo=45, desde=inicio_tabela)


def _aba_anuncios(ws: Worksheet, lev: Levantamento) -> None:
    linha = _faixa_demo(ws, lev)
    _cabecalho(ws, linha, COLUNAS_ANUNCIOS)
    inicio = linha
    # Marcações, SKU, Item e Título ficam visíveis ao rolar para a direita.
    ws.freeze_panes = ws.cell(row=linha + 1, column=COLUNAS_ANUNCIOS.index("Título") + 2)
    for avaliado in lev.avaliados:
        linha += 1
        _escrever(ws, linha, linha_anuncio(avaliado, lev.referencia_do_sku(avaliado.anuncio.sku)))
    ws.auto_filter.ref = f"A{inicio}:{get_column_letter(len(COLUNAS_ANUNCIOS))}{linha}"
    _larguras(ws)


def _aba_vendedores(ws: Worksheet, lev: Levantamento) -> None:
    linha = _faixa_demo(ws, lev)
    _texto(ws, linha, "Vendedores com anúncios encontrados, ordenados pelas marcações (sem pesos): "
                      "suspeitos, termo suspeito, não autorizados, abaixo da referência e nome.")
    linha += 2
    _cabecalho(ws, linha, COLUNAS_VENDEDORES)
    inicio = linha
    ws.freeze_panes = ws.cell(row=linha + 1, column=3)
    percentuais = _indice(COLUNAS_VENDEDORES, "Maior diferença abaixo da referência (%)")
    for posicao, vendedor in enumerate(lev.ranking_vendedores(), start=1):
        linha += 1
        _escrever(ws, linha, linha_vendedor(posicao, vendedor), percentuais)
    ws.auto_filter.ref = f"A{inicio}:{get_column_letter(len(COLUNAS_VENDEDORES))}{linha}"
    _larguras(ws, desde=inicio)


def _categoria_possivel(avaliado) -> str:
    if avaliado.tem(SUSPEITA_FALSIFICACAO):
        return "Falsificação (a verificar)"
    return "Uso indevido de marca (a verificar)"


def _aba_bpp(ws: Worksheet, lev: Levantamento) -> None:
    linha = _faixa_demo(ws, lev)
    linhas_fixas = list(CABECALHO_BPP) + ([AVISO_BPP_DEMO] if lev.demo else [])
    for i, texto in enumerate(linhas_fixas):
        _texto(ws, linha, texto, _TITULO if i == 0 else _NEGRITO)
        linha += 1
    linha += 1
    _cabecalho(ws, linha, COLUNAS_BPP)
    inicio = linha
    ws.freeze_panes = ws.cell(row=linha + 1, column=3)
    percentuais = _indice(COLUNAS_BPP, "Diferença (%)")
    for n, avaliado in enumerate(lev.para_verificar, start=1):
        linha += 1
        an = avaliado.anuncio
        resumo = lev.resumo_do_sku(an.sku)
        produto, referencia = resumo.produto, resumo.referencia
        diferenca = diferenca_abaixo(avaliado, referencia)
        autorizado = "não avaliado" if NAO_AUTORIZADO in avaliado.regras_nao_avaliadas else (
            "não" if avaliado.tem(NAO_AUTORIZADO) else "sim"
        )
        valores = [
            n,
            an.item_id,
            exibir(an.permalink),  # texto puro, nunca HYPERLINK
            exibir(an.titulo),
            f"{nome_vendedor(an.vendedor)} (id {exibir(an.vendedor.seller_id)})",
            f"{produto.sku} – {produto.nome_produto}",
            produto.ean or "",
            exibir(an.preco),
            "sem referência" if referencia is None
            else f"{brl(referencia.valor)} – {descrever_fonte_referencia(referencia)}",
            diferenca if diferenca is not None else "",
            sinais_observados(avaliado, produto, referencia, lev.config),
            autorizado,
            para_brasilia(an.coletado_em).replace(tzinfo=None),
            _categoria_possivel(avaliado),
            "", "", "", "", "",
        ]
        _escrever(ws, linha, valores, percentuais)
    fim = max(linha, inicio + 1)
    # Lista estática (sem fórmula nem referência externa) para o titular escolher o tipo.
    validacao = DataValidation(
        type="list", formula1='"' + ",".join(TIPOS_DE_INFRACAO) + '"', allow_blank=True,
        promptTitle="Tipo de infração", prompt="Escolha só depois de verificar o anúncio.",
    )
    coluna_tipo = get_column_letter(COLUNAS_BPP.index("Tipo de infração escolhido") + 1)
    ws.add_data_validation(validacao)
    validacao.add(f"{coluna_tipo}{inicio + 1}:{coluna_tipo}{fim}")
    if linha > inicio:
        ws.auto_filter.ref = f"A{inicio}:{get_column_letter(len(COLUNAS_BPP))}{linha}"
    _larguras(ws, desde=inicio)


def _aba_sobre(ws: Worksheet, lev: Levantamento) -> None:
    linha = _faixa_demo(ws, lev)
    regras = lev.config.regras
    if lev.autorizados is None:
        lista = "não fornecida (regra de vendedor não autorizado não avaliada)"
    else:
        lista = (
            f"{len(lev.autorizados.seller_ids)} seller_id(s) e "
            f"{len(lev.autorizados.nicknames)} nickname(s)"
        )
    fonte = (
        "demo: respostas fictícias salvas em arquivo (sem acesso à API)"
        if lev.fonte == "demo"
        else "API oficial do Mercado Livre"
    )
    termos = ", ".join(f'"{t}"' for t in regras.termos_suspeitos) or "nenhum (regra não avaliada)"
    legenda_reputacao = "; ".join(NIVEIS[c] for c in NIVEIS if c is not None) + f"; {NIVEIS[None]}"
    pares = [
        ("Marca", lev.marca),
        ("Fonte", fonte),
        ("Data da coleta (Brasília)", lev.coletado_em_brasilia.strftime("%d/%m/%Y %H:%M:%S")),
        ("Cobertura", descricao_cobertura(lev.cobertura)),
        ("Produtos", len(lev.produtos)),
        ("Anúncios listados", lev.listados),
        ("Anúncios detalhados", lev.detalhados),
        ("Descartados por relevância", lev.descartados),
        ("Lista de autorizados", lista),
        ("Tolerância (abaixo da referência)", percentual(regras.tolerancia)),
        ("Fator de suspeita", f"{percentual(regras.fator_suspeita)} da referência, com ao menos um sinal extra"),
        ("Preço extremo", f"menos de {percentual(regras.fator_preco_extremo)} da referência, mesmo sem sinal extra"),
        ("Níveis de reputação baixos", ", ".join(regras.niveis_baixos)),
        ("Mínimo de vendas", regras.min_vendas),
        ("Lista de termos suspeitos", termos),
        ("Referência estimada", "ligada" if regras.usar_referencia_estimada else "desligada"),
        ("Fração mínima de termos no título", percentual(lev.config.relevancia.min_fracao_termos)),
        (
            "Vínculo com o produto",
            f"Um anúncio conta como do produto por um destes motivos, nesta ordem: "
            f"'{VINCULOS['catalogo_confirmado']}' (catálogo achado pelo EAN, ou pelo termo com a mesma marca e "
            f"o nome do produto); '{VINCULOS['gtin']}' (o GTIN do anúncio é o EAN deste SKU); "
            f"'{VINCULOS['titulo']}' (o título tem a marca e a maior parte dos termos do produto). Um anúncio "
            "vinculado pelo catálogo ou pelo GTIN cujo título não traz a marca recebe isso como sinal extra.",
        ),
        (
            "Como os termos são procurados",
            "Palavras ou expressões inteiras no título, sem acento nem maiúsculas ('similaridade' não conta "
            "como 'similar'). Um termo que faz parte do nome do produto é ignorado. O termo é um sinal, não "
            "uma acusação: 'não é réplica' também é marcado.",
        ),
        (
            "Referência estimada",
            "Quando a planilha da marca não traz preço, a referência é o menor preço dos anúncios novos da loja "
            "oficial da marca (confirmada pela própria API, nunca pelo nome do vendedor) ou, sem ela, a mediana "
            f"dos anúncios novos de vendedores autorizados (mínimo de {regras.min_amostra_mediana}). A coluna "
            "'Fonte da referência' diz qual foi usada. '– confirmar' indica uma loja oficial fora da sua lista "
            "de autorizados.",
        ),
        (
            "Arredondamento",
            "Valores com 2 casas. O limite mostrado nos motivos é arredondado para cima no centavo: um preço "
            "igual ao limite mostrado não é marcado (37,91 com limite 37,91), um centavo abaixo é.",
        ),
        ("Fuso horário", "Datas e horas no horário de Brasília (UTC−3). O banco de dados guarda em UTC."),
        ("Reputação (do melhor para o pior)", legenda_reputacao),
        (
            "Importante",
            "As marcações são sinais para verificação, não acusações. "
            "'Anúncio suspeito, verificar' significa preço muito abaixo da referência somado a outro sinal "
            "(reputação baixa ou ausente, poucas vendas, condição diferente de novo, título sem a marca, termo "
            "suspeito), ou preço extremo. Dado que a API não forneceu aparece como 'não coletado' e nunca conta "
            "como sinal.",
        ),
    ]
    for chave, valor in pares:
        _escrever(ws, linha, [chave, valor])
        ws.cell(row=linha, column=1).font = _NEGRITO
        linha += 1
    linha += 1
    _texto(ws, linha, "Avisos da coleta", _NEGRITO)
    for aviso in lev.avisos or ["nenhum"]:
        linha += 1
        _escrever(ws, linha, ["", aviso])
    ws.column_dimensions["A"].width = 36
    ws.column_dimensions["B"].width = 110
    for row in ws.iter_rows(min_col=2, max_col=2):
        for celula in row:
            celula.alignment = _QUEBRA


def gerar_excel(lev: Levantamento, destino: Path) -> Path:
    wb = Workbook()
    _aba_resumo(wb.active, lev)
    _aba_anuncios(wb.create_sheet("Anuncios"), lev)
    _aba_vendedores(wb.create_sheet("Vendedores"), lev)
    _aba_bpp(wb.create_sheet("Evidencias BPP"), lev)
    _aba_sobre(wb.create_sheet("Sobre a coleta"), lev)
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb.save(destino)
    return destino
