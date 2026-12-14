from datetime import datetime, timezone

from vigia.coleta import parser
from vigia.coleta.fonte import AcessoNegado, Transporte
from vigia.config import Config
from vigia.modelos import Anuncio, LojaOficial, Produto, ProdutoCatalogo, ResultadoColeta, Vendedor

TAMANHO_LOTE_MULTIGET = 20
LIMITE_PAGINA_ITENS = 50
AVISO_BUSCA_PUBLICA_403 = (
    "Busca pública indisponível (HTTP 403): cobertura limitada a anúncios de catálogo"
)


def _plural(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


class ColetorML:
    """Toda a lógica de coleta no Mercado Livre. As fontes só trocam o transporte."""

    nome = "ml"

    def __init__(self, transporte: Transporte, config: Config):
        self.transporte = transporte
        self.config = config
        self.busca_publica_disponivel = config.coleta.usar_busca_publica
        self._vendedores: dict[int, Vendedor] = {}
        # Cache por execução de /users/{id}/brands; tupla vazia também quando a chamada falhou.
        self._lojas: dict[int, tuple[LojaOficial, ...]] = {}

    def coletar(self, produto: Produto) -> ResultadoColeta:
        avisos: list[str] = []
        listados: dict[str, parser.ItemListado] = {}

        catalogos = self._produtos_catalogo(produto, avisos)
        for catalogo in catalogos:
            for item in self._itens_do_catalogo(catalogo.product_id, avisos):
                listados.setdefault(item.item_id, item)

        usou_busca_publica = False
        if self.busca_publica_disponivel:
            itens = self._busca_publica(produto, avisos)
            if itens is not None:
                usou_busca_publica = True
                for item in itens:
                    listados.setdefault(item.item_id, item)

        anuncios = self._detalhar(produto, list(listados.values()), avisos)
        lojas = self._lojas_oficiais(anuncios, avisos)  # antes de congelar os avisos
        return ResultadoColeta(
            produto=produto,
            anuncios=tuple(anuncios),
            avisos=tuple(avisos),
            cobertura="catalogo+busca_publica" if usou_busca_publica else "catalogo",
            anuncios_listados=len(listados),
            catalogos=tuple(catalogos),
            lojas_oficiais=lojas,
        )

    def _lojas_oficiais(self, anuncios: list[Anuncio], avisos: list[str]) -> tuple[LojaOficial, ...]:
        """Lojas oficiais dos vendedores com algum anúncio de loja oficial. Não decide se é da marca."""
        vendedores = []
        for a in anuncios:
            sid = a.vendedor.seller_id
            if a.loja_oficial_id is not None and sid is not None and sid not in vendedores:
                vendedores.append(sid)
        lojas: list[LojaOficial] = []
        for sid in vendedores:
            lojas.extend(self._lojas_do_vendedor(sid, avisos))
        return tuple(lojas)

    def _lojas_do_vendedor(self, seller_id: int, avisos: list[str]) -> tuple[LojaOficial, ...]:
        if seller_id in self._lojas:
            return self._lojas[seller_id]
        try:
            r = self.transporte.get(f"/users/{seller_id}/brands")
            status = r.status
        except AcessoNegado:
            r, status = None, 403
        lojas = tuple(parser.parse_user_brands(r.corpo, seller_id)) if status == 200 else ()
        if status != 200:
            avisos.append(f"Lojas oficiais do vendedor {seller_id} não coletadas (HTTP {status})")
        self._lojas[seller_id] = lojas
        return lojas

    def _produtos_catalogo(self, produto: Produto, avisos: list[str]) -> list[ProdutoCatalogo]:
        params = {"status": "active", "site_id": "MLB"}
        if produto.ean:
            params["product_identifier"] = produto.ean
            descricao = f"EAN {produto.ean}"
            via = "ean"
        else:
            params["q"] = produto.termo_busca
            params["limit"] = self.config.coleta.max_produtos_catalogo_por_termo
            descricao = f"termo {produto.termo_busca!r}"
            via = "termo"
        try:
            r = self.transporte.get("/products/search", params)
        except AcessoNegado:
            avisos.append(f"Catálogo inacessível (HTTP 403) na busca por {descricao}")
            return []
        if r.status != 200:
            avisos.append(f"Busca no catálogo por {descricao} falhou (HTTP {r.status})")
            return []
        catalogos = parser.parse_products_search(r.corpo, via)
        if not produto.ean:
            catalogos = catalogos[: self.config.coleta.max_produtos_catalogo_por_termo]
        if not catalogos:
            avisos.append(f"Nenhum produto de catálogo encontrado para {descricao}")
        return catalogos

    def _itens_do_catalogo(self, product_id: str, avisos: list[str]) -> list[parser.ItemListado]:
        maximo = self.config.coleta.max_anuncios_por_produto
        itens: list[parser.ItemListado] = []
        offset = 0
        total: int | None = None
        while len(itens) < maximo:
            params = {"limit": LIMITE_PAGINA_ITENS, "offset": offset}
            try:
                r = self.transporte.get(f"/products/{product_id}/items", params)
            except AcessoNegado:
                avisos.append(f"Anúncios do produto de catálogo {product_id} não coletados (HTTP 403)")
                break
            if r.status != 200:
                avisos.append(f"Anúncios do produto de catálogo {product_id} não coletados (HTTP {r.status})")
                break
            pagina = parser.parse_products_items(r.corpo)
            total = pagina.total
            if not pagina.itens:
                break
            itens.extend(pagina.itens)
            offset += len(pagina.itens)
            if total is None or offset >= total:
                break
        if len(itens) >= maximo and (total is None or total > maximo):
            avisos.append(f"Produto de catálogo {product_id}: limite de {maximo} anúncios atingido")
        return itens[:maximo]

    def _busca_publica(self, produto: Produto, avisos: list[str]) -> list[parser.ItemListado] | None:
        """Itens da busca pública, ou None se ela não estiver disponível."""
        termo = produto.ean or produto.termo_busca
        try:
            r = self.transporte.get("/sites/MLB/search", {"q": termo, "limit": LIMITE_PAGINA_ITENS})
        except AcessoNegado:
            self.busca_publica_disponivel = False
            avisos.append(AVISO_BUSCA_PUBLICA_403)
            return None
        if r.status != 200:
            avisos.append(f"Busca pública por {termo!r} falhou (HTTP {r.status})")
            return None
        return list(parser.parse_sites_search(r.corpo).itens)

    def _detalhar(
        self, produto: Produto, listados: list[parser.ItemListado], avisos: list[str]
    ) -> list[Anuncio]:
        anuncios: list[Anuncio] = []
        falhas: list[str] = []
        for i in range(0, len(listados), TAMANHO_LOTE_MULTIGET):
            lote = listados[i : i + TAMANHO_LOTE_MULTIGET]
            try:
                r = self.transporte.get("/items", {"ids": ",".join(x.item_id for x in lote)})
            except AcessoNegado:
                falhas.extend(x.item_id for x in lote)
                continue
            if r.status != 200:
                falhas.extend(x.item_id for x in lote)
                continue
            entradas = parser.parse_multiget(r.corpo)
            # O multiget devolve na mesma ordem dos ids pedidos; entradas de erro não trazem o id.
            for listado, entrada in zip(lote, entradas):
                anuncio = None
                if entrada.code == 200:
                    anuncio = self._montar_anuncio(produto, listado, entrada.body, avisos)
                if anuncio is None:
                    falhas.append(listado.item_id)
                else:
                    anuncios.append(anuncio)
            falhas.extend(x.item_id for x in lote[len(entradas) :])
        if falhas:
            n = _plural(len(falhas), "anúncio não pôde ser detalhado", "anúncios não puderam ser detalhados")
            avisos.append(f"{n} ({', '.join(falhas)})")
        return anuncios

    def _montar_anuncio(
        self, produto: Produto, listado: parser.ItemListado, corpo, avisos: list[str]
    ) -> Anuncio | None:
        seller_id = parser.seller_id_do_item(corpo) or listado.seller_id
        vendedor = self._vendedor(seller_id, avisos) if seller_id is not None else Vendedor(seller_id=None)
        return parser.parse_item(
            corpo,
            sku=produto.sku,
            vendedor=vendedor,
            origem=listado.origem,
            coletado_em=datetime.now(timezone.utc),
        )

    def _vendedor(self, seller_id: int, avisos: list[str]) -> Vendedor:
        if seller_id in self._vendedores:
            return self._vendedores[seller_id]
        try:
            r = self.transporte.get(f"/users/{seller_id}")
            status = r.status
        except AcessoNegado:
            r, status = None, 403
        vendedor = parser.parse_user(r.corpo) if status == 200 else None
        if vendedor is None:
            vendedor = parser.vendedor_nao_coletado(seller_id)
            avisos.append(f"Reputação do vendedor {seller_id} não coletada (HTTP {status})")
        self._vendedores[seller_id] = vendedor
        return vendedor
