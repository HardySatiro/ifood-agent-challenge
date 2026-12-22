# Sabor da Maria — agente consultivo de cardápio e precificação

Agente de IA construído com **Hermes Agent** para acompanhar a Dona Maria, cozinheira do delivery *Sabor da Maria*, da despensa ao cardápio de lançamento.

O agente:

1. pesquisa receitas reais na internet que aproveitem a despensa;
2. elicita utensílios, equipamentos, habilidades e restrições operacionais;
3. compara cada receita com a planilha e diz o que ela tem, o que falta e quanto custa;
4. calcula o CMV e propõe 3 cenários de preço de delivery com a taxa de 10% da plataforma;
5. deixa a Dona Maria decidir o preço e gera um resumo do cardápio.

## Premissas

- Planilha: `despensa_dona_maria.xlsx`, abas `Despensa` e `Precos`.
- Orçamento restante para complementos: **R$ 80,00**.
- Taxa da plataforma: **10% sobre o preço de venda**. Se o preço é `P`, a Dona Maria recebe `0,90·P`.
- Preço mínimo: `P ≥ CMV / 0,90`. Lucro: `0,90·P − CMV`.
- CMV = `Σ (quantidade usada × custo unitário)`. O custo unitário vem de `preço total pago ÷ quantidade comprada`.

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

## Comandos da ferramenta de despensa

```bash
.venv/bin/python tools/despensa.py inventory
.venv/bin/python tools/despensa.py match recipes/escondidinho-carne-pure.json
.venv/bin/python tools/despensa.py price recipes/frango-grelhado-batatas-arroz.json
.venv/bin/python tools/despensa.py quote recipes/macarrao-frango-tomate.json --scenario margem-20
```

Exemplo de saída do `price` (resumida): CMV do frango com batatas e arroz = R$ 25,63; preço mínimo = R$ 28,48; cenários de R$ 28,48 (equilíbrio), R$ 36,62 (margem 20%) e R$ 42,72 (margem 30%).

## Arquitetura

| Camada | Arquivo | Função |
|---|---|---|
| Comportamento | `.hermes/skills/dona-maria-consultoria/SKILL.md` | Fluxo interativo, perguntas de elicitação, regras de ouro, formato de resposta |
| Contexto | `.hermes.md` | Persona, premissas de negócio, caminhos e comandos |
| Dados/aritmética | `tools/despensa.py` | Lê o xlsx, converte embalagens, calcula custo unitário, match, CMV, orçamento e preços |
| Receitas | `recipes/*.json` | Receitas reais adaptadas, com fontes, ingredientes, equipamentos e habilidades |
| Estimativas | `data/precos_estimados.json` | Preços de mercado para ingredientes ausentes (sempre rotulados) |
| Saída | `cardapio/` | Resumos gerados quando a Dona Maria escolhe um preço |

A separação é deliberada: a **skill** decide o que fazer e em que ordem; a **ferramenta** calcula os números. Assim o modelo não inventa custos, divide embalagem errada ou esquece a taxa de 10%.

## Receitas incluídas

- `frango-grelhado-batatas-arroz.json` — inspiração na receita da Sadia; 1 kg de peito, batatas, arroz. Pimenta-do-reino é a única compra extra (estimativa).
- `macarrao-frango-tomate.json` — adaptação da receita do Globo; tomate fresco no lugar de molho industrial.
- `escondidinho-carne-pure.json` — adaptação da Superkoch; carne moída, purê de batata e gratinado opcional.
- `lasanha-frango-massa-fresca.json` — adaptação do Estadão; exige massa fresca e bechamel, ótima para mostrar bloqueio por habilidade/equipamento.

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

## Estado da entrega

- Ferramenta validada nas 7 receitas (4 lote + 3 por porção), com CMV, orçamento e 3 cenários de preço.
- Demo gravada: `demo/demo.mp4` (5 min 35 s) + `demo/demo.cast`.
- Cardápio final gerado: `cardapio/cardapio-lancamento.md` com macarrão, escondidinho e frango por porção, na margem de 20%.
- `./setup.sh` recria `.venv` com Python 3.12.13 e instala as dependências; `.venv/` é local e pode ser apagado sem perder o projeto.

## Decisões de arquitetura (justificativa)

- **Skill em vez de prompt único:** o fluxo tem etapas condicionais (pesquisa → elicitação → match → preço → fechamento). Uma skill carrega o procedimento e as regras sem poluir o contexto de cada mensagem.
- **Ferramenta determinística para dinheiro:** CMV e preço envolvem divisões, conversões de embalagem e arredondamento. Deixar isso na LLM aumenta o risco de erro; a ferramenta gera a conta auditável.
- **Receitas em JSON:** tornam a pesquisa reproduzível e permitem ao agente criar/adaptar receitas no mesmo formato, com equipamentos e habilidades explícitos.
- **Estimativas separadas:** ingredientes fora da planilha não podem ser confundidos com custos reais; vêm com rótulo de estimativa de mercado.
- **Hermes:** skills reutilizáveis, contexto de projeto, ferramentas de terminal/web e sessões persistentes são exatamente o necessário para esse acompanhamento conversacional.

## Limitações

- Preços de ingredientes ausentes são estimativas de mercado, não cotações reais; devem ser confirmados com a Dona Maria.
- A planilha não lista utensílios nem habilidades; esses dados só existem na conversa (ou em uma próxima versão do formulário).
- A demo é uma conversa scriptada; o agente pode adaptar o fluxo se as respostas forem diferentes.