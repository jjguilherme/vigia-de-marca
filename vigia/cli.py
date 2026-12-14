import argparse
import os
import sys
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

from vigia.armazenamento import ErroArmazenamento, salvar_coleta
from vigia.coleta.fonte import ErroAutenticacao, FixtureAusente, FonteAnuncios, RotaDesconhecida
from vigia.coleta.fonte_fixtures import DIR_FIXTURES_DEMO, FonteFixtures
from vigia.config import Config, ErroConfig, carregar_config
from vigia.credenciais import carregar_credenciais
from vigia.entrada import ErroEntrada, ler_autorizados, ler_produtos
from vigia.modelos import Autorizados, Produto
from vigia.regras import avaliar_coleta
from vigia.rotulos import para_brasilia
from vigia.relatorio.agregacao import Levantamento, montar_levantamento
from vigia.relatorio.excel import gerar_excel
from vigia.relatorio.texto import gerar_texto, gravar_texto
from vigia.textos import slug

DIR_DEMO = DIR_FIXTURES_DEMO.parent
PRODUTOS_DEMO = DIR_DEMO / "produtos_serra_clara.csv"
AUTORIZADOS_DEMO = DIR_DEMO / "autorizados_serra_clara.csv"
BANCO_DEMO = "vigia_demo.db"

SAIDA_OK = 0
SAIDA_CSV_INVALIDO = 1
SAIDA_CONFIG = 2
SAIDA_AUTENTICACAO = 3

CONFIG_PADRAO = Path("vigia.toml")
ENV_PADRAO = Path(".env")

MSG_SEM_CREDENCIAIS = (
    "Credenciais do Mercado Livre ausentes no .env "
    "(ML_CLIENT_ID/ML_CLIENT_SECRET/ML_REFRESH_TOKEN ou ML_ACCESS_TOKEN). "
    "Para testar sem token: python -m vigia demo"
)
MSG_API_NAO_IMPLEMENTADA = "Fonte API ainda não implementada (passos 13–14 do PLANO.md)"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m vigia",
        description="Vigia de Marca: levantamento de anúncios de uma marca no Mercado Livre.",
    )
    sub = p.add_subparsers(dest="comando", required=True, metavar="{demo,levantar}")

    demo = sub.add_parser("demo", help="roda o levantamento com dados fictícios (sem token, sem rede)")
    demo.add_argument("--saida", type=Path, default=Path("relatorios"), help="pasta dos relatórios")

    lev = sub.add_parser("levantar", help="levantamento de uma marca a partir do CSV de produtos")
    lev.add_argument("--produtos", type=Path, required=True, help="CSV de produtos da marca")
    lev.add_argument("--autorizados", type=Path, help="CSV de vendedores autorizados (opcional)")
    lev.add_argument("--saida", type=Path, required=True, help="pasta dos relatórios")
    lev.add_argument(
        "--fonte",
        choices=("auto", "demo", "api"),
        default="auto",
        help="auto (padrão): api se houver credenciais no .env, senão demo se houver --fixtures",
    )
    lev.add_argument("--fixtures", type=Path, help="pasta de fixtures (fonte demo)")
    lev.add_argument("--config", type=Path, help="arquivo de limiares (padrão: vigia.toml, se existir)")
    lev.add_argument("--banco", type=Path, help="banco SQLite (padrão: [armazenamento].banco do config)")
    return p


def executar_levantamento(
    produtos: list[Produto],
    autorizados: Autorizados | None,
    fonte: FonteAnuncios,
    config: Config,
    *,
    demo: bool,
) -> Levantamento:
    coletado_em = datetime.now(timezone.utc)
    resultados = []
    for produto in produtos:
        resultado = fonte.coletar(produto)
        resultados.append((resultado, avaliar_coleta(resultado, autorizados, config)))
    return montar_levantamento(
        resultados,
        fonte=fonte.nome,
        demo=demo,
        coletado_em=coletado_em,
        config=config,
        autorizados=autorizados,
    )


def gravar_relatorios(lev: Levantamento, saida: Path) -> tuple[Path, Path]:
    prefixo = "vigia_demo" if lev.demo else "vigia"
    base = f"{prefixo}_{slug(lev.marca) or 'marca'}_{para_brasilia(lev.coletado_em).strftime('%Y%m%d_%H%M%S')}"
    xlsx = gerar_excel(lev, saida / f"{base}.xlsx")
    txt = gravar_texto(lev, saida / f"{base}.txt")
    return xlsx, txt


def _executar_e_gravar(
    produtos: list[Produto],
    autorizados: Autorizados | None,
    fonte: FonteAnuncios,
    config: Config,
    *,
    demo: bool,
    saida: Path,
    banco: Path,
) -> int:
    lev = executar_levantamento(produtos, autorizados, fonte, config, demo=demo)
    finalizada_em = datetime.now(timezone.utc)
    salvar_coleta(banco, lev, finalizada_em)
    xlsx, txt = gravar_relatorios(lev, saida)
    print(gerar_texto(lev))
    print(f"Planilha: {xlsx}")
    print(f"Resumo em texto: {txt}")
    print(f"Banco de dados: {banco}")
    return SAIDA_OK


def _demo(args: argparse.Namespace, arquivo_env: Path, ambiente: Mapping[str, str]) -> int:
    # A demo ignora .env e vigia.toml: os totais esperados dependem dos limiares padrão.
    config = Config()
    produtos = ler_produtos(PRODUTOS_DEMO)
    autorizados = ler_autorizados(AUTORIZADOS_DEMO)
    # Banco próprio da demo, para dado fictício nunca se misturar ao histórico real (dados/vigia.db).
    return _executar_e_gravar(
        produtos, autorizados, FonteFixtures(config), config,
        demo=True, saida=args.saida, banco=args.saida / BANCO_DEMO,
    )


def _carregar_config_levantar(caminho: Path | None) -> Config:
    if caminho is None:
        return carregar_config(CONFIG_PADRAO if CONFIG_PADRAO.is_file() else None)
    if not caminho.is_file():
        # Arquivo pedido explicitamente e ausente é erro; cair nos padrões esconderia um erro de digitação.
        raise ErroConfig(f"{caminho}: arquivo de configuração não encontrado")
    return carregar_config(caminho)


def _levantar(args: argparse.Namespace, arquivo_env: Path, ambiente: Mapping[str, str]) -> int:
    config = _carregar_config_levantar(args.config)

    fonte_escolhida = args.fonte
    if fonte_escolhida in ("auto", "api"):
        if carregar_credenciais(arquivo_env, ambiente).completas:
            fonte_escolhida = "api"
        elif fonte_escolhida == "auto" and args.fixtures is not None:
            fonte_escolhida = "demo"
        else:
            print(MSG_SEM_CREDENCIAIS, file=sys.stderr)
            return SAIDA_CONFIG

    if fonte_escolhida == "api":
        print(MSG_API_NAO_IMPLEMENTADA, file=sys.stderr)
        return SAIDA_CONFIG

    # Daqui em diante a fonte é "demo". Nunca usa as fixtures do pacote: o CSV é do usuário.
    if args.fixtures is None:
        print("A fonte demo exige --fixtures com a pasta de respostas salvas.", file=sys.stderr)
        return SAIDA_CONFIG
    if not args.fixtures.is_dir():
        print(f"Pasta de fixtures não encontrada: {args.fixtures}", file=sys.stderr)
        return SAIDA_CONFIG

    produtos = ler_produtos(args.produtos)
    autorizados = ler_autorizados(args.autorizados) if args.autorizados is not None else None
    banco = args.banco if args.banco is not None else Path(config.armazenamento.banco)
    # Fixtures não são dado real da API: o relatório leva a marcação de demonstração.
    return _executar_e_gravar(
        produtos, autorizados, FonteFixtures(config, args.fixtures), config,
        demo=True, saida=args.saida, banco=banco,
    )


def main(
    argv: list[str] | None = None,
    *,
    arquivo_env: Path = ENV_PADRAO,
    ambiente: Mapping[str, str] | None = None,
) -> int:
    """`arquivo_env` e `ambiente` existem para os testes nunca lerem o .env nem o ambiente reais."""
    for fluxo in (sys.stdout, sys.stderr):
        # Console do Windows em cp1252 não deve derrubar a execução por causa de um caractere.
        if hasattr(fluxo, "reconfigure"):
            fluxo.reconfigure(errors="replace")
    args = _parser().parse_args(argv)
    comandos = {"demo": _demo, "levantar": _levantar}
    try:
        return comandos[args.comando](args, arquivo_env, os.environ if ambiente is None else ambiente)
    except ErroEntrada as e:
        print(f"Erro no CSV: {e}", file=sys.stderr)
        return SAIDA_CSV_INVALIDO
    except (ErroConfig, ErroArmazenamento, FixtureAusente, RotaDesconhecida) as e:
        print(f"Erro de configuração: {e}", file=sys.stderr)
        return SAIDA_CONFIG
    except ErroAutenticacao as e:
        print(f"Erro de autenticação no Mercado Livre: {e}", file=sys.stderr)
        return SAIDA_AUTENTICACAO
