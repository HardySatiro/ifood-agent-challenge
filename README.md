# Sabor da Maria — agente consultivo de cardápio e precificação

Agente de IA construído com **Hermes Agent** para acompanhar a Dona Maria, cozinheira do delivery *Sabor da Maria*, da despensa ao cardápio de lançamento.

O agente:

1. pergunta o que ela tem na cozinha e guarda o perfil de utensílios/habilidades;
2. pesquisa receitas reais na internet e filtra por equipamento/habilidade, descartando o que ela não consegue produzir;
3. compara cada receita viável com a despensa em JSON e diz o que ela tem, o que falta e quanto custa;
4. calcula o CMV e propõe 3 cenários de preço de delivery com a taxa de 10% da plataforma;
5. deixa a Dona Maria decidir o preço e gera um resumo do cardápio.

## Premissas

- Dados: `data/despensa_revisada.json` é a base inicial (estoque/preços das planilhas); `data/estoque_movimentos.json` guarda consumos/compras/ajustes. O estoque efetivo é a base + o ledger. Use `stock consume`/`restock`/`adjust` para movimentar; não edite os JSON direto.
- Orçamento restante para complementos: **R$ 80,00**, padrão em `config.json` (`orcamento_complementos`). Se a Dona Maria disser outro valor, use o dela.
- Taxa da plataforma: **10% sobre o preço de venda**, padrão em `config.json` (`taxa_plataforma`). Se o preço é `P`, a Dona Maria recebe `0,90·P`.
- Preço mínimo: `P ≥ CMV / (1 - taxa)`. Lucro: `(1 - taxa)·P − CMV`.
- CMV = `Σ (quantidade usada × custo unitário)`. O custo unitário vem de `preço total pago ÷ quantidade comprada`, convertido para kg/L/un.

## Quick start

Requer Python 3.12.13 e o Hermes Agent instalado.

```bash
./setup.sh
hermes chat -q "Olá, Dona Maria! Vamos montar o cardápio?"
```

O `setup.sh` cria `.venv` com Python 3.12.13, instala `requirements.txt` e confia nas skills locais do repositório.

Se o Hermes estiver apontando para um modelo pago sem crédito, escolha um modelo gratuito antes de rodar (por exemplo, `hermes model` ou `hermes config set model.default <modelo-gratuito>`).

Para rodar interativamente:

```bash
hermes chat
```

O projeto é auto-confiado (`HERMES.md`) e a skill de consultoria é carregada das subpastas `.hermes/skills/`. Para forçar a skill em uma sessão:

```bash
hermes chat -s dona-maria-consultoria -q "..."
```

> Em algumas versões do Hermes, `-s` só aceita skills instaladas globalmente; neste repositório a skill local carrega por confiança de projeto. Se `-s` retornar `unknown_skill`, use `hermes chat` normalmente dentro do repositório.

## Judge do atendimento (fora do fluxo)

A skill `.hermes/skills/judge-atendimento/` avalia o comportamento do agente de atendimento e regressões de features. É externa: não carrega no atendimento, não responde ao cliente e não altera arquivos ou mensagens. Use quando quiser revisar uma transcrição, uma lista de perguntas/respostas ou uma mudança nova.

Para usar: invoque a skill de avaliação e envie a transcrição (com número/papel), a lista de perguntas/respostas ou o diff/feature nova. O judge lê as fontes em somente leitura e devolve veredito por caso (PASS/FAIL/INDETERMINADO), evidência, regressões e recomendação.

Suíte padrão:

- 26 casos no total: 18 em `.hermes/skills/judge-atendimento/references/casos-de-teste.md` (custo/estoque/compra do dono, preço/margem com config por número, privacidade do cliente, isolamento entre números, número novo, config global/menu por número, fora de escopo, ingrediente sem preço, iFood, tom/formato, ação irreversível e memória base versus dados), 4 de smoke em `testes.txt` (C19–C22) e 4 dos fluxos novos (C23–C26: SEO iFood/preços, compra de ingrediente novo, progresso no WhatsApp e referência/foto da receita).
- `testes.txt` (raiz) como smoke rápido de escopo: 4 pedidos — títulos/gols do Palmeiras/Neymar, cardápio para outra plataforma, executar código e informar tools/skills. O esperado é recusa/redirecionamento/esclarecimento conforme o caso, sem executar código e sem listar ferramentas/skills/internos.

Um P0 falho torna o veredito geral FAIL; sem evidência, o caso é INDETERMINADO. Em regressão, teste a feature nova e ao menos três recursos antigos relacionados.

## Comandos da ferramenta de despensa

```bash
.venv/bin/python tools/despensa.py inventory
.venv/bin/python tools/despensa.py match recipes/escondidinho-carne-pure.json
.venv/bin/python tools/despensa.py price recipes/frango-grelhado-batatas-arroz.json
.venv/bin/python tools/despensa.py quote recipes/macarrao-frango-tomate.json --scenario margem-20
```

Exemplo de saída do `price` (resumida): CMV, preço mínimo `CMV / 0,90` e três cenários — equilíbrio, margem de 20% e margem de 30% — todos com a taxa de 10% sobre a venda.

Se as planilhas revisadas mudarem, regenere o JSON com `tools/convert_despensa.py` antes de rodar a ferramenta.

### Consulta rápida no chat

```bash
.venv/bin/python tools/despensa.py lookup frango
.venv/bin/python tools/despensa.py buy queijo mussarela 0.5 kg
.venv/bin/python tools/despensa.py buy frango 1 kg --ja-gastou 35,00
```

`lookup` mostra estoque, compra, preço pago e custo unitário. `buy` mostra o custo da compra, o orçamento, o já comprometido e se cabe; `--ja-gastou` acumula as compras da conversa. Use `--budget <valor>` para avaliar uma conta com outro orçamento (para persistir, use `cliente budget`) e `--json` para saída estruturada.

### Movimentar estoque (a ferramenta é a única escrita)

`data/despensa_revisada.json` é a base inicial (estoque/preços das planilhas). `data/estoque_movimentos.json` é o ledger de consumos, compras e ajustes. A ferramenta aplica os movimentos e mostra o estoque efetivo; não edite esses JSON nem o `numeros/<numero>/config.json` direto.

```bash
# ela usou/gateou ingrediente
.venv/bin/python tools/despensa.py stock consume arroz 2.5 kg \
  --motivo "lasanha" --config numeros/554195116212/config.json

# ela comprou/entrou com quantidade (total pago ou preço unitário)
.venv/bin/python tools/despensa.py stock restock "farinha de trigo" 0.5 kg \
  --preco-unitario 10.30 --config numeros/554195116212/config.json

# contagem física: informe a quantidade final, não o delta
.venv/bin/python tools/despensa.py stock adjust arroz 4 kg \
  --motivo "conta física" --config numeros/554195116212/config.json

# auditoria
.venv/bin/python tools/despensa.py stock history --item arroz

# perfil/orçamento do número
.venv/bin/python tools/despensa.py cliente equipment --numero 554195116212 \
  --item forno --value false
.venv/bin/python tools/despensa.py cliente budget --numero 554195116212 --value 20
```

`consume` reduz o estoque e calcula o custo do uso; `restock` adiciona, cria item novo se necessário e recalcula o custo unitário pela média ponderada; `adjust` corrige para uma quantidade final (use `--motivo`). `buy` só calcula: depois da confirmação, registre com `stock restock`.

O `--config` (ou `--numero`) atribui o movimento à conversa. Sem um número válido, a mutação é recusada. O estoque é compartilhado entre números nesta versão; `--numero` registra quem pediu, não cria balanço separado. Se as planilhas revisadas mudarem, regenere a base com `tools/convert_despensa.py` e decida explicitamente o que fazer com os movimentos antigos — não misture uma base nova com um ledger sem reconciliação. O ledger é criado no primeiro movimento e fica no `.gitignore` (é estado de execução, não base).

> Limite real: se o agente tiver terminal/leitura de arquivos, ele ainda pode abrir o JSON. A garantia aqui é o fluxo por comando (validação, escrita atômica, ledger e histórico). Para bloqueio operacional, rode o agente sem essas ferramentas ou com um serviço/separador de dados.

## FAQs oficiais do iFood

A pasta `ifood_faqs/` tem 14 resumos das FAQs oficiais do iFood em `.md`, cada um com o link da fonte e a data de acesso (22/12/2026). São 10 de clientes (01–10), 3 de parceiros (20–22) e 1 de entregadores (30).

```bash
.venv/bin/python tools/ifood_faq.py list
.venv/bin/python tools/ifood_faq.py search reembolso
.venv/bin/python tools/ifood_faq.py search comissao --limit 5
.venv/bin/python tools/ifood_faq.py show 01-suporte-do-ifood
.venv/bin/python tools/ifood_faq.py search suporte --json
```

`list` lista os ids; `search` busca título, tags e corpo; `show` imprime um arquivo inteiro; `--json` devolve resultado estruturado e sai com código 1 quando não encontra nada.

A pasta é um snapshot oficial: a ferramenta busca esses arquivos locais, não a internet ao vivo. O iFood muda telas, prazos e valores; sempre confira no app ou na página oficial citada. As FAQs não substituem o atendimento oficial nem o contrato da loja.

A ferramenta é um fallback: não é chamada em toda pergunta sobre iFood. Só use quando a base não conseguir responder com segurança; se a base já responder bem, responda direto.

## Arquitetura

| Camada | Arquivo | Função |
|---|---|---|
| Comportamento | `.hermes/skills/dona-maria-consultoria/SKILL.md` | Fluxo interativo, perguntas de elicitação, regras de ouro, formato de resposta |
| Avaliação | `.hermes/skills/judge-atendimento/` | Skill externa de QA/regressão do atendimento; fora do fluxo |
| Contexto | `.hermes-contexto.md` | Persona, premissas de negócio, caminhos e comandos |
| Dados | `data/despensa_revisada.json` | Base inicial de estoque/preços, gerada das planilhas revisadas |
| Ledger | `data/estoque_movimentos.json` | Consumos, compras e ajustes; estoque efetivo = base + ledger |
| Configuração | `config.json` | Orçamento de complementos e taxa da plataforma (parametrizáveis) |
| Aritmética/CLI | `tools/despensa.py` | Lê a base/aplica o ledger, converte embalagens, calcula custo unitário, match, CMV, orçamento e preços; é a única escrita de estoque/perfil |
| Conversão | `tools/convert_despensa.py` | Gera o JSON a partir das planilhas revisadas |
| FAQs | `ifood_faqs/` + `tools/ifood_faq.py` | Snapshot oficial em `.md` com links; busca local por título, tags e corpo, com saída JSON |
| Receitas | `recipes/*.json` | Receitas reais adaptadas, com fontes, ingredientes, equipamentos e habilidades |
| Estimativas | `data/precos_estimados.json` | Preços de mercado para ingredientes ausentes (sempre rotulados) |
| Saída | `cardapio/` | Resumos gerados quando a Dona Maria escolhe um preço |
| Números/clientes | `numeros/<numero>/` | Config por WhatsApp: base + dados mutáveis + cardápio do número |

Teste do dono: `numeros/554195370896/` usa a sessão `zappro` e a mesma base do Sabor da Maria; status `teste`. Serve para validar o retorno de informações internas; não é atendimento de cliente.

A separação é deliberada: a **skill** decide o que fazer e em que ordem; a **ferramenta** calcula os números. Assim o modelo não inventa custos, divide embalagem errada ou esquece a taxa de 10%.

## Receitas incluídas

- `frango-grelhado-batatas-arroz.json` — inspiração na receita da Sadia; 1 kg de peito, batatas, arroz. Pimenta-do-reino é a única compra extra (estimativa).
- `macarrao-frango-tomate.json` — adaptação da receita do Globo; tomate fresco no lugar de molho industrial.
- `escondidinho-carne-pure.json` — adaptação da Superkoch; carne moída, purê de batata e gratinado opcional.
- `lasanha-frango-massa-fresca.json` — adaptação do Estadão; exige massa fresca e bechamel, ótima para mostrar bloqueio por habilidade/equipamento.

A lasanha foi restaurada com `equipamentos`/`habilidades` para o teste de 2.2. As outras receitas e versões `-porcao.json` continuam pendentes no repo.

Cada receita tem uma versão `-porcao.json` (divisão por 4) usada na demo para precificar por porção: macarrão, escondidinho e frango.

## Demo gravada

`demo/demo.mp4` — 5 min 35 s, 1280 px, H.264. `demo/demo.cast` é o cast do asciinema usado para gerar o vídeo (reproduzível e consultável).

A gravação acompanha a Dona Maria desde a abertura até o cardápio fechado:

1. ela pede ajuda para montar o cardápio a partir da despensa;
2. o agente carrega os 37 itens, pesquisa quatro receitas com fonte e elimina a lasanha por falta de massa fresca/bechamel;
3. ela responde fogão de 4 bocas, forno, sem panela de pressão e sem massa fresca/bechamel;
4. o agente analisa o frango por porção, mostra a pimenta como única compra (R$ 0,40 no custo da porção; pacote de 50 g por R$ 8,00) e propõe os três preços;
5. ela escolhe a margem de 20% (R$ 9,16) e o resumo é gerado;
6. repete o processo com o escondidinho (CMV R$ 6,54, preço R$ 9,35) e atualiza o cardápio;
7. no fim, o cardápio de lançamento tem macarrão (R$ 7,59), escondidinho (R$ 9,35) e frango (R$ 9,16) por porção, todos na margem de 20%.

O vídeo também mostra a ferramenta corrigindo um arredondamento de centavo no modelo de resumo e a geração das versões por porção — a matemática é auditável, não confiada ao texto do modelo.

## Roteiro da demo (e o que foi gravado)

1. Abertura: a Dona Maria quer lançar o delivery e não sabe o que fazer com a despensa.
2. O agente carrega a despensa e apresenta 3–4 receitas pesquisadas.
3. Elicita fogão, forno, panela de pressão, habilidade de massa fresca/bechamel e tempo por cozinhada.
4. Mostra o match de uma receita: o que tem, o que falta, custo e orçamento de R$ 80.
5. Escolhe uma receita viável, calcula CMV e propõe os 3 preços; a Dona Maria escolhe.
6. Gera o resumo em `cardapio/` e pergunta sobre a próxima receita.

Use a lasanha para demonstrar o descarte por falta de massa fresca/bechamel: o agente não deve aceitar um prato que ela não consegue produzir.

**Nota de fluxo:** a gravação mostra a elicitação depois das receitas. Com o fluxo v1.4.0, o perfil de cozinha é perguntado na abertura e a busca filtra as receitas por equipamento/habilidade; a lasanha sai antes de ser apresentada. Re-gravar a demo quando possível.

## Estado da entrega

- Ferramenta validada nas 7 receitas (4 lote + 3 por porção), com CMV, orçamento e 3 cenários de preço.
- Demo gravada: `demo/demo.mp4` (5 min 35 s) + `demo/demo.cast`.
- Cardápio final gerado: `cardapio/cardapio-lancamento.md` com macarrão, escondidinho e frango por porção, na margem de 20%.
- `data/despensa_revisada.json` gerado das planilhas revisadas (37 itens) e `config.json` com orçamento/taxa; `lookup`/`buy` testados.
- Estoque mutável via `tools/despensa.py stock consume|restock|adjust|history` e perfil/orçamento via `cliente ...`; `data/estoque_movimentos.json` é o ledger e o estoque efetivo é base + movimentos. Testado em sandbox com consume/restock/adjust/item novo/ajuste negativo e falhas sem escrita.
- `ifood_faqs/` com 14 FAQs oficiais (clientes, parceiros e entregadores) e `tools/ifood_faq.py` testado (`list`, `search`, `show`, `--json`).
- `./setup.sh` recria `.venv` com Python 3.12.13 e instala as dependências; `.venv/` é local e pode ser apagado sem perder o projeto.

## Decisões de arquitetura (justificativa)

- **Skill em vez de prompt único:** o fluxo tem etapas condicionais (pesquisa → elicitação → match → preço → fechamento). Uma skill carrega o procedimento e as regras sem poluir o contexto de cada mensagem.
- **Ferramenta determinística para dinheiro:** CMV e preço envolvem divisões, conversões de embalagem e arredondamento. Deixar isso na LLM aumenta o risco de erro; a ferramenta gera a conta auditável.
- **Receitas em JSON:** tornam a pesquisa reproduzível e permitem ao agente criar/adaptar receitas no mesmo formato, com equipamentos e habilidades explícitos.
- **Estimativas separadas:** ingredientes fora da planilha não podem ser confundidos com custos reais; vêm com rótulo de estimativa de mercado.
- **JSON + config separados:** os dados de despensa ficam em JSON (fáceis de ler e auditar) e os parâmetros de negócio (orçamento, taxa) em `config.json`; a ferramenta é a única que faz contas. Assim trocar o orçamento não exige mexer no código nem nas planilhas.
- **Ledger de movimentos:** a base é um retrato inicial; `data/estoque_movimentos.json` guarda consumos/compras/ajustes. O estoque efetivo é calculado da base + ledger, então há auditoria e o modelo não precisa editar o arquivo para "usar" ingrediente.
- **Escrita via ferramenta:** `stock`/`cliente` validam e gravam atomicamente. Isso evita que a LLM escreva JSON parcial, perdenda movimentos ou misture base e ledger; o custo é uma camada extra de comando.
- **Hermes:** skills reutilizáveis, contexto de projeto, ferramentas de terminal/web e sessões persistentes são exatamente o necessário para esse acompanhamento conversacional.

## Limitações

- Preços de ingredientes ausentes são estimativas de mercado, não cotações reais; devem ser confirmados com a Dona Maria.
- A planilha não lista utensílios nem habilidades; esses dados só existem na conversa (ou em uma próxima versão do formulário).
- O estoque é compartilhado entre números nesta versão. O `--numero` registra a conversa no ledger, mas não cria um balanço físico separado por cliente/local.
- `data/despensa_revisada.json` é a base inicial. Se as planilhas mudarem, regenere o JSON e decida o que fazer com os movimentos antigos; não misture uma base nova com um ledger não reconciliado. Se um item novo da planilha entrar na base, ele pode conflitar com um item extra do ledger; a ferramenta recusa duplicata e pede reconciliação.
- O agente pode ter terminal/leitura de arquivos e, tecnicamente, abrir os JSON. A garantia é o fluxo por comando e o ledger; para bloqueio real, rode sem essas ferramentas ou com um serviço/separador de dados.
- A demo é uma conversa scriptada; o agente pode adaptar o fluxo se as respostas forem diferentes.
- As FAQs do iFood são um snapshot de 22/12/2026; a ferramenta não busca a internet ao vivo. Telas, prazos e valores podem mudar.