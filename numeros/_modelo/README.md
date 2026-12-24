# Modelo de pasta por número

Crie uma pasta por número de WhatsApp que mande mensagem. Use só dígitos, sem `+`, no nome da pasta.

Passos:

1. Copie `_modelo/` para `numeros/<numero>/`.
2. Preencha `config.json` com as informações base que você já validou. O que não tiver fonte fica `null` ou entra em `pendencias`.
3. Preencha `cardapio.json` com o cardápio daquele número/cliente. Itens sem preço confirmado ficam com status de rascunho.
4. Registre no `historico` o que foi alterado e quando. Só mude `base` com confirmação explícita; `dados` é o que evolui na conversa.

Regras:

- Não invente nome, cidade, plataforma, preço ou dado de conta.
- Não grave chaves de API, tokens ou senhas.
- `cardapio.json` é o que pode ir para o cliente; custos, CMV, margem e compras ficam em `config.json`/notas internas e não são expostos.
- Se o menu for o mesmo para vários números, centralize depois em uma fonte única e aponte as pastas para ela.