# Vigia de Marca

Ferramenta de linha de comando que ajuda **titulares de marca** (e representantes autorizados por elas) a acompanhar como seus produtos são anunciados no Mercado Livre. Ela usa **somente a API oficial do Mercado Livre, em modo leitura**, e gera um relatório em planilha para o time comercial ou jurídico da marca revisar.

> **Status:** MVP em desenvolvimento. A demonstração com dados fictícios já funciona de ponta a ponta. A integração autenticada com a API (OAuth) está sendo implementada agora.

---

## Por que existe

Marcas que vendem no Mercado Livre precisam saber, de forma organizada:

- **quantos vendedores** anunciam cada produto;
- **quem anuncia abaixo do preço de referência** da marca;
- **quais vendedores não estão na lista de revendedores autorizados** que a própria marca informa;
- **quais anúncios merecem verificação**, por exemplo um preço muito abaixo do normal somado a outro sinal (vendedor sem histórico, anúncio usado, termo como "réplica" no título).

Hoje isso costuma ser feito à mão, anúncio por anúncio. O Vigia de Marca organiza essas informações públicas numa planilha. Quem decide o que fazer com elas é sempre uma pessoa da marca.

## Quem usa

- A própria marca, ou um representante autorizado por ela, monitorando **os produtos dessa marca**.
- A ferramenta roda no computador de quem a usa. Não é um serviço aberto ao público e não monitora produtos de terceiros por conta própria.

## Como funciona

1. A marca fornece um CSV com seus produtos: `marca, sku, ean, nome_produto, termo_busca, preco_referencia`. Opcionalmente, fornece também a lista de revendedores autorizados (`seller_id` ou `nickname`).
2. Para cada produto, a ferramenta localiza o **produto de catálogo** pelo EAN (ou pelo termo de busca) e lista os anúncios vinculados a ele.
3. Busca os detalhes dos anúncios e a reputação pública dos vendedores.
4. Descarta anúncios que não correspondem ao produto. Um anúncio vinculado ao catálogo confirmado ou com GTIN igual ao EAN é mantido; os demais precisam ter a marca e o nome do produto no título.
5. Aplica as regras configuráveis e gera:
   - uma **planilha Excel**: um resumo em linguagem simples, os anúncios com as marcações, o ranking de vendedores e uma aba de evidências para revisão;
   - um **resumo em texto** com os números principais.

### Regras de marcação

| Marcação | Quando | Observação |
|---|---|---|
| Abaixo da referência | preço < referência × (1 − tolerância). Tolerância padrão: 5% | A referência vem da tabela da marca. Sem ela, é estimada pelo preço da loja oficial da marca, e o relatório sempre indica isso. |
| Não autorizado | vendedor fora da lista informada pela marca | Só é avaliada se a lista for fornecida. |
| Termo suspeito no título | palavras como "réplica" ou "similar" (lista configurável) | É um sinal, não uma conclusão. |
| **Anúncio suspeito, verificar** | preço < 60% da referência **e** pelo menos um sinal extra, ou preço < 30% da referência | Nunca é tratado como acusação. Dado que a API não fornece nunca conta como sinal. |

## Uso da API do Mercado Livre

Todas as chamadas são **GET (somente leitura)** na `api.mercadolibre.com`, site **MLB**:

| Endpoint | Para quê |
|---|---|
| `GET /products/search?site_id=MLB&status=active&product_identifier={EAN}` (ou `q=` quando não há EAN) | Localizar o produto de catálogo da marca |
| `GET /products/{product_id}/items` | Listar os anúncios vinculados ao produto de catálogo (paginado, 50 por página) |
| `GET /items?ids=...` | Detalhes dos anúncios (multiget, até 20 por chamada) |
| `GET /users/{seller_id}` | Nickname e reputação pública do vendedor |
| `GET /users/{seller_id}/brands` | Confirmar que uma loja oficial pertence à marca (usado só para estimar a referência de preço) |
| `GET /sites/MLB/search` | Opcional. Se responder 403, é desligado na hora e a cobertura fica só no catálogo, o que o relatório informa |

**Boas práticas de uso** (definidas no projeto e configuráveis em `vigia.toml`; o cliente HTTP faz parte da integração em andamento):

- Pausa entre chamadas (padrão de 0,25 s) e no máximo 4 novas tentativas, com espera crescente, só em erros temporários (429 e 5xx).
- A execução para com mensagem clara em erro de autenticação (401). Um 403 é registrado como "não coletado", sem tentativa de contorno.
- Cache por execução: cada vendedor é consultado uma única vez.
- Limite configurável de anúncios por produto (padrão: 200).
- **Não faz raspagem de páginas**, não contorna bloqueios nem CAPTCHA e não usa nenhuma fonte além da API oficial. Se a API não fornece um dado, o relatório mostra "não coletado".

**Autenticação:** OAuth 2.0 (authorization code), conforme a documentação oficial. O `access_token` e o `refresh_token` ficam apenas num arquivo `.env` local, fora do controle de versão, e nunca aparecem em logs ou relatórios.

## Dados guardados

Tudo fica **localmente**, num banco SQLite no computador de quem roda a ferramenta. Nada é enviado a servidores de terceiros.

- **Produtos:** os que a própria marca informou no CSV.
- **Anúncios:** id, título, preço, condição, link, status, GTIN, produto de catálogo e loja oficial.
- **Vendedores:** só dados públicos da API, ou seja, id, nickname, nível de reputação, status MercadoLíder e contagem de vendas.
- **Coletas:** data, cobertura e parâmetros usados, para manter o histórico entre execuções.

**Não coleta** dados de compradores, perguntas, mensagens, pedidos ou qualquer dado pessoal além dos dados públicos de vendedor listados acima.

## O que a ferramenta NÃO faz

- Não publica, edita nem pausa anúncios. Não faz nenhuma chamada de escrita na API.
- Não envia mensagens a vendedores nem a compradores.
- **Não faz denúncias.** A aba "Evidencias BPP" é material de apoio para o titular da marca revisar e, **se concordar**, preencher e enviar ele mesmo pelo Brand Protection Program do Mercado Livre. A ferramenta não se comunica com o programa.
- Não acusa ninguém. Anúncios fora do padrão aparecem como "verificar", e o relatório repete que os sinais podem ter explicação legítima.

## Exemplo de saída

A demonstração usa uma marca **fictícia** ("Serra Clara") e respostas da API salvas em arquivo. Ela não acessa a rede e todas as abas trazem a faixa "DADOS FICTÍCIOS – DEMONSTRAÇÃO".

```
$ python -m vigia demo --saida relatorios/

Analisei 5 produtos da marca Serra Clara no Mercado Livre e encontrei:
- 15 anúncios de 6 vendedores distintos;
- 9 anúncios abaixo do preço de referência (1 produto com referência estimada pelo preço da loja oficial);
- 9 anúncios de 4 vendedores fora da lista de autorizados;
- 1 anúncio com termo suspeito no título;
- 5 anúncios suspeitos, verificar.
```

A planilha tem 5 abas: **Resumo** (com o bloco "Em resumo" em linguagem simples), **Anuncios**, **Vendedores**, **Evidencias BPP** e **Sobre a coleta** (critérios, limiares e avisos da coleta).

## Como rodar

```
pip install openpyxl httpx python-dotenv
python -m vigia demo --saida relatorios/      # demonstração com dados fictícios, sem rede
pip install pytest && python -m pytest        # testes (sem rede)
```

Com credenciais da API (quando a integração estiver concluída), copie `.env.example` para `.env`, preencha as variáveis e rode:

```
python -m vigia levantar --produtos dados/marca.csv --autorizados dados/autorizados.csv --saida relatorios/
```

## Desenvolvimento

- Python 3.11+, dependências: `openpyxl`, `httpx`, `python-dotenv`.
- Mais de 350 testes automatizados (`pytest`). Nenhum teste acessa a rede: todos usam respostas da API salvas em JSON.
- Os limiares das regras ficam em `vigia.toml`.

## Contato

Guilherme de Souza: <joaooguilherme.dev@gmail.com>

---

### Resumen en español

Vigia de Marca es una herramienta de línea de comandos para que **titulares de marca** (o sus representantes autorizados) revisen cómo se publican sus propios productos en Mercado Libre Brasil (MLB). Usa **solo la API oficial, en modo lectura**: catálogo de productos, ítems, reputación pública del vendedor y tiendas oficiales. Genera una planilla para revisión humana. No publica ni modifica anuncios, no envía mensajes, no hace denuncias automáticas y no hace scraping. Los datos quedan solo en la computadora del usuario.
