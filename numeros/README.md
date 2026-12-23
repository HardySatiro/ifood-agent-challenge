# Configuração por número

Cada pasta `numeros/<numero>/` é a configuração de um número de WhatsApp que manda mensagem. O nome da pasta é o número em dígitos, sem `+`.

Cada pasta tem:

- `config.json` — `base` (dados validados; só mudam com confirmação), `dados` (o que evolui na conversa), `negocio` (orcamento, taxa, moeda, prazo), `pendencias` e `historico`.
- `cardapio.json` — itens, preços, margem alvo, origem e pendências do cardápio daquele número/cliente.
- `README.md` — como preencher e as regras.

Para um número novo:

1. Copie `_modelo/` para `numeros/<numero>/`.
2. Preencha só o que tiver fonte. Sem fonte, use `null` ou `pendencias`.
3. Registre no `historico` o que foi criado ou alterado.
4. Não grave segredos (chaves de API, tokens, senhas).

Regra central: `base` é o que a pessoa confirmou; `dados` é o que a conversa vai mudando. Custos, CMV, margem e compras são internos e não vão para o cliente.