"""
app/classifier.py

Baseline supervisionado do Capítulo 7 do livro: TF-IDF + SVM linear sobre os títulos
rotulados do dataset de notícias, com validação cruzada e modo interativo.

Não faz parte da aplicação web: depende de pandas e scikit-learn, que não estão em
requirements.txt (instale com `pip install -e .` ou `pip install pandas scikit-learn`).

Uso:
    python app/classifier.py
"""

import urllib.request
from pathlib import Path

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import accuracy_score, precision_score, recall_score
from sklearn.model_selection import cross_validate, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.svm import SVC

# Mesmo dataset do Capítulo 7 do livro. Fica em data/raw/ (ignorado pelo git) e é
# baixado na primeira execução, independente do diretório de onde o script é chamado.
URL_CSV = "https://raw.githubusercontent.com/ronaldandrade/ebook/refs/heads/master/noticias.csv"
CAMINHO_CSV = Path(__file__).resolve().parent.parent / "data" / "raw" / "noticias.csv"

STOPWORDS_PT = ['e', 'em', 'de', 'para', 'com', 'que', 'do', 'da', 'no', 'na', 'o', 'a', 'as', 'os']


def carregar_dados(caminho: Path = CAMINHO_CSV) -> tuple[list[str], list[int]]:
    """Devolve (títulos, rótulos) das notícias rotuladas. Positivo = 1, Negativo = 0."""
    if not caminho.exists():
        print(f"Baixando {URL_CSV} ...")
        caminho.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(URL_CSV, caminho)

    df = pd.read_csv(caminho)
    # Filtra pelos valores não nulos de `sentimento`, como no livro: mais seguro do que
    # confiar na posição das linhas.
    rotulado = df[df['sentimento'].notna()]
    titulos = rotulado['titulo'].tolist()
    rotulos = [1 if s == 'Positivo' else 0 for s in rotulado['sentimento']]
    return titulos, rotulos


def criar_pipeline() -> Pipeline:
    # O vetorizador dentro do Pipeline aprende o vocabulário só com os dados de treino
    # de cada etapa, o que evita vazamento de dados (data leakage) na validação.
    return Pipeline([
        ('vetorizador', TfidfVectorizer(max_features=1000, stop_words=STOPWORDS_PT, lowercase=True)),
        ('modelo', SVC(kernel='linear', class_weight='balanced', random_state=42)),
    ])


def treinar_e_avaliar(titulos: list[str], rotulos: list[int]) -> Pipeline:
    """Valida (5-fold no treino), treina o modelo final e imprime as métricas no teste."""
    pipeline = criar_pipeline()

    titulos_train, titulos_test, y_train, y_test = train_test_split(
        titulos, rotulos, test_size=0.2, random_state=42
    )

    print("Iniciando Validação Cruzada (5-folds)...")
    cv = cross_validate(pipeline, titulos_train, y_train, cv=5,
                        scoring=['accuracy', 'precision', 'recall'])

    pipeline.fit(titulos_train, y_train)
    y_pred = pipeline.predict(titulos_test)

    print(f"\nAcurácia Média (CV): {cv['test_accuracy'].mean():.2f} "
          f"(+/- {cv['test_accuracy'].std():.2f})")
    print("\n--- Relatório Final no Conjunto de Teste ---")
    print(f"Acurácia: {accuracy_score(y_test, y_pred):.2f}")
    print(f"Precisão: {precision_score(y_test, y_pred):.2f}")
    print(f"Recall: {recall_score(y_test, y_pred):.2f}")
    return pipeline


def modo_interativo(pipeline: Pipeline) -> None:
    print("\n" + "=" * 40)
    print("MODO INTERATIVO DE CLASSIFICAÇÃO")
    print("Digite uma notícia para testar o modelo (ou 'sair') para encerrar:")
    while True:
        entrada = input("\nNotícia > ")
        if entrada.lower() == 'sair':
            break
        # O pipeline vetoriza a string automaticamente antes de prever
        predicao = pipeline.predict([entrada])[0]
        sentimento = "✅ POSITIVO" if predicao == 1 else "❌ NEGATIVO"
        print(f"Resultado: {sentimento}")


if __name__ == "__main__":
    titulos, rotulos = carregar_dados()
    modo_interativo(treinar_e_avaliar(titulos, rotulos))
