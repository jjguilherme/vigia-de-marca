# Fixtures da demo: marca fictícia "Serra Clara"

Estas são respostas **cruas**, no formato da API do Mercado Livre. A `FonteFixtures` e a `FonteApiML` passam pelo mesmo parser. Todos os dados são **fictícios**: os IDs `MLB5000000xxx` / `MLB900000xx` / `9000xx` e os EANs `78990000000xx` (com dígito verificador válido) não existem.

## Mapeamento chamada → arquivo
| Chamada | Arquivo |
|---|---|
| `GET /products/search?product_identifier=E` | `products_search/ean_<E>.json` |
| `GET /products/search?q=T` | `products_search/q_<slug(T)>.json` |
| `GET /products/{P}/items` | `products_items/<P>.json` |
| `GET /items/{I}` e multiget `/items?ids=` | `items/<I>.json` (o multiget é montado: `[{"code":200,"body":...}]`) |
| `GET /users/{U}` | `users/<U>.json` |
| `GET /users/{U}/brands` (lojas oficiais do vendedor) | `users_brands/<U>.json` |
| `GET /sites/MLB/search?q=T` | `sites_search/q_<slug(T)>.json`, senão `sites_search/_padrao...` |

Sufixo `.http<NNN>.json` = resposta com status NNN (corpo de erro no padrão `{"message","error","status","cause"}`).
- `items/MLB5000000303.http404.json`: item listado no catálogo, mas o detalhe falha.
- `users/900006.http404.json`: reputação **não coletada**.
- `users_brands/900001.json`: confirma que a loja oficial 4999 é da marca "Serra Clara" (base da referência estimada do SC-004). Adicionado na v0.2.
- `sites_search/_padrao.http403.json`: conta sem acesso à busca pública (o comportamento relatado em 2025–2026).

## Grau de confiança do formato
A documentação oficial (developers.mercadolivre.com.br) bloqueou o acesso automatizado (HTTP 403). Por isso os JSONs foram montados a partir de trechos da documentação vistos em buscadores e do formato conhecido da API. **Não são cópias verbatim das páginas.**
- **Confirmado em trechos da documentação:** `seller_reputation.level_id` (ex. `5_green`, `null` sem histórico), `power_seller_status` (`silver/gold/platinum/null`), `transactions.{period,total,completed,canceled,ratings}`; `sold_quantity` exato só com o token do dono; `products/search` com `product_identifier`; multiget com `code/body`.
- **Confirmado em trechos da documentação (v0.2):** `GET /users/{id}/brands` devolve `brands: [{site_id, official_store_id, name}]`; um usuário desconhecido dá 404.
- **Inferido, validar com o token:** a lista completa de campos de `/products/{id}/items` e de `/products/search`, e os campos secundários de `/items/{id}` (shipping, pictures, tags).

Ao obter o token: salvar 1 resposta real de cada endpoint (anonimizada) em `tests/fixtures/ml_real/`, comparar com estes arquivos e ajustar (passo 16 do `PLANO.md`).

## Regerar
Os arquivos foram gerados por script. Para mudar um cenário, edite o JSON diretamente e mantenha os totais esperados em `tests/test_cli_demo.py` (ver tabela em `PLANO.md`).
