# NLP Classifier

![Tela inicial do NLP Classifier](print.png)

Aplicação web e pipeline de NLP para coletar notícias financeiras em português, construir um dataset anotado com divisão temporal e avaliar modelos de análise de sentimento.

## Como rodar

Pré-requisitos: Python 3.10+.

```bash
git clone https://github.com/ronaldandrade/noticias.git
cd noticias
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m nltk.downloader stopwords punkt punkt_tab
```

Para executar a aplicação web localmente com um banco SQLite vazio (criado em `instance/noticias.db`, ignorado pelo Git):

```bash
python -c "from app import create_app, db; app = create_app(); app.app_context().push(); db.create_all()"
python run.py
```

Depois de subir, `flask --app run pipeline tudo` coleta as notícias e calcula os scores.

A aplicação sobe em `http://127.0.0.1:5000` (página do projeto em `/`, listagem de notícias em `/noticias`, dashboard de trigramas em `/dashboard` e API em `/api/v1/noticias`).

Se quiser conectar a um banco PostgreSQL (por exemplo, Supabase ou Render), copie `.env.example` para `.env`, preencha `DATABASE_URL` e rode as migrações (as migrações foram escritas para PostgreSQL; em SQLite use o `db.create_all()` acima):

```bash
cp .env.example .env
flask --app run db upgrade
```

Comandos operacionais do pipeline via Flask CLI (se tiver `.env` apontando para PostgreSQL e quiser usar o SQLite local, prefixe com `DATABASE_URL=sqlite:///noticias.db`):

```bash
flask --app run pipeline status       # contagens do banco
flask --app run pipeline scraper      # coleta novas notícias
flask --app run pipeline scoring      # calcula scores pendentes
flask --app run pipeline categorias   # categoriza notícias sem categoria
flask --app run pipeline tudo         # executa scraper + scoring
```

Para instalar o pacote `noticias_nlp` com dependências de desenvolvimento e rodar os testes unitários:

```bash
pip install -e ".[dev]"
pytest
```

Para instalar também os backends de embeddings ONNX (`DoZero-Embed-PT`) e PyTorch/Transformers (`BERTimbau`) e reexecutar o benchmark estatístico sem *data leakage* (gera `data/benchmarks/avaliacao_modelos.json`, lido automaticamente pela página `/`):

```bash
pip install -e ".[dev,ml,onnx]"
python scripts/run_benchmark.py --suite all
```

Para exportar o banco bruto (requer `DATABASE_URL` configurada) e gerar a amostra estratificada para anotação:

```bash
python scripts/export_raw_data.py
python scripts/build_annotation_sample.py --n 1000 --seed 42
```

## Estrutura

```text
noticias/
├── app/
│   ├── __init__.py                     # Factory Flask, SQLAlchemy, Migrate, blueprints e CLI
│   ├── routes.py                       # Páginas web (/, /noticias, /noticia/<id>, /dashboard) e /admin
│   ├── repository.py                   # Consultas paginadas e filtros por data, período, categoria e texto
│   ├── models.py                       # Modelo ORM da tabela Noticia
│   ├── scraper.py                      # Coleta paralela (RSS e HTML) com deduplicação por URL
│   ├── cli.py                          # Grupo de comandos `flask pipeline`
│   ├── decorators.py                   # Autenticação via cabeçalho X-Cron-Secret
│   ├── classifier.py                   # Baseline TF-IDF + SVM linear do livro (script avulso, fora do deploy)
│   ├── api/
│   │   └── routes.py                   # API REST pública (/api/v1/health e /api/v1/noticias)
│   ├── services/
│   │   ├── projeto_service.py          # Estatísticas do corpus e do dataset exibidas na home
│   │   ├── sentimento_service.py       # Score de sentimento local (VADER + léxico financeiro PT)
│   │   ├── ner_service.py              # Categorização temática por palavras-chave
│   │   └── resume_text_service.py      # Resumo extrativo de 2 frases via NLTK
│   ├── templates/                      # Templates HTML (index, noticias, noticia, dashboard)
│   └── static/                         # Arquivos estáticos (CSS)
├── src/noticias_nlp/
│   ├── data/
│   │   ├── export.py                   # Exportação segura da tabela Noticia para Parquet e CSV.gz
│   │   └── cleaning.py                 # Filtros de encoding (UOL/mojibake), idioma inglês e tamanho mínimo
│   ├── features/
│   │   ├── text.py                     # Limpeza HTML, modos titulo/titulo_lead e splits sem data leakage
│   │   └── dozero.py                   # Encoder ONNX fp32 (mean pooling mascarado + norma L2) do DoZero
│   ├── models/
│   │   ├── baselines.py                # VADER + léxico, TF-IDF + SVM/LogReg e LogRegCV sobre embeddings
│   │   └── bertimbau.py                # Fine-tuning do BERTimbau (camadas 6–11, perda balanceada)
│   └── evaluation/
│       └── metrics.py                  # F1 macro, matriz de confusão, bootstrap IC 95% e teste de McNemar
├── scripts/
│   ├── export_raw_data.py              # CLI de extração da base relacional para data/raw/
│   ├── build_annotation_sample.py      # Limpeza, deduplicação e sorteio estratificado por fonte x mês
│   └── run_benchmark.py                # Benchmark reprodutível (3 classes rotulos.csv e binário Cap. 7)
├── data/
│   ├── labels/rotulos.csv              # Dataset anotado (1.199 títulos, 3 classes e split temporal)
│   ├── benchmarks/
│   │   └── avaliacao_modelos.json      # Métricas consolidadas, ICs bootstrap, McNemar e latência em CPU
│   ├── raw/                            # Exportações brutas locais (ignoradas no Git)
│   ├── processed/                      # Datasets processados locais (ignorados no Git)
│   └── annotations/                    # Arquivos intermediários de anotação (ignorados no Git)
├── docs/
│   └── guia_anotacao.md                # Critérios de rotulação, composição do dataset e limitações
├── tests/
│   ├── test_cleaning.py                # Testes de detecção de encoding, idioma e filtragem
│   ├── test_export.py                  # Testes de extração de fonte por URL
│   ├── test_evaluation_and_features.py # Testes de splits temporais, pooling DoZero, bootstrap e McNemar
│   └── test_web_and_service.py         # Testes de formatação PT-BR e carregamento de métricas da home
├── DESIGN.md                           # Brief visual e registro de decisões de interface da aplicação
├── notebooks/
│   └── classificador_finbert.ipynb     # Estudos com FinBERT
├── migrations/                         # Migrações Alembic do banco de dados (PostgreSQL)
├── .github/workflows/scraper.yml       # Agendamento diário da coleta no Render (9h, 15h e 21h UTC)
├── config.py                           # Configuração da aplicação via variáveis de ambiente
├── run.py                              # Ponto de entrada local da aplicação Flask
├── gunicorn.conf.py                    # Configuração do servidor WSGI em produção
├── Procfile                            # Comando de inicialização com migração no deploy
├── render.yaml                         # Definição do serviço web no Render
├── pyproject.toml                      # Metadados do pacote noticias-nlp, pytest, ruff e mypy
└── requirements.txt                    # Dependências da aplicação web
```

## Como funciona

### 1. Coleta, processamento e persistência (`app/scraper.py` e `app/services/`)

A função `buscar_noticias()` percorre 16 fontes configuradas em `FONTES_HTML` (feeds RSS e páginas HTML de InfoMoney, Suno, G1, Exame, UOL e Livecoins) usando `ThreadPoolExecutor` com 4 workers e timeout de 8 segundos por requisição.

- **Decodificação**: `_decodificar()` tenta UTF-8 estrito e, em caso de erro, usa o `charset` do cabeçalho HTTP (caso do feed da UOL em ISO-8859-1) ou `cp1252` como último recurso.
- **Deduplicação**: URLs já presentes na coleta atual ou na tabela `Noticia` (restrição `unique=True` em `url`) são ignoradas.
- **Enriquecimento por notícia**:
  - `ner_service.categorizar_noticia()` classifica o item em 9 categorias temáticas (`mercado_financeiro`, `política`, `economia_geral`, `internacional`, `tecnologia`, `agronegócio`, `energia`, `saúde`, `entretenimento`) ou `geral`, atribuindo peso 2 para ocorrências no título e peso 1 nos primeiros 400 caracteres do conteúdo.
  - `sentimento_service.calcular_score()` gera um score contínuo entre `-1.0` e `+1.0` combinando `vaderSentiment` (peso 0,6) com um dicionário financeiro em português de pesos manuais entre `-3.5` e `+2.5` (peso 0,4).
  - `resume_text_service.resumir_texto()` seleciona as 2 frases com maior soma de frequência de palavras não-stopwords usando `nltk`.

### 2. Interface web, API e agendamento (`app/routes.py` e `app/api/routes.py`)

- `/`: renderiza a apresentação do projeto com números carregados ao vivo do banco e estatísticas lidas de `data/labels/rotulos.csv` por `projeto_service.py`.
- `/noticias` e `/noticia/<id>`: exibe estatísticas gerais de sentimento, destaques por categoria e listagem paginada com filtros por data, período (`semana`/`mes`), categoria e termos de busca (`repository.filtrar_noticias()`).
- `/dashboard`: tokeniza os títulos filtrados, remove stopwords e palavras com até 3 letras e mostra os 5 trigramas mais frequentes.
- `/api/v1/health` e `/api/v1/noticias`: endpoints JSON públicos com suporte a `page`, `per_page`, `categoria`, `data_inicio`, `data_fim`, `score_min` e `score_max`.
- `/admin/cron/atualizar`, `/admin/scores` e `/admin/status`: rotas operacionais protegidas pelo decorator `require_cron_secret` (comparação em tempo constante com `X-Cron-Secret`). O workflow `.github/workflows/scraper.yml` chama `/admin/cron/atualizar` às 9h, 15h e 21h UTC.

### 3. Limpeza e construção do dataset (`src/noticias_nlp/` e `data/labels/rotulos.csv`)

O pacote `noticias_nlp` separa o pipeline de ciência de dados da aplicação web:

- `export.py` lê a tabela `Noticia` em lotes, extrai o domínio simplificado da fonte a partir da URL e gera `data/raw/noticias_raw.parquet` e `noticias_raw.csv.gz` com métricas de pré-auditoria (caractere `\ufffd`, mojibake, duplicatas e conteúdos vazios).
- `cleaning.py` remove notícias da UOL com erro de encoding, notícias em inglês (por lista de domínios ou contagem relativa de stopwords) e títulos com menos de 15 caracteres.
- `scripts/build_annotation_sample.py` aplica os filtros e deduplica por URL e título normalizado (reduzindo o corpus extraído de 19.959 para 16.433 notícias), sorteia 1.000 títulos estratificados por fonte e mês sem usar o score lexical e combina com 199 títulos do conjunto *gold* anotados sem expor o rótulo humano original.

O arquivo versionado `data/labels/rotulos.csv` publica apenas metadados (`id`, `url`, `fonte`, `data_publicacao`, `conjunto`, `rotulo`, `rotulo_humano`, `split`), sem redistribuir o texto dos artigos:

| Dimensão | Distribuição |
|---|---|
| Classes (1.199 títulos) | Neutro: 749 (62,5%) · Negativo: 272 (22,7%) · Positivo: 178 (14,8%) |
| Divisão temporal | Treino: 839 (70%) · Validação: 120 (10%) · Teste: 240 (20%, mais recentes) |
| Concordância no conjunto *gold* (n=103 com polaridade) | 89,3% de acordo · kappa de Cohen = 0,76 · 11 itens disputados |

As regras completas de rotulação e as limitações do conjunto estão documentadas em [docs/guia_anotacao.md](docs/guia_anotacao.md).

### 4. Modelos de sentimento e resultados obtidos

Todos os modelos são avaliados sem *data leakage* (vetorizadores, hiperparâmetros `C` e escolha de época ajustados estritamente em `train`/`val`, avaliando `test` uma única vez), reportando **F1 macro**, intervalo de confiança de **95% via bootstrap** ($B = 1.000$) e **teste de significância de McNemar** ($\alpha = 0{,}05$). Esses experimentos e o script avulso `app/classifier.py` não fazem parte do deploy web: `pandas`, `scikit-learn`, `scipy` e os backends de ML ficam fora do `requirements.txt` e são instalados via `pip install -e .` (ou `pip install -e ".[dev,ml,onnx]"`), enquanto a página `/` lê diretamente o JSON versionado `data/benchmarks/avaliacao_modelos.json`.

- **Léxico + VADER (em produção no scraper):** `app/services/sentimento_service.py` combina `vaderSentiment` (`0,6`) e léxico financeiro PT (`0,4`, `|score| > 0,05`), sem custo de treino.
- **TF-IDF + LinearSVC / Regressão Logística:** `TfidfVectorizer` em `Pipeline` (ajustado apenas no treino), comparando unigramas (`max_features=1000` + `LinearSVC`, Cap. 7) e `(1,2)`-gramas sublineares (`max_features=3000` + `LogisticRegression` balanceada com busca de `C` sobre `F1 macro`).
- **DoZero-Embed-PT (`1.5M` e `7.5M`) + `LogRegCV`:** utiliza os *embeddings* compactos do paper ***DoZero: Tiny Portuguese Embedding Models Trained from Scratch*** (Tardelli Ronan Coelho Stekel, IFSP, dez. 2026, [`arXiv:2612.13444v1`](https://arxiv.org/abs/2612.13444) — encoders *Mixture-of-Experts* `MoEdernBERT` treinados do zero por destilação de `Qwen3-Embedding-8B`). Extrai vetores `128`-D (`6,1 MB`) e `256`-D (`29,3 MB`) na visão *single-vector* via **ONNX Runtime fp32 em CPU** (*mean pooling* mascarado + norma $L_2$, Eq. 3 do paper) com pesos congelados + `LogRegCV`.
- **BERTimbau (`neuralmind/bert-base-portuguese-cased`, fine-tuning parcial):** `110M` parâmetros com *embeddings* e camadas `0–5` congelados, ajustando camadas `6–11` + cabeça linear (`~42,5M` treináveis) via `AdamW` ($\text{lr} = 3\times 10^{-5}$, *warmup* `10%`), `CrossEntropyLoss` balanceada e época escolhida em `val`.

#### 4.1 Benchmark oficial em 3 classes (`data/labels/rotulos.csv`, `n = 1.199` · teste temporal `n = 240`)

Divisão estritamente temporal (`train = 839`, `val = 120`, `test = 240` mais recentes: `42` Negativos, `171` Neutros, `27` Positivos):

| Modelo | Teste-240 F1 Macro **[IC 95%]** | Acurácia | ROC-AUC | F1 Neg / Neu / Pos | Tempo CPU |
|---|---:|---:|---:|---:|---:|
| `Léxico + VADER` *(em produção)* | `0,449` `[0,380; 0,525]` | `65,4%` | — | `0,391` / `0,786` / `0,170` | `0,01 s` |
| `TF-IDF + LinearSVC` *(Cap. 7)* | `0,501` `[0,430; 0,572]` | `61,3%` | `0,740` | `0,375` / `0,735` / `0,394` | `0,85 s` |
| `TF-IDF + Regressão Logística` | `0,524` `[0,444; 0,593]` | `65,0%` | `0,752` | `0,379` / `0,782` / `0,412` | `0,15 s` |
| `DoZero-1.5M + LogRegCV` *(ONNX 128-D)* | `0,569` `[0,497; 0,647]` | `66,3%` | `0,820` | `0,468` / `0,776` / `0,463` | `0,71 s` |
| `DoZero-7.5M + LogRegCV` *(ONNX 256-D)* | `0,574` `[0,497; 0,647]` | `67,1%` | `0,839` | `0,484` / `0,778` / `0,460` | `2,08 s` |
| **`BERTimbau (fine-tuning, camadas 6–11)`** | **`0,674`** `[0,600; 0,745]` | **`75,0%`** | **`0,890`** | **`0,653` / `0,827` / `0,543`** | `241,63 s` |

- **Significância estatística (McNemar em `n = 240`):** o `BERTimbau` supera com significância estatística o `TF-IDF + Regressão Logística` (`b = 51` vs. `c = 27`, **$p = 0{,}0092$**), o `DoZero-7.5M + LogRegCV` (`44` vs. `25`, **$p = 0{,}0302$**) e o `Léxico + VADER` (`56` vs. `33`, **$p = 0{,}0197$**).

#### 4.2 Contraexemplo controlado: dataset binário inicial (`data/raw/noticias.csv`, `n = 200` + `645` sem rótulo)

Antes da construção do dataset de 3 classes, o mesmo protocolo foi aplicado às `200` manchetes binárias do Capítulo 7 (`108` Positivas / `92` Negativas, sem classe `Neutro`, `n = 160` por treino):

| Modelo (modo `titulo`) | OOF-200 F1 Macro **[IC 95%]** | OOF Acc | OOF AUC | Temporal-40 F1 / AUC | Cap.7-40 F1 | Tempo Eval |
|---|---:|---:|---:|---:|---:|---:|
| **`TF-IDF + LinearSVC`** *(Cap. 7)* | **`0,644`** `[0,575; 0,703]` | `64,5%` | **`0,693`** | `0,605` / `0,651` | `0,596` | `0,25 s` |
| **`TF-IDF + Regressão Logística`** | **`0,644`** `[0,574; 0,705]` | `64,5%` | `0,680` | `0,573` / `0,640` | **`0,649`** | `2,87 s` |
| **`DoZero-7.5M + LogRegCV`** | **`0,642`** `[0,579; 0,708]` | `64,5%` | `0,680` | `0,594` / `0,579` | `0,546` | `2,53 s` |
| `DoZero-1.5M + LogRegCV` | `0,623` `[0,555; 0,690]` | `62,5%` | `0,661` | **`0,619`** / `0,637` | `0,596` | `2,49 s` |
| `BERTimbau (fine-tuning)` | `0,584` `[0,521; 0,645]` | `58,5%` | `0,659` | `0,562` / **`0,688`** | `0,522` | `416,03 s` |

- **Por que o fine-tuning perdeu em `n = 160` e venceu em `n = 1.199`?** Com apenas `160` exemplos de treino forçando manchetes neutras em binário, **nenhum par atingiu $p < 0{,}05$ no McNemar** ($p \ge 0{,}1624$) e os intervalos têm `±6–7 p.p.` de largura. Além disso, concatenar `350` caracteres do corpo HTML (`titulo_lead`) reduziu o F1 em validação cruzada (`DoZero-7.5M`: `0,683 → 0,633`; `TF-IDF`: `0,663 → 0,604`) por ruído de legendas/créditos. Nas `645` notícias sem rótulo, os três modelos concordam em **`358/645` (`55,5%`)**, isolando **`287` (`44,5%`)** divergências como fila de *Active Learning*.

#### 4.3 Velocidade real de inferência em CPU (4 threads, sem GPU)

| Modelo | Parâmetros | Backend | Throughput Lote (títulos/s) | Latência Unitária (1 título) | Speedup vs. BERTimbau |
|---|---:|---|---:|---:|---:|
| **DoZero-1.5M** (`6,1 MB`) | `1,5M` | ONNX fp32 | **`1.187`** | **`1,81 ms`** | **`42,1×`** |
| **DoZero-7.5M** (`29,3 MB`) | `7,5M` | ONNX fp32 | **`285`** | **`7,98 ms`** | **`10,1×`** |
| **BERTimbau-base** | `110M` | PyTorch fp32 | `28,2` | `44,49 ms` | `1,0×` |
