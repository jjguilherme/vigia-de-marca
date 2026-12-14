import csv
import io
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from vigia.modelos import Autorizados, Produto


class ErroEntrada(Exception):
    pass


COLUNAS_PRODUTOS = ("marca", "sku", "ean", "nome_produto", "termo_busca", "preco_referencia")
_EAN = re.compile(r"^\d{8,14}$")
_NOTACAO_CIENTIFICA = re.compile(r"^\d+([.,]\d+)?[eE][+-]?\d+$")


def _ler_linhas(caminho: Path) -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    """Devolve (cabeçalho, [(número da linha no arquivo, linha)]). Aceita `,` ou `;` e BOM."""
    try:
        texto = Path(caminho).read_text(encoding="utf-8-sig")
    except FileNotFoundError as e:
        raise ErroEntrada(f"{caminho}: arquivo não encontrado") from e
    except UnicodeDecodeError as e:
        raise ErroEntrada(f"{caminho}: o arquivo precisa estar em UTF-8 (salve como 'CSV UTF-8')") from e

    primeira = texto.splitlines()[0] if texto.strip() else ""
    if not primeira:
        raise ErroEntrada(f"{caminho}: arquivo vazio")
    delimitador = ";" if primeira.count(";") > primeira.count(",") else ","

    leitor = csv.DictReader(io.StringIO(texto, newline=""), delimiter=delimitador)
    cabecalho = [(c or "").strip().lower() for c in (leitor.fieldnames or [])]
    leitor.fieldnames = cabecalho
    linhas = []
    for linha in leitor:
        numero = leitor.line_num
        valores = {k: (v or "").strip() for k, v in linha.items() if k is not None}
        if any(valores.values()):
            linhas.append((numero, valores))
    return cabecalho, linhas


def _preco(valor: str, caminho: Path, numero: int) -> Decimal | None:
    if not valor:
        return None
    s = valor.replace("R$", "").replace(" ", "")
    if "," in s:
        if "." in s and s.rindex(".") > s.rindex(","):
            raise ErroEntrada(
                f"{caminho}, linha {numero}: preco_referencia {valor!r} ambíguo; "
                "use o formato brasileiro, ex.: 1.234,56"
            )
        s = s.replace(".", "").replace(",", ".")
    try:
        preco = Decimal(s)
    except InvalidOperation:
        raise ErroEntrada(f"{caminho}, linha {numero}: preco_referencia inválido {valor!r}") from None
    if not preco.is_finite() or preco <= 0:
        raise ErroEntrada(f"{caminho}, linha {numero}: preco_referencia deve ser positivo ({valor!r})")
    return preco


def _ean(valor: str, caminho: Path, numero: int) -> str | None:
    if not valor:
        return None
    if _NOTACAO_CIENTIFICA.match(valor):
        raise ErroEntrada(
            f"{caminho}, linha {numero}: EAN em notação científica ({valor!r}). "
            "Formate a coluna ean como Texto no Excel e digite o código completo."
        )
    if not _EAN.match(valor):
        raise ErroEntrada(f"{caminho}, linha {numero}: EAN inválido {valor!r} (esperado 8 a 14 dígitos)")
    return valor


def ler_produtos(caminho: Path) -> list[Produto]:
    cabecalho, linhas = _ler_linhas(caminho)
    faltando = [c for c in COLUNAS_PRODUTOS if c not in cabecalho]
    if faltando:
        raise ErroEntrada(f"{caminho}: colunas ausentes: {', '.join(faltando)}")

    produtos: list[Produto] = []
    skus: dict[str, int] = {}
    for numero, linha in linhas:
        sku = linha["sku"]
        if not sku:
            raise ErroEntrada(f"{caminho}, linha {numero}: sku é obrigatório")
        if sku in skus:
            raise ErroEntrada(f"{caminho}, linha {numero}: sku {sku!r} repetido (já na linha {skus[sku]})")
        skus[sku] = numero
        if not linha["marca"]:
            raise ErroEntrada(f"{caminho}, linha {numero}: marca é obrigatória")
        if not linha["nome_produto"]:
            raise ErroEntrada(f"{caminho}, linha {numero}: nome_produto é obrigatório")
        ean = _ean(linha["ean"], caminho, numero)
        termo = linha["termo_busca"] or None
        if ean is None and termo is None:
            raise ErroEntrada(f"{caminho}, linha {numero}: informe ean ou termo_busca")
        produtos.append(
            Produto(
                marca=linha["marca"],
                sku=sku,
                ean=ean,
                nome_produto=linha["nome_produto"],
                termo_busca=termo,
                preco_referencia=_preco(linha["preco_referencia"], caminho, numero),
            )
        )

    if not produtos:
        raise ErroEntrada(f"{caminho}: nenhum produto encontrado")
    marcas = {p.marca.casefold() for p in produtos}
    if len(marcas) > 1:
        raise ErroEntrada(f"{caminho}: o CSV deve ter uma única marca (encontradas: {len(marcas)})")
    return produtos


def ler_autorizados(caminho: Path) -> Autorizados:
    cabecalho, linhas = _ler_linhas(caminho)
    if "seller_id" not in cabecalho and "nickname" not in cabecalho:
        raise ErroEntrada(f"{caminho}: é preciso a coluna seller_id ou nickname")
    ids: set[str] = set()
    nicknames: set[str] = set()
    for numero, linha in linhas:
        seller_id = linha.get("seller_id", "")
        nickname = linha.get("nickname", "")
        if seller_id:
            if not seller_id.isdigit():
                raise ErroEntrada(f"{caminho}, linha {numero}: seller_id inválido {seller_id!r}")
            ids.add(seller_id)
        if nickname:
            nicknames.add(nickname.casefold())
    return Autorizados(seller_ids=frozenset(ids), nicknames=frozenset(nicknames))
