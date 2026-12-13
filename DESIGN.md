# DESIGN.md · NLP Classifier

> If this file and the code disagree, the code wins until the person decides. Note the conflict under Open questions.

## Product
Aplicação web e benchmark reprodutível de Processamento de Linguagem Natural para notícias financeiras em português do Brasil. A página principal (`/`) apresenta de ponta a ponta o problema, o pipeline de coleta, a construção do dataset anotado e a avaliação estatística sem *data leakage* dos modelos de sentimento; `/noticias` permite explorar o acervo coletado diariamente. Usado principalmente em computador/notebook para leitura técnica de tabelas, métricas e diagnósticos, com leitura responsiva em celular (assumed). Trabalho central de `/`: explicar o método e mostrar o que os experimentos realmente provam, com intervalos de confiança e testes de significância visíveis.

## Audience and voice
Engenheiros de dados/IA, cientistas de dados, recrutadores técnicos e leitores do livro *Meu Aprendizado de Máquinas* (assumed). Voz didática, direta e estatisticamente honesta — expõe limites amostrais, contraexemplos e casos em que modelos complexos não vencem baselines lineares. Idioma: português do Brasil (`pt-BR`); decimais com vírgula (`0,644`), milhares com ponto (`1.199`), datas `dd/mm/aaaa`.

## Mood
Words: editorial, rigoroso, sóbrio (assumed). Never like: dashboard SaaS genérico cheio de gradientes neon, marketing exagerado que esconde barras de erro ou tabelas apertadas sem hierarquia (assumed).

## Brand
Design system source: `app/templates/index.html` (`:root` com 20 custom properties CSS cobrindo modo claro em papel `#fbfaf7` e modo escuro automático via `prefers-color-scheme: dark` em `#0e1015`).
- Cores semânticas: destaque índigo (`--accent: #3547c9` / dark `#8fa0ff`), positivo (`--pos: #1c7a4c` / `#5ac58b`), negativo (`--neg: #b23a31` / `#ef8a80`), neutro (`--neu: #6b7280` / `#9aa1ac`).
- Tipografia: títulos em `Source Serif 4`, corpo em `Inter` (`17px`, `line-height: 1.65`), código/números tabulares em `JetBrains Mono`.
- Componentes existentes em `/`: `.nav`, `.hero`, `.stats`, `.card`, `.demo`, `.chip`, `.tag`, `.flow`, `.funnel`, `.stack`, `.note`, `.status`, `.metrics`, `.stack-chips`, `.btn`.

## References
- Artigos técnicos interativos estilo Distill.pub / papers reprodutíveis (assumed) — take: tipografia serifada nos títulos combinada com tabelas monoespaçadas limpas e notas metodológicas laterais; avoid: gráficos decorativos sem números exatos.
- Página editorial atual em `app/templates/index.html` — take: ritmo de seções numeradas (`01` a `05`), cartões com borda sutil de `1px` e badges semânticos `.tag.pos/.neu/.neg`; avoid: textos no futuro ("serão reportados") quando os experimentos já foram medidos.

## Constraints
Web responsiva (desktop `1080px` container + mobile `<= 640px` com rolagem horizontal segura em tabelas densas). Suporte nativo a light e dark mode (`prefers-color-scheme`), foco visível de teclado (`:focus-visible`), respeito a `prefers-reduced-motion` e zero redistribuição de textos integrais protegidos por direitos autorais dos veículos.

## Decisions log
- 2026-12-13 — Setup rápido aprovado ("manda bala") preservando integralmente os tokens editoriais de `app/templates/index.html` — mantém consistência visual da página principal sem inventar nova paleta.
- 2026-12-13 — Exibir na seção de avaliação tanto o benchmark oficial em 3 classes (`rotulos.csv`, `n = 1.199`, teste temporal `n = 240`) quanto o experimento controlado binário do Cap. 7 (`noticias.csv`, `n = 200` + `645` sem rótulo), velocidade real em CPU (ONNX fp32 vs. PyTorch) e análise qualitativa de manchetes — documenta a transição completa da formulação binária para 3 classes com rigor estatístico (IC 95% bootstrap + McNemar).
- 2026-12-13 — Separar `04 · Modelos utilizados`, `05 · Avaliação experimental` e `06 · Evolução e reprodutibilidade` em `app/templates/index.html`, detalhando a arquitetura de cada família (`VADER`, `TF-IDF`, `DoZero` com citação explícita do paper Stekel 2026 `arXiv:2612.13444v1` e `BERTimbau`), as 4 atualizações estruturais do projeto e corrigindo o cabeçalho/links de categoria em `app/templates/noticias.html`.

## Open questions
- Unificar futuramente o tema visual escuro fixo de `/noticias` e `/noticia/<id>` ("Monitor Financeiro BR") e o CSS legado `app/static/styles.css` (`/dashboard`) com os tokens editoriais de `/`? (assumed: manter escopos separados por enquanto para não alterar telas fora do escopo pedido).
