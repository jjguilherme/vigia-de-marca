import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from vigia.config import Config
from vigia.modelos import AnuncioAvaliado, Produto, Referencia
from vigia.relatorio.agregacao import Levantamento

VERSAO_SCHEMA = 2

# Schema atual (v2), um comando por item: roda dentro de uma transação explícita (executescript
# faria COMMIT antes). Nada aqui é montado a partir de dado externo.
_SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS produtos (
    marca            TEXT NOT NULL,
    sku              TEXT NOT NULL,
    ean              TEXT,
    nome_produto     TEXT NOT NULL,
    termo_busca      TEXT,
    preco_referencia TEXT,
    atualizado_em    TEXT NOT NULL,
    PRIMARY KEY (marca, sku)
)""",
    """
CREATE TABLE IF NOT EXISTS coletas (
    id              INTEGER PRIMARY KEY,
    iniciada_em     TEXT NOT NULL,
    finalizada_em   TEXT NOT NULL,
    marca           TEXT NOT NULL,
    fonte           TEXT NOT NULL,
    cobertura       TEXT NOT NULL,
    avisos_json     TEXT NOT NULL,
    parametros_json TEXT NOT NULL
)""",
    """
CREATE TABLE IF NOT EXISTS anuncios (
    coleta_id                      INTEGER NOT NULL REFERENCES coletas(id),
    item_id                        TEXT NOT NULL,
    sku                            TEXT NOT NULL,
    titulo                         TEXT,
    preco                          TEXT,
    preco_original                 TEXT,
    moeda                          TEXT,
    condicao                       TEXT,
    permalink                      TEXT,
    status                         TEXT,
    catalog_product_id             TEXT,
    gtin                           TEXT,
    marca_atributo                 TEXT,
    vendidos                       INTEGER,
    disponiveis                    INTEGER,
    origem                         TEXT NOT NULL,
    coletado_em                    TEXT NOT NULL,
    vendedor_id                    INTEGER,
    vendedor_nickname              TEXT,
    vendedor_nivel                 TEXT,
    vendedor_power_seller          TEXT,
    vendedor_transacoes_total      INTEGER,
    vendedor_transacoes_concluidas INTEGER,
    vendedor_avaliacoes_negativas  TEXT,
    vendedor_reputacao_coletada    INTEGER NOT NULL,
    relevante                      INTEGER NOT NULL,
    motivo_descarte                TEXT,
    marcacoes_json                 TEXT NOT NULL,
    regras_nao_avaliadas_json      TEXT NOT NULL,
    vinculo                        TEXT,
    loja_oficial_id                INTEGER,
    referencia                     TEXT,
    referencia_fonte               TEXT,
    PRIMARY KEY (coleta_id, item_id, sku)
)""",
)

# v1 → v2: colunas novas ficam NULL nas linhas antigas (dado que a v1 não coletava).
_MIGRACAO_V1_V2 = (
    "ALTER TABLE anuncios ADD COLUMN vinculo TEXT",
    "ALTER TABLE anuncios ADD COLUMN loja_oficial_id INTEGER",
    "ALTER TABLE anuncios ADD COLUMN referencia TEXT",
    "ALTER TABLE anuncios ADD COLUMN referencia_fonte TEXT",
)

_UPSERT_PRODUTO = """
INSERT INTO produtos (marca, sku, ean, nome_produto, termo_busca, preco_referencia, atualizado_em)
VALUES (?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (marca, sku) DO UPDATE SET
    ean = excluded.ean,
    nome_produto = excluded.nome_produto,
    termo_busca = excluded.termo_busca,
    preco_referencia = excluded.preco_referencia,
    atualizado_em = excluded.atualizado_em
"""

_INSERE_COLETA = """
INSERT INTO coletas (iniciada_em, finalizada_em, marca, fonte, cobertura, avisos_json, parametros_json)
VALUES (?, ?, ?, ?, ?, ?, ?)
"""

_INSERE_ANUNCIO = """
INSERT INTO anuncios (
    coleta_id, item_id, sku, titulo, preco, preco_original, moeda, condicao, permalink, status,
    catalog_product_id, gtin, marca_atributo, vendidos, disponiveis, origem, coletado_em,
    vendedor_id, vendedor_nickname, vendedor_nivel, vendedor_power_seller, vendedor_transacoes_total,
    vendedor_transacoes_concluidas, vendedor_avaliacoes_negativas, vendedor_reputacao_coletada,
    relevante, motivo_descarte, marcacoes_json, regras_nao_avaliadas_json,
    vinculo, loja_oficial_id, referencia, referencia_fonte
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


class ErroArmazenamento(Exception):
    pass


def _texto_decimal(valor: Decimal | None) -> str | None:
    return None if valor is None else str(valor)


def _iso_utc(momento: datetime) -> str:
    return momento.astimezone(timezone.utc).isoformat()


def _json(valor) -> str:
    return json.dumps(valor, ensure_ascii=False)


def parametros(config: Config) -> dict:
    r = config.regras
    return {
        "regras": {
            "tolerancia": str(r.tolerancia),
            "fator_suspeita": str(r.fator_suspeita),
            "niveis_baixos": list(r.niveis_baixos),
            "min_vendas": r.min_vendas,
            "termos_suspeitos": list(r.termos_suspeitos),
            "usar_referencia_estimada": r.usar_referencia_estimada,
            "min_amostra_mediana": r.min_amostra_mediana,
            "fator_preco_extremo": str(r.fator_preco_extremo),
        },
        "relevancia": {
            "min_fracao_termos": str(config.relevancia.min_fracao_termos),
            "stopwords": list(config.relevancia.stopwords),
        },
    }


def abrir_banco(caminho: Path) -> sqlite3.Connection:
    """Abre (criando se preciso) o banco e garante o schema. Recusa versões futuras do schema."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(caminho)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        versao = conn.execute("PRAGMA user_version").fetchone()[0]
        if versao > VERSAO_SCHEMA:
            raise ErroArmazenamento(
                f"{caminho}: banco na versão {versao} do schema, mas esta versão do Vigia só "
                f"suporta até a {VERSAO_SCHEMA}. Atualize o Vigia ou use outro arquivo de banco."
            )
        if versao == 0:
            _em_transacao(conn, _SCHEMA)
        elif versao == 1:
            _em_transacao(conn, _MIGRACAO_V1_V2)
    except BaseException:
        conn.close()
        raise
    return conn


def _em_transacao(conn: sqlite3.Connection, comandos: tuple[str, ...]) -> None:
    """Aplica os comandos e grava a versão atual de uma vez: ou tudo, ou nada (DDL é transacional no SQLite)."""
    conn.execute("BEGIN")
    try:
        for comando in comandos:
            conn.execute(comando)
        # PRAGMA não aceita parâmetro; VERSAO_SCHEMA é constante do código.
        conn.execute(f"PRAGMA user_version = {int(VERSAO_SCHEMA)}")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def _marcacoes(a: AnuncioAvaliado) -> list[dict]:
    marcacoes = []
    for m in a.marcacoes:
        item = {"regra": m.regra, "motivo": m.motivo}
        if m.caminhos:
            item["caminhos"] = list(m.caminhos)
        marcacoes.append(item)
    return marcacoes


def _linha_produto(p: Produto, agora: str) -> tuple:
    return (p.marca, p.sku, p.ean, p.nome_produto, p.termo_busca, _texto_decimal(p.preco_referencia), agora)


def _linha_anuncio(coleta_id: int, a: AnuncioAvaliado, referencia: Referencia | None) -> tuple:
    an = a.anuncio
    v = an.vendedor
    return (
        coleta_id, an.item_id, an.sku, an.titulo, _texto_decimal(an.preco), _texto_decimal(an.preco_original),
        an.moeda, an.condicao, an.permalink, an.status, an.catalog_product_id, an.gtin, an.marca_atributo,
        an.vendidos, an.disponiveis, an.origem, _iso_utc(an.coletado_em),
        v.seller_id, v.nickname, v.nivel, v.power_seller, v.transacoes_total, v.transacoes_concluidas,
        _texto_decimal(v.avaliacoes_negativas), int(v.reputacao_coletada),
        int(a.relevante), a.motivo_descarte,
        _json(_marcacoes(a)),
        _json(list(a.regras_nao_avaliadas)),
        a.vinculo, an.loja_oficial_id,
        _texto_decimal(referencia.valor) if referencia is not None else None,
        referencia.fonte if referencia is not None else None,
    )


def gravar_levantamento(conn: sqlite3.Connection, lev: Levantamento, finalizada_em: datetime) -> int:
    """Grava produtos (upsert), a coleta e seus anúncios numa única transação. Devolve o id da coleta."""
    agora = _iso_utc(finalizada_em)
    with conn:
        conn.executemany(_UPSERT_PRODUTO, [_linha_produto(r.produto, agora) for r in lev.produtos])
        cur = conn.execute(
            _INSERE_COLETA,
            (
                _iso_utc(lev.coletado_em), agora, lev.marca, lev.fonte, lev.cobertura,
                _json(lev.avisos), _json(parametros(lev.config)),
            ),
        )
        coleta_id = cur.lastrowid
        conn.executemany(_INSERE_ANUNCIO, [_linha_anuncio(coleta_id, a, lev.referencia_do_sku(a.anuncio.sku)) for a in lev.avaliados])
    return coleta_id


def salvar_coleta(caminho: Path, lev: Levantamento, finalizada_em: datetime) -> int:
    with closing(abrir_banco(caminho)) as conn:
        return gravar_levantamento(conn, lev, finalizada_em)
