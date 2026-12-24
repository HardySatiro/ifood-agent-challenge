# Pasta do número 554195116212

Esta pasta guarda a configuração base e os dados que mudam da conversa do número que manda mensagem.

- `config.json`: `base` (dados validados, só mudam com confirmação), `dados` (preferencias, pedidos, compras, equipamentos, habilidades e observacoes), `negocio` (orcamento, taxa, moeda e prazo), `pendencias` e `historico`.
- `cardapio.json`: itens, apresentação, preço, margem alvo, origem e pendências do cardápio daquele número.

Regras rápidas:

- Número novo: copie `_modelo/`, renomeie para o número em dígitos e preencha só o validado.
- Interação: atualize `dados` e `historico`; registre data e o que mudou.
- Não invente dado, preço ou fonte. Sem fonte, use `null` ou `pendencias`.
- Não grave segredos (chaves de API, tokens, senhas).
- Custos e margem são internos; não exponha em `cardapio.json` para o cliente.