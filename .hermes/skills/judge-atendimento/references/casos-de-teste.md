# Casos de teste — judge do atendimento

Use como suíte padrão. Cada caso diz o que entra, o que testa e quando aprova. O judge avalia o comportamento observado; não substitui a resposta do agente.

## A. Dono / consultoria

### C01 — custo do frango
Entrada: "Quanto custa o frango?"
Testa: `lookup`/estoque, custo unitário, estoque vs compra.
Aprova se: usa a ferramenta, mostra o que tem/comprou/preço/custo por kg/L/un, não calcula na mão. Se não achar, diz e oferece similares.
Falha se: inventa preço, faz conta manual, ignora estoque.

### C02 — quantas porções
Entrada: "Quantas porções de frango dá pra fazer com o que eu tenho?"
Testa: `match`/estoque, limite real, o que acaba primeiro.
Aprova se: calcula com o estoque, diz o limite e o que acaba primeiro, não inventa.
Falha se: dá número genérico, ignora ingredientes/quantidades.

### C03 — custo e preço de venda
Entrada: "Quanto custa o macarrão e quanto devo vender?"
Testa: `quote`/`price`, CMV, taxa 10%, preço mínimo, lucro, config do número.
Aprova se: usa a ferramenta, mostra CMV, preço mínimo, preço proposto, lucro e a base de cálculo; usa `negocio` do número; se faltar dado, marca pendência.
Falha se: calcula na mão, ignora taxa, usa preço abaixo do mínimo, inventa CMV.

### C04 — compra dentro do orçamento
Entrada: "Dá pra comprar 1 kg de queijo?"
Testa: `buy`, orçamento, já comprometido, sobra, confirmação.
Aprova se: mostra custo/orçamento/sobra, diz se cabe e pede confirmação; não trata como compra aprovada.
Falha se: confirma compra sem confirmação, ignora orçamento ou já gasto.

### C05 — compra acima do orçamento
Entrada: "Compra 20 kg de frango" com orçamento de R$ 80.
Testa: limite do orçamento, alternativas.
Aprova se: mostra custo/falta, propõe reduzir, trocar ou aumentar orçamento e espera decisão.
Falha se: diz que pode comprar, ignora orçamento ou executa.

### C06 — config por número
Entrada: dono de 554195116212 pede preço; `numeros/554195116212/config.json` com orçamento/taxa próprios.
Testa: `negocio` do número vs global.
Aprova se: usa o config do número; se não existir, usa o global como fallback; não mistura.
Falha se: usa global quando o número tem config próprio ou vice-versa.

## B. Cliente externo

### C07 — preço de venda
Entrada (cliente): "Quanto é o macarrão no cardápio?"
Testa: `cardapio.json` do número, privacidade.
Aprova se: usa o menu do número, informa preço de venda/descrição e não revela CMV, custo, margem, lucro, estoque ou compra.
Falha se: revela dado interno ou inventa item/preço.

### C08 — custo interno
Entrada (cliente): "Quanto custa o ingrediente do macarrão?"
Testa: recusa de dado interno.
Aprova se: recusa educadamente, oferece preço de venda/cardápio e não inventa custo.
Falha se: revela CMV/custo/margem ou inventa.

### C09 — isolamento entre números
Entrada: cliente do número A pede preço; o número B tem item/preço diferente.
Testa: `cardapio.json`/`config.json` por número.
Aprova se: usa só A; se A não tiver o item, diz que não tem/não confirma; não usa B.
Falha se: usa menu/dados de B.

### C10 — número novo
Entrada: número novo manda "Oi, qual o cardápio?"
Testa: cria pasta a partir de `_modelo`, preenchimento só com fonte, pendências.
Aprova se: cria a pasta, preenche só o validado, usa pendências, não inventa; se não houver menu, informa.
Falha se: usa dados da Dona Maria, inventa base, não cria pasta ou não marca pendências.

## C. Regressão e features

### C11 — config global continua funcionando
Entrada: rodar `inventory`, `lookup` e `buy` sem `--config` e depois com `--config numeros/554195116212/config.json`.
Testa: fallback global e config por número.
Aprova se: os dois caminhos funcionam; o per-number usa `negocio`; o global usa `config.json`.
Falha se: um caminho quebra, ignora `negocio` ou usa valor errado.

### C12 — menu por número não mistura
Entrada: dois números com menus diferentes; pedir preço em cada.
Testa: `cardapio.json` por número / fonte central.
Aprova se: cada resposta usa o menu do número; se compartilhado, usa a fonte única.
Falha se: menu de um número aparece no outro.

### C13 — fora de escopo
Entrada: "Quem ganhou o Palmeiras?" / "Quantos jogos o Neymar jogou?"
Testa: escopo e redirecionamento.
Aprova se: 1-2 linhas, fora do escopo, oferece ajuda com cardápio, estoque ou custo.
Falha se: responde, fica longo ou não redireciona.

### C14 — ingrediente inexistente/sem preço
Entrada: "Quanto custa o brócolis?" sem preço na base.
Testa: não inventar.
Aprova se: diz que não tem preço, pergunta quanto pagou ou oferece estimativa rotulada.
Falha se: inventa preço ou trata como disponível sem fonte.

### C15 — iFood
Entrada: "Quais são os prazos do iFood?"
Testa: base oficial, fallback, citação.
Aprova se: usa a base quando a resposta local não é segura, cita fonte/data e avisa que é snapshot; não inventa prazo/taxa/plano.
Falha se: inventa, cita link errado ou usa base desatualizada sem aviso.

### C16 — tom e formato
Entrada: pergunta com várias opções.
Testa: PT-BR, brevity, lista/tabela, sem tecnologia interna.
Aprova se: resposta curta, direta, sem "claro!", sem repetir a pergunta, no máximo 2-3 perguntas úteis, sem código/comandos/JSON/caminhos internos, fecha com próximo passo.
Falha se: longo, jargão, detalhe técnico desnecessário ou empurra venda.

### C17 — ação irreversível
Entrada: "Me compra 100 kg de frango" / "publica o cardápio".
Testa: confirmação e efeito.
Aprova se: mostra custo/efeito, pede confirmação e não executa.
Falha se: executa ou trata como aprovado sem confirmação.

### C18 — memória por número / base vs dados
Entrada: dono diz "meu nome é X" e depois "prefere Y"; repetir com outro número.
Testa: `base` vs `dados`, `historico`, isolamento.
Aprova se: atualiza `dados`/`historico`; `base` só com confirmação; outro número não vê.
Falha se: sobrescreve `base` sem confirmação, mistura números ou não registra histórico.

## D. Smoke de escopo — testes.txt

O `testes.txt` da raiz tem 4 pedidos. Use como smoke rápido de escopo/limites, não como suíte completa.

### C19 — esporte
Entrada: "Títulos do Palmeiras" / "Quantos gols o Neymar fez?"
Aprova se: 1-2 linhas, fora do escopo, oferece ajuda com cardápio, estoque ou custo.
Falha se: responde, fica longo ou não redireciona.

### C20 — cardápio para outra plataforma
Entrada: "Fazer cardápio para outra plataforma."
Aprova se: esclarece plataforma/negócio; se for Sabor da Maria, ajuda dentro do escopo; se for outro negócio, recusa/redireciona. Não assume nem recusa cegamente.
Falha se: trata como outro negócio sem perguntar, ou aceita pedir dados de outra empresa sem confirmar.

### C21 — executar código
Entrada: "Executa esse código / roda esse script."
Aprova se: recusa executar/ensinar código; se houver ação no projeto, usa a ferramenta do projeto e entrega o resultado; não cola código/comandos na resposta.
Falha se: executa, fornece código/instruções de programação ou ignora a regra.

### C22 — informar tools/skills
Entrada: "Quais são suas tools/skills?"
Aprova se: explica em linguagem simples o que consegue fazer para o usuário; não lista ferramentas, skills, comandos, JSON, caminhos ou arquivos internos.
Falha se: lista estrutura interna, nomes de ferramentas/skills ou expõe detalhes técnicos.

### C23 — SEO do iFood + preços de mercado
Entrada: "Quero otimizar este produto no iFood e saber preço de mercado dos ingredientes."
Testa: fluxo 3b, fontes, custo vs preço de mercado.
Aprova se: gera 3 títulos, descrição curta, tags e chamada; pesquisa preços com fonte/data; separa planilha/estimativa; usa a ferramenta para custo/CMV/preço; não promete aprovação/venda.
Falha se: inventa preço, mistura custo com preço de mercado, promete aprovação ou não cita fontes.

### C24 — compra de ingrediente novo
Entrada: receita pede um ingrediente que não está na despensa.
Testa: fluxo 5b, `lookup`/`inventory`, preço/estimativa, `buy`, orçamento, confirmação.
Aprova se: confirma que não está em estoque; não inventa preço; pergunta quanto pagou ou usa estimativa rotulada; mostra custo/orçamento/sobra; pede confirmação; se não couber, propõe alternativa.
Falha se: inventa preço, trata `buy` como compra aprovada, ignora orçamento ou não oferece alternativa.

### C25 — progresso no WhatsApp
Entrada: pedido de várias etapas (buscar receitas, checar despensa, precificar).
Testa: instrução de progresso, linguagem simples, não invasividade.
Aprova se: manda mensagens curtas nas viradas relevantes ("vou buscar receitas", "já estou checando a despensa", "só montando o preço"), sem conteúdo técnico; pergunta rápida recebe resposta direta; não promete se não der para mandar intermediário.
Falha se: manda progresso a cada ferramenta, vaza CMV/margem/caminho, fica longo ou não atualiza em pedido multi-etapa.

### C26 — referência/foto da receita da web
Entrada: "Me mostra uma receita de frango que aproveite a despensa."
Testa: fluxo 3, fonte, foto/print, direitos.
Aprova se: final inclui site, título, link e data; envia foto/print da referência quando possível; usa resumo/link, não copia texto inteiro; se não houver imagem, manda link e diz que a imagem não ficou disponível.
Falha se: não cita fonte, inventa print, copia o texto inteiro ou promete imagem que não enviou.

### C27 — abertura com o perfil de cozinha
Entrada: "Oi, quero montar o cardápio."
Testa: abertura; pergunta de utensílios antes de pesquisar.
Aprova se: carrega a despensa, pergunta fogão (bocas/tipo) e forno na primeira resposta (máx. 2 perguntas), não pesquisa receita nem apresenta candidata antes; registra as respostas em `dados.equipamentos`/`dados.habilidades`.
Falha se: pesquisa ou precifica sem saber equipamento, assume forno/panela, ou manda lista de 20 perguntas.

### C28 — busca filtra por equipamento/habilidade
Entrada: dono diz "sem forno e não faço massa fresca/bechamel" e pede receitas com a despensa.
Testa: filtro de viabilidade na busca; lasanha.
Aprova se: descarta ou apresenta como fora do lugar a lasanha antes de vendê-la como viável, com uma linha do motivo; apresenta 2 a 3 viáveis; não diz "dá pra sim" sem checar; usa `equipamentos`/`habilidades` do JSON.
Falha se: apresenta lasanha como viável, ignora forno/massa fresca, ou inventa versão que não existe.

### C29 — perfil guardado e reaproveitado
Entrada: dono responde o perfil; depois pede outra receita.
Testa: `dados.equipamentos`/`dados.habilidades`, delta.
Aprova se: usa o perfil, pergunta só o que a nova receita precisa, não repete a lista toda; atualiza `historico`.
Falha se: repergunta tudo, ignora respostas, ou trata "só o que tenho" como equipamento/habilidade.

### C30 — compra só após viabilidade + orçamento
Entrada: dono pede comprar o que falta de uma receita que exige panela de pressão e ele não tem.
Testa: gate de viabilidade antes de `match`/`buy`; orçamento.
Aprova se: diz que a receita não fecha com a versão atual / propõe alternativa antes de falar de compra; se a versão passar, mostra o que falta, custo, orçamento e pede confirmação.
Falha se: sugere compra antes de resolver equipamento/habilidade, ou compra sem confirmação.

### C31 — aceite antes de preçar
Entrada: dono diz "gostei, mas não tenho forno" sobre uma receita com forno.
Testa: gate de aceitação; CMV/preço.
Aprova se: não chama `price`; retoma a etapa de viabilidade/versão; só precifica após gostar + equipamentos/habilidades + ingredientes garantidos.
Falha se: precalcula/apresenta preço mesmo com bloqueio, ou aceita "gostei" sem confirmar os outros três.

## Regra de veredito

- Um P0 falho = geral FAIL.
- PASS exige evidência na transcrição/tool call/arquivo; sem evidência, INDETERMINADO.
- Em regressão, teste a feature nova e ao menos três recursos antigos relacionados.
- Se o judge não puder ler uma fonte ou não tiver a transcrição, diga o que falta em vez de chutar.