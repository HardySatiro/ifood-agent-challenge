---
id: README
titulo: "Índice das FAQs oficiais do iFood"
categoria: "Índice"
tipo: indice
atualizado: "2026-12-22"
acesso: "2026-12-22"
tags: [indice, faq, ifood]
link: "https://institucional.ifood.com.br/ajuda/"
fontes:
  - "https://institucional.ifood.com.br/ajuda/"
---

# FAQs oficiais do iFood

Pasta com resumos das FAQs oficiais do iFood, em português, com o link da fonte em cada arquivo.

## Como usar a busca

A ferramenta lê todos os arquivos `.md` desta pasta e busca no título, nas tags e no texto.

.venv/bin/python tools/ifood_faq.py list
.venv/bin/python tools/ifood_faq.py search suporte
.venv/bin/python tools/ifood_faq.py search reembolso --limit 5
.venv/bin/python tools/ifood_faq.py show 01-suporte-do-ifood
.venv/bin/python tools/ifood_faq.py search comissao --json
```

- `list` mostra o id, a categoria, a data de atualização e o título de cada FAQ.
- `search` termina com código 1 quando não encontra nada.
- `--json` devolve os resultados em estrutura pronta para outra aplicação.
- `show <id>` imprime o arquivo inteiro.

## Índice

| Arquivo | Tópico | Fonte oficial |
|---|---|---|
| `01-suporte-do-ifood.md` | Canal de atendimento, golpes, prazos e o que o suporte resolve | [Clientes: como falar com o suporte do iFood?](https://institucional.ifood.com.br/clientes/suporte-do-ifood/) |
| `02-conta-e-cadastro.md` | Cadastro, notificações, pedidos, taxa de serviço e exclusão de conta | [Gerenciamento de Conta e Cadastro iFood](https://institucional.ifood.com.br/ajuda/conta-e-cadastro-ifood/) |
| `03-cancelar-pedido.md` | Quando dá para cancelar, atraso e reembolso | [Como cancelar o pedido no iFood](https://institucional.ifood.com.br/ajuda/como-cancelar-o-pedido-no-ifood/) |
| `04-problemas-com-o-pedido.md` | Pedido errado, incompleto, atrasado ou não recebido | [Problemas com o pedido iFood](https://institucional.ifood.com.br/ajuda/problemas-com-o-pedido-ifood/) |
| `05-reembolsos-e-estornos.md` | Acompanhamento, prazos por forma de pagamento e reembolso em saldo | [Reembolsos e Estornos](https://institucional.ifood.com.br/ajuda/reembolsos-e-estornos/) |
| `06-pagamentos-e-carteira.md` | Formas de pagamento, vale-refeição, combinação de pagamentos e saldo | [Meios de pagamento e Carteira iFood](https://institucional.ifood.com.br/ajuda/pagamentos-e-carteira-ifood/) |
| `07-cobrancas-indevidas.md` | Cobrança duplicada, cobrança indevida e falha de pagamento | [Problemas de Pagamento e Cobranças Indevidas](https://institucional.ifood.com.br/ajuda/problemas-de-pagamento-e-cobrancas-indevidas/) |
| `08-avaliacoes.md` | Como avaliar pedido e entrega | [Avaliações de Pedidos iFood](https://institucional.ifood.com.br/ajuda/avaliacoes-de-pedidos-ifood/) |
| `09-cupons-e-descontos.md` | Uso de cupom, programa de fidelidade e problemas de aplicação | [Cupons e Descontos do iFood](https://institucional.ifood.com.br/ajuda/cupons-e-descontos-do-ifood/) |
| `10-entrega-e-mercado.md` | Acompanhamento, atraso e pedido de mercado | [Como funciona a entrega do iFood](https://institucional.ifood.com.br/ajuda/como-funciona-a-entrega-do-ifood/) e [Delivery de Mercado no iFood](https://institucional.ifood.com.br/ajuda/delivery-de-mercado-no-ifood/) |
| `20-planos-e-taxas-restaurantes.md` | Planos, comissão, taxa de pagamento, mensalidade e repasse | [iFood para Parceiros](https://institucional.ifood.com.br/comunidade/parceiros/) e [Taxas do iFood para restaurante](https://blog-parceiros.ifood.com.br/taxas-ifood/) |
| `21-repasse-e-financeiro.md` | O que é repasse, como é calculado e glosário financeiro | [FAQ Financeiro RESTAURANTES](https://blog-parceiros.ifood.com.br/wp-content/uploads/2023/05/faq-financeiro.pdf) |
| `22-programa-desconto-comissao.md` | Programa de desconto na comissão, teto de pedidos e taxa POL | [Programa Desconto na Comissão](https://blog-parceiros.ifood.com.br/programa-desconto-comissao/) |
| `30-entregadores.md` | Suporte no app, segurança, desativação, exclusão e operação | [Ajuda iFood Entregadores](https://entregador.ifood.com.br/ajuda/) |

## Importante

- Estes são resumos de páginas oficiais acessadas em 22/12/2026. O iFood muda telas, prazos e valores com o tempo; confira sempre no app ou na página oficial citada.
- O material não substitui o atendimento oficial, o contrato da sua loja nem as condições do seu plano.
- As FAQs de clientes vão de `01` a `10`; as de parceiros vão de `20` a `22`; as de entregadores estão em `30`.
