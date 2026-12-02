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
│   └── data/
│       ├── export.py                   # Exportação segura da tabela Noticia para Parquet e CSV.gz
│       └── cleaning.py                 # Filtros de encoding (UOL/mojibake), idioma inglês e tamanho mínimo
├── scripts/
│   ├── export_raw_data.py              # CLI de extração da base relacional para data/raw/
│   └── build_annotation_sample.py      # Limpeza, deduplicação e sorteio estratificado por fonte x mês
├── data/
│   ├── labels/rotulos.csv              # Dataset anotado (1.199 títulos, 3 classes e split temporal)
│   ├── raw/                            # Exportações brutas locais (ignoradas no Git)
│   ├── processed/                      # Datasets processados locais (ignorados no Git)
│   └── annotations/                    # Arquivos intermediários de anotação (ignorados no Git)
├── docs/
│   └── guia_anotacao.md                # Critérios de rotulação, composição do dataset e limitações
├── tests/
│   ├── test_cleaning.py                # Testes de detecção de encoding, idioma e filtragem
│   └── test_export.py                  # Testes de extração de fonte por URL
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

O projeto compara abordagens sob o mesmo conjunto de teste temporal, priorizando **F1 macro** por conta do desbalanceamento entre classes:

- **Baseline lexical (em produção)**: `VADER + léxico financeiro` em `app/services/sentimento_service.py`, executado sem treino durante a coleta.
- **Baseline supervisionado inicial (`app/classifier.py`)**: pipeline `Scikit-Learn` com `TfidfVectorizer` e `SVC(kernel='linear', class_weight='balanced')`, evitando vazamento de dados na validação cruzada (5-fold) sobre as 200 amostras binárias iniciais (`data/raw/noticias.csv`, o mesmo dataset do Capítulo 7 do livro, baixado automaticamente na primeira execução com `python app/classifier.py`). Esse script não faz parte do deploy: `pandas` e `scikit-learn` ficam fora do `requirements.txt` e vêm com `pip install -e .`:
  - **Baseline aleatório**: 50% de acurácia.
  - **Majority class baseline**: 54% (108 positivas vs. 92 negativas).
  - **Resultado obtido**: acurácia média de **0,61 (± 0,13)** em validação cruzada — superando o acaso em 11 pontos percentuais mesmo com títulos curtos (5–10 palavras), termos financeiros ambíguos e baixo volume de treino.
- **Próximos modelos no dataset de 3 classes**: `TF-IDF + regressão logística` e fine-tuning de `BERTimbau` / `FinBERT` (em desenvolvimento), reportando F1 macro, precisão e recall por classe, matriz de confusão, intervalo de confiança por bootstrap e teste de McNemar.
