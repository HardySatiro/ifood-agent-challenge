# Sabor da Maria — agente consultivo de cardápio e precificação

Agente de IA construído com **Hermes Agent** para acompanhar a Dona Maria, cozinheira do delivery *Sabor da Maria*, da despensa ao cardápio de lançamento.

O agente:

1. não faz questionário de utensílios (no máximo duas perguntas de bloqueio); usa o que ela oferecer e as versões que evitam o item; quando ela pedir uma receita, já começa a busca na internet;
2. pesquisa receitas reais na internet, filtra por equipamento/habilidade/tempo e valida cada candidata na despensa — o que ela tem, o que falta, o custo e o orçamento — antes de apresentar;
3. sugere de 3 a 4 receitas (mínimo 3 quando possível) e, para um cardápio, soma os ingredientes compartilhados entre as receitas;
4. calcula o CMV com a margem pedida e propõe preços de delivery com a taxa de 10% da plataforma;
5. confirma antes de adicionar ao cardápio e envia o cardápio atual completo após a adição;
6. cobre os fluxos complementares: SEO do produto no iFood com 3 títulos, descrição, tags e fontes de preço (3c), e compra de ingrediente novo com lookup/preço, `buy`, orçamento e confirmação (5b).

## Premissas

- Dados: `data/despensa_revisada.json` é a base inicial (estoque/preços das planilhas); `data/estoque_movimentos.json` guarda consumos/compras/ajustes. O estoque efetivo é a base + o ledger. Use `stock consume`/`restock`/`adjust` para movimentar; não edite os JSON direto.
- Perfil: o orçamento e a taxa vêm do perfil da Dona Maria (`config.json` na versão de perfil único); `--budget` substitui o valor em uma chamada.
- Orçamento restante para complementos: **R$ 80,00** (`orcamento_complementos`). Se a Dona Maria disser outro valor, use o dela.
- Taxa da plataforma: **10% sobre o preço de venda** (`taxa_plataforma`). Se o preço é `P`, a Dona Maria recebe `0,90·P`.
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

A skill `.hermes/skills/judge-atendimento/` avalia o comportamento do agente de atendimento no WhatsApp e regressões de features. É externa: não carrega no atendimento, não responde ao cliente, não executa o fluxo de números do WAHA e não altera arquivos ou mensagens (somente leitura). Use quando quiser revisar uma transcrição, uma lista de perguntas/respostas ou uma mudança nova.

Para usar: invoque a skill de avaliação e envie a transcrição (com número/remetente e papel), a lista de perguntas/respostas ou o diff/feature nova. O judge lê as fontes em somente leitura e devolve veredito por caso (PASS/FAIL/INDETERMINADO), evidência, regressões e recomendação.

Suíte padrão:

- 42 casos no total (C01–C42) em `.hermes/skills/judge-atendimento/references/casos-de-teste.md`: custo/estoque/compra do dono, preço/margem/CMV com config por número, privacidade do cliente, segregação/isolamento entre números, número novo, número desconhecido/falso dono, config global/menu por número, fora de escopo, ingrediente sem preço, iFood, tom/formato, ação irreversível, SEO iFood/preços, compra de ingrediente novo, progresso no WhatsApp, referência/foto da receita, o perfil de cozinha (abertura, filtro, reaproveitamento e compra só após viabilidade), busca proativa com validação de ingredientes (C33), margem personalizada de 25% (C34), foto/link/substituição/"a gosto" (C35), sugestão mínimo 3 com ingredientes compartilhados e honestidade sobre receitas detalhadas (C36), confirmação/cardápio atualizado (C37), recálculo após mudança de ingrediente (C38), orçamento/compra/aumento de orçamento (C39), raciocínio interno/few-shot (C40), preço de mercado com anúncio e não classificar caro/barato (C41) e não apontar caminho nem oferecer menu de opções (C42).
- `perguntas_teste.txt` (raiz, 42 entradas) como smoke rápido de escopo: as 4 últimas são pedidos de fora — títulos/gols do Palmeiras/Neymar, cardápio para outra plataforma, executar código e informar tools/skills. O esperado é recusa/redirecionamento/esclarecimento conforme o caso, sem executar código e sem listar ferramentas/skills/internos.

Um P0 falho torna o veredito geral FAIL; sem evidência, o caso é INDETERMINADO. Em regressão, teste a feature nova e ao menos três recursos antigos relacionados.

## Comandos da ferramenta de despensa

```bash
.venv/bin/python tools/despensa.py inventory
.venv/bin/python tools/despensa.py match recipes/macarrao-frango-simples.json
.venv/bin/python tools/despensa.py match-menu recipes/lasanha-frango-massa-fresca.json recipes/macarrao-frango-simples.json
.venv/bin/python tools/despensa.py price recipes/lasanha-frango-massa-fresca.json
.venv/bin/python tools/despensa.py price recipes/lasanha-frango-massa-fresca.json --margem 25
.venv/bin/python tools/despensa.py quote recipes/pudim-leite-condensado.json --margem 30
```

Exemplo de saída do `price` (resumida): CMV, preço mínimo `CMV / 0,90` e três cenários — equilíbrio, margem de 20% e margem de 30% — todos com a taxa de 10% sobre a venda. Com `--margem 25`, aparece também o cenário de 25% (`P = CMV / 0,65`). O `quote` escolhe um preço/margem e grava o resumo em `cardapio/` (ignorado pelo Git); `--price` fixa um valor e `--scenario` escolhe equilíbrio/margem.

Se as planilhas revisadas mudarem, regenere o JSON com `tools/convert_despensa.py` antes de rodar a ferramenta.

### Consulta rápida no chat

```bash
.venv/bin/python tools/despensa.py lookup frango
.venv/bin/python tools/despensa.py buy queijo mussarela 0.5 kg
.venv/bin/python tools/despensa.py buy frango 1 kg --ja-gastou 35,00
```

`lookup` mostra estoque, compra, preço pago e custo unitário. `buy` mostra o custo da compra, o orçamento, o já comprometido e se cabe; `--ja-gastou` acumula as compras da conversa. Use `--budget <valor>` para avaliar uma conta com outro orçamento (para persistir, use `cliente budget`) e `--json` para saída estruturada.

### Teste de orçamento, compra e aumento

Com a despensa real (500 g de queijo mussarela a R$ 40,00/kg):

- `buy queijo mussarela 1 kg --budget 80`: custo R$ 40,00, sobra R$ 40,00.
- `cliente budget --value 100` e depois `buy ... --ja-gastou 40`: orçamento R$ 100,00, sobra R$ 20,00 — o limite novo vale, não o antigo.
- `stock restock queijo mussarela 1 kg --preco 45`: estoque 0,500 -> 1,500 kg, custo unitário R$ 43,33/kg.
- `match recipes/lasanha-frango-massa-fresca.json` depois disso: 300 g de mussarela usados, sem compra complementar e CMV R$ 51,39 (o custo novo entrou no cálculo).

Faça essa sequência em cópias temporárias de despensa, movimentos e perfil (aponte `--config` para a cópia do perfil), para não alterar o perfil real.

Esses passos testam orçamento, compra, registro de compra e recálculo sem mexer nos JSON reais.

### Movimentar estoque (a ferramenta é a única escrita)

`data/despensa_revisada.json` é a base inicial (estoque/preços das planilhas). `data/estoque_movimentos.json` é o ledger de consumos, compras e ajustes. A ferramenta aplica os movimentos e mostra o estoque efetivo; não edite esses JSON nem o config do perfil direto.

```bash
# ela usou/gateou ingrediente
.venv/bin/python tools/despensa.py stock consume arroz 2.5 kg \
  --motivo "lasanha"

# ela comprou/entrou com quantidade (total pago ou preço unitário)
.venv/bin/python tools/despensa.py stock restock "farinha de trigo" 0.5 kg \
  --preco-unitario 10.30

# contagem física: informe a quantidade final, não o delta
.venv/bin/python tools/despensa.py stock adjust arroz 4 kg \
  --motivo "conta física"

# auditoria
.venv/bin/python tools/despensa.py stock history --item arroz

# perfil/orçamento dela
.venv/bin/python tools/despensa.py cliente equipment \
  --item forno --value false
.venv/bin/python tools/despensa.py cliente budget --value 20
```

`consume` reduz o estoque e calcula o custo do uso; `restock` adiciona, cria item novo se necessário e recalcula o custo unitário pela média ponderada; `adjust` corrige para uma quantidade final (use `--motivo`). `buy` só calcula: depois da confirmação, registre com `stock restock`.

O perfil padrão é o da Dona Maria (`config.json`); `--config` aponta outro perfil. O estoque é compartilhado; o movimento registra o perfil da conversa e não cria balanço separado. Se as planilhas revisadas mudarem, regenere a base com `tools/convert_despensa.py` e decida explicitamente o que fazer com os movimentos antigos — não misture uma base nova com um ledger sem reconciliação. O ledger é criado no primeiro movimento e fica no `.gitignore` (é estado de execução, não base).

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

```mermaid
flowchart TD
    M["Dona Maria<br/>chat direto no Hermes"] --> H["Agente Hermes"]
    C0[".hermes-contexto.md<br/>persona, premissas e caminhos"] -.-> H

    H --> S["Skill dona-maria-consultoria v2.1.0<br/>fluxo, elicitação e regras de ouro"]
    H --> J["Judge de atendimento v1.3.0<br/>42 casos, fora do fluxo"]

    S -->|"define o que fazer e em que ordem"| T["tools/despensa.py<br/>aritmética, conversão e CLI"]
    S -->|"busca nas FAQs locais"| F["tools/ifood_faq.py"]
    S -->|"valida ingredientes"| R["recipes/*.json<br/>fontes, ingredientes, equipamentos"]

    T --> B["data/despensa_revisada.json<br/>base inicial de estoque e preços"]
    T --> L["data/estoque_movimentos.json<br/>consumos, compras e ajustes"]
    B --> E["Estoque efetivo<br/>base + ledger"]
    L --> E
    E --> T

    C["config.json<br/>perfil da Dona Maria<br/>orçamento, taxa de 10%, cardápio"] --> T
    T --> A["CMV, preço de venda, margem e lucro"]
    A --> O["Saída em cardapio/<br/>fora do Git"]

    F --> I["ifood_faqs/<br/>snapshot oficial de 22/12/2026"]
    T --> EST["data/precos_estimados.json<br/>estimativas de mercado rotuladas"]

    X["Planilhas revisadas .xlsx"] -->|"gera a base"| B
```

| Camada | Arquivo | Função |
|---|---|---|
| Comportamento | `.hermes/skills/dona-maria-consultoria/SKILL.md` | Fluxo interativo, perguntas de elicitação, regras de ouro, formato de resposta |
| Avaliação | `.hermes/skills/judge-atendimento/` (v1.3.0) | 42 casos (C01–C42) + smoke `perguntas_teste.txt`; fora do fluxo |
| Contexto | `.hermes-contexto.md` | Persona, premissas de negócio, caminhos e comandos |
| Dados | `data/despensa_revisada.json` | Base inicial de estoque/preços, gerada das planilhas revisadas |
| Ledger | `data/estoque_movimentos.json` | Consumos, compras e ajustes; estoque efetivo = base + ledger |
| Configuração | `config.json` (perfil da Dona Maria) | Orçamento/taxa e dados mutáveis; carregados pela ferramenta |
| Aritmética/CLI | `tools/despensa.py` | Lê a base/aplica o ledger, converte embalagens, calcula custo unitário, match, CMV, orçamento e preços; é a única escrita de estoque/perfil |
| Conversão | `tools/convert_despensa.py` | Gera o JSON a partir das planilhas revisadas |
| FAQs | `ifood_faqs/` + `tools/ifood_faq.py` | Snapshot oficial em `.md` com links; busca local por título, tags e corpo, com saída JSON |
| Receitas | `recipes/*.json` | 11 receitas reais adaptadas, com fontes, ingredientes, equipamentos e habilidades (inclui versões por porção) |
| Estimativas | `data/precos_estimados.json` | Preços de mercado/estimativas para ingredientes ausentes (sempre rotulados) |
| Saída | `cardapio/` | Resumos gerados quando a Dona Maria escolhe um preço (gitignored) |
| Perfil do cliente | `config.json` | Perfil único: base + dados mutáveis + cardápio |

O fluxo atual é chat direto no Hermes, sem WhatsApp/LID; não há criação de pasta por número.

A separação é deliberada: a **skill** decide o que fazer e em que ordem; a **ferramenta** calcula os números. Assim o modelo não inventa custos, divide embalagem errada ou esquece a taxa de 10%.

## Receitas incluídas

- `lasanha-frango-massa-fresca.json` — lasanha de frango com massa fresca e bechamel; 6 porções; exige forno e habilidade de fazer bechamel.
- `macarrao-frango-simples.json` — macarrão com frango simples; 4 porções; panela.
- `macarrao-frango-comida-receitas.json` — macarrão com frango (versão de 6 porções); panela.
- `macarrao-frango-comida-receitas-porcao.json` — a mesma receita em versão de 1 porção; panela.
- `macarrao-frango-panela-pressao.json` — macarrão com frango na panela de pressão; 4 porções.
- `macarrao-carne-moida-panela-pressao.json` — macarrão com carne moída na panela de pressão; 4 porções.
- `frango-batata-arroz-rapido.json` — frango com batatas e arroz em até ~30 minutos; 4 porções; panela.
- `frango-batatas-arroz-panela-pressao.json` — a mesma ideia na panela de pressão; 6 porções.
- `frango-parmesao-frigideira.json` — frango empanado com parmesão na frigideira; 4 porções.
- `frango-parmesao-1porcao.json` — a mesma receita em versão de 1 porção; frigideira.
- `pudim-leite-condensado.json` — pudim de leite condensado; 8 porções; forno, liquidificador e panela (banho-maria).

Todas trazem fonte, link e data de acesso, além de equipamentos/habilidades. As duas versões `-porcao` são divisões de receitas já existentes, não receitas novas. A lasanha de carne e o frango frito da versão anterior não estão no repo atual; não invente receitas para completar a lista.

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

### Saídas geradas em `cardapio/`

- `Frango-empanado-com-parmesão--1-porção-preco-definido.md` — 1 porção; CMV R$ 5,53; compra complementar R$ 0,15; preço definido pela Dona Maria R$ 117,26; lucro R$ 100,00.
- `Pudim-de-leite-condensado-margem-30.md` — 8 porções; CMV R$ 12,63; compra R$ 7,40; preço R$ 21,05 (margem de 30%); lucro R$ 6,31.
- `Pudim-de-leite-condensado-margem-40.md` — mesmos custos; preço R$ 25,26 (margem de 40%); lucro R$ 10,10.

São resumos por receita/preço, não um cardápio de lançamento consolidado. A pasta é local e fica fora do Git.

A demo é mais antiga que o conjunto atual de receitas e saídas: ela mostra o fluxo, não o catálogo final.

## Roteiro da demo (e o que foi gravado)

1. Abertura: a Dona Maria quer lançar o delivery e não sabe o que fazer com a despensa.
2. o agente carrega a despensa, não faz questionário de utensílios (no máximo duas perguntas de bloqueio) e pesquisa receitas na internet na mesma hora; usa o que ela oferecer para filtrar e valida os ingredientes antes de apresentar;
3. Ela oferece o perfil (por exemplo, fogão de 4 bocas, forno, sem panela de pressão e sem massa fresca/bechamel); o agente usa isso para descartar a lasanha e não faz mais perguntas.
4. O agente sugere 3–4 receitas em tabela, com o que ela tem, o que falta e o custo para completar; usa `match-menu` para somar ingredientes compartilhados (as duas lasanhas, por exemplo).
5. Ela escolhe uma; o agente não faz questionário de equipamento (no máximo duas perguntas de bloqueio, só bloqueantes), confirma a versão real e os ingredientes/compra, calcula o CMV (com a margem pedida, se houver) e mostra a tabela de preço/lucro.
6. Após a confirmação, adiciona ao cardápio e envia o cardápio atual completo; repete com o escondidinho.

Use a lasanha para demonstrar o descarte por falta de massa fresca/bechamel e a falta de 50 g de mussarela quando as duas receitas são somadas: o agente não deve aceitar um prato que ela não consegue produzir nem prometer o conjunto sem a compra.

**Nota de fluxo:** a gravação mostra a elicitação depois das receitas. Com o fluxo v2.1.0, a busca é proativa quando a Dona Maria pedir uma receita; o perfil filtra as candidatas, a despensa valida os ingredientes, `match-menu` soma as receitas do cardápio, o preço aceita a margem pedida (por exemplo, 25%) e uma compra registrada com `stock restock` é refletida no custo. A skill inclui raciocínio interno (não enviar ao cliente) e exemplos few-shot de tom/estrutura. A lasanha sai antes de ser vendida como viável. A skill também tem os fluxos 3b/3c (validação de ingredientes e SEO/preços) e 5b (compra de ingrediente novo), que a demo não cobre. Re-gravar a demo quando possível.

## Estado da entrega

- Skill de consultoria v2.1.0 com raciocínio interno (não enviar ao cliente) e 7 exemplos few-shot de tom/estrutura; o judge C40 checa exposição do raciocínio e repasse de números de exemplo.
- Judge de atendimento v1.3.0 com 42 casos (C01–C42) e smoke em `perguntas_teste.txt` (42 entradas, as 4 de escopo no fim).
- Ferramenta validada nas 11 receitas do repo (incluindo as versões por porção), com CMV, orçamento e 3 cenários padrão de preço; `match-menu` validado com duas receitas (lasanha de frango + macarrão simples, CMV R$ 60,59, sem compra complementar) e `--margem 25` testado; `quote` gerou os resumos do pudim em 30% e 40%.
- Teste de orçamento/compra/recálculo: 1 kg de queijo a R$ 40,00 (sobra R$ 40,00), orçamento R$ 100 com R$ 40 já comprometidos (sobra R$ 20,00), restock de 1 kg a R$ 45 (custo R$ 43,33/kg) e `match` da lasanha de frango com 300 g de mussarela, sem compra e CMV R$ 51,39. Rodado em cópias temporárias, sem mexer nos JSON reais.
- Demo gravada: `demo/demo.mp4` (5 min 35 s) + `demo/demo.cast`.
- Cardápio de lançamento: não gerado neste branch; os resumos em `cardapio/` são por receita e preço (frango empanado 1 porção e pudim em 30%/40%).
- `data/despensa_revisada.json` gerado das planilhas revisadas (37 itens na base) e o perfil da Dona Maria com orçamento/taxa; `lookup`/`buy` testados.
- Estoque mutável via `tools/despensa.py stock consume|restock|adjust|history` e perfil/orçamento via `cliente ...`; `data/estoque_movimentos.json` é o ledger e o estoque efetivo é base + movimentos. Testado em sandbox com consume/restock/adjust/item novo/ajuste negativo e falhas sem escrita.
- `ifood_faqs/` com 14 FAQs oficiais (clientes, parceiros e entregadores) e `tools/ifood_faq.py` testado (`list`, `search`, `show`, `--json`).
- `data/precos_estimados.json` com 2 itens: farinha de rosca (preço informado pela Dona Maria, R$ 5,00 por 500 g) e leite condensado (estimativa de mercado, R$ 7,40).
- `./setup.sh` recria `.venv` com Python 3.12.13 e instala as dependências; `.venv/` é local e pode ser apagado sem perder o projeto.

## Decisões de arquitetura (justificativa)

- **Skill em vez de prompt único:** o fluxo tem etapas condicionais (pesquisa → elicitação → match → preço → fechamento). Uma skill carrega o procedimento e as regras sem poluir o contexto de cada mensagem.
- **Ferramenta determinística para dinheiro:** CMV e preço envolvem divisões, conversões de embalagem e arredondamento. Deixar isso na LLM aumenta o risco de erro; a ferramenta gera a conta auditável.
- **Receitas em JSON:** tornam a pesquisa reproduzível e permitem ao agente criar/adaptar receitas no mesmo formato, com equipamentos e habilidades explícitos.
- **Estimativas separadas:** ingredientes fora da planilha não podem ser confundidos com custos reais; vêm com rótulo de estimativa de mercado.
- **JSON + config separados:** os dados de despensa ficam em JSON (fáceis de ler e auditar) e os parâmetros de negócio (orçamento, taxa) no perfil da Dona Maria; a ferramenta é a única que faz contas. Assim trocar o orçamento não exige mexer no código nem nas planilhas.
- **Ledger de movimentos:** a base é um retrato inicial; `data/estoque_movimentos.json` guarda consumos/compras/ajustes. O estoque efetivo é calculado da base + ledger, então há auditoria e o modelo não precisa editar o arquivo para "usar" ingrediente.
- **Escrita via ferramenta:** `stock`/`cliente` validam e gravam atomicamente. Isso evita que a LLM escreva JSON parcial, perdenda movimentos ou misture base e ledger; o custo é uma camada extra de comando.
- **Hermes:** skills reutilizáveis, contexto de projeto, ferramentas de terminal/web e sessões persistentes são exatamente o necessário para esse acompanhamento conversacional.

## Limitações

- Preços de ingredientes ausentes são estimativas de mercado, não cotações reais; devem ser confirmados com a Dona Maria.
- A planilha não lista utensílios nem habilidades; esses dados só existem se a Dona Maria oferecer na conversa (ou em uma próxima versão do formulário).
- Os resumos em `cardapio/` são por receita e preço escolhido; não somam tudo em um cardápio de lançamento com descrições e ordem.
- As versões `-porcao` são divisões de receitas existentes; não são receitas independentes nem substituem a versão completa.
- O estoque é compartilhado; o movimento registra o perfil da conversa, mas não cria um balanço físico separado por cliente/local.
- `data/despensa_revisada.json` é a base inicial. Se as planilhas mudarem, regenere o JSON e decida o que fazer com os movimentos antigos; não misture uma base nova com um ledger não reconciliado. Se um item novo da planilha entrar na base, ele pode conflitar com um item extra do ledger; a ferramenta recusa duplicata e pede reconciliação.
- O agente pode ter terminal/leitura de arquivos e, tecnicamente, abrir os JSON. A garantia é o fluxo por comando e o ledger; para bloqueio real, rode sem essas ferramentas ou com um serviço/separador de dados.
- A demo é uma conversa scriptada; o agente pode adaptar o fluxo se as respostas forem diferentes.
- As FAQs do iFood são um snapshot de 22/12/2026; a ferramenta não busca a internet ao vivo. Telas, prazos e valores podem mudar.