# Vigia de Marca

Monitoramento de anúncios de marcas no Mercado Livre.

O Vigia de Marca consulta os anúncios públicos dos produtos de uma marca e gera um relatório para o time comercial com:

- **Quantos vendedores** anunciam cada produto
- **Quem vende abaixo do preço de referência** da marca
- **Vendedores fora da lista de revendedores autorizados**
- **Anúncios que precisam de verificação**, como preço muito abaixo do normal ou vendedor sem histórico

## Como funciona

1. A marca informa a lista de produtos (SKU ou EAN), o preço de referência e, se quiser, a lista de revendedores autorizados.
2. A ferramenta consulta os anúncios pela API oficial do Mercado Livre.
3. As regras de monitoramento marcam cada anúncio.
4. Sai um relatório em planilha, com um resumo por produto e a lista completa de anúncios.

## O que a ferramenta NÃO faz

- Não publica nem edita anúncios
- Não envia mensagens a vendedores
- Não faz denúncias automáticas
- Não acusa ninguém de falsificação: anúncios fora do padrão são marcados apenas como "verificar"

## Status

Em desenvolvimento (MVP). Uso inicial interno.

## Contato

Guilherme de Souza: [seu e-mail aqui]
