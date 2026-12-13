"""
Baselines lexicais e lineares (VADER + léxico financeiro, TF-IDF + SVM,
TF-IDF + Regressão Logística e Regressão Logística sobre embeddings congelados).
"""

from __future__ import annotations

import re
from collections.abc import Sequence

import numpy as np
from sklearn.base import BaseEstimator
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import BaseCrossValidator, GridSearchCV
from sklearn.pipeline import Pipeline
from sklearn.svm import SVC

from noticias_nlp.features.text import STOPWORDS_PT_EBOOK

# Mesmo dicionário financeiro em produção (app/services/sentimento_service.py)
LEXICO_FINANCEIRO: dict[str, float] = {
    "lucro": 2.5,
    "lucros": 2.5,
    "alta": 1.8,
    "altas": 1.8,
    "valorização": 2.2,
    "valorizou": 2.0,
    "crescimento": 2.0,
    "cresceu": 1.8,
    "recorde": 2.5,
    "máxima": 1.5,
    "recuperação": 1.8,
    "recuperou": 1.6,
    "dividendo": 1.5,
    "dividendos": 1.5,
    "aprovação": 1.5,
    "aprovado": 1.3,
    "expansão": 1.8,
    "superou": 2.0,
    "positivo": 1.5,
    "otimismo": 2.0,
    "acelerou": 1.5,
    "contrato": 1.2,
    "ganhos": 2.0,
    "supera": 2.0,
    "subiu": 1.8,
    "sobe": 1.5,
    "resultado": 1.2,
    "resultados": 1.2,
    "melhora": 1.5,
    "recompra": 1.5,
    "investimento": 1.2,
    "captação": 1.2,
    "queda": -1.8,
    "quedas": -1.8,
    "baixa": -1.5,
    "baixas": -1.5,
    "prejuízo": -2.5,
    "prejuízos": -2.5,
    "perda": -2.0,
    "perdas": -2.0,
    "recessão": -2.5,
    "inflação": -1.5,
    "crise": -2.5,
    "colapso": -3.0,
    "calote": -3.0,
    "default": -2.8,
    "falência": -3.5,
    "insolvência": -3.0,
    "desacelerou": -1.8,
    "contração": -2.0,
    "negativo": -1.5,
    "pessimismo": -2.0,
    "caiu": -1.8,
    "cai": -1.5,
    "rebaixamento": -2.5,
    "rebaixou": -2.3,
    "multa": -1.8,
    "investigação": -1.5,
    "fraude": -3.0,
    "escândalo": -2.8,
    "demissão": -1.5,
    "demissões": -1.8,
    "corte": -1.2,
    "cortes": -1.2,
    "rombo": -2.5,
    "dívida": -1.2,
    "endividamento": -1.5,
    "inadimplência": -2.0,
    "desvalorização": -2.0,
}


class VaderLexicoClassifier(BaseEstimator):
    """Reproduz o classificador lexical em produção (VADER + léxico financeiro PT)
    sem acoplamento com Flask/SQLAlchemy.

    Para 3 classes (``["Negativo", "Neutro", "Positivo"]`` -> ``0, 1, 2``):
    - ``score < -threshold`` -> ``0`` (Negativo)
    - ``score > +threshold`` -> ``2`` (Positivo)
    - caso contrário -> ``1`` (Neutro), espelhando ``app/routes.py`` (``threshold=0.05``).
    """

    def __init__(self, threshold: float = 0.05, num_classes: int = 3) -> None:
        self.threshold = threshold
        self.num_classes = num_classes
        self._analyzer = None

    def _get_analyzer(self):
        if self._analyzer is None:
            from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

            analyzer = SentimentIntensityAnalyzer()
            analyzer.lexicon.update(LEXICO_FINANCEIRO)
            self._analyzer = analyzer
        return self._analyzer

    def score_text(self, texto: str) -> float:
        if not texto or not texto.strip():
            return 0.0
        analyzer = self._get_analyzer()
        score_vader = float(analyzer.polarity_scores(texto)["compound"])
        palavras = re.findall(r"\b\w+\b", texto.lower())
        scores_lexico = [LEXICO_FINANCEIRO[p] for p in palavras if p in LEXICO_FINANCEIRO]
        if scores_lexico:
            score_lexico = max(-1.0, min(1.0, sum(scores_lexico) / (len(scores_lexico) * 4.0)))
            return round(0.6 * score_vader + 0.4 * score_lexico, 4)
        return round(score_vader, 4)

    def fit(self, texts: Sequence[str], y: np.ndarray | None = None) -> VaderLexicoClassifier:
        _ = self._get_analyzer()
        return self

    def predict_scores(self, texts: Sequence[str]) -> np.ndarray:
        return np.asarray([self.score_text(t) for t in texts], dtype=np.float64)

    def predict(self, texts: Sequence[str]) -> np.ndarray:
        scores = self.predict_scores(texts)
        if self.num_classes == 2:
            return (scores >= 0.0).astype(int)
        preds = np.ones(len(scores), dtype=int)  # 1 = Neutro
        preds[scores < -self.threshold] = 0      # 0 = Negativo
        preds[scores > self.threshold] = 2       # 2 = Positivo
        return preds


def make_tfidf_svm() -> Pipeline:
    """Baseline supervisionado inicial (Cap. 7 / app/classifier.py): TF-IDF + LinearSVC."""
    return Pipeline(
        [
            (
                "tfidf",
                TfidfVectorizer(
                    max_features=1000, stop_words=STOPWORDS_PT_EBOOK, lowercase=True
                ),
            ),
            (
                "svm",
                SVC(
                    kernel="linear",
                    class_weight="balanced",
                    probability=True,
                    random_state=42,
                ),
            ),
        ]
    )


def make_tfidf_logreg(cv: int | BaseCrossValidator = 5) -> Pipeline:
    """TF-IDF (1,2)-gramas sublinear + Regressão Logística otimizando F1 macro dentro do treino."""
    return Pipeline(
        [
            (
                "tfidf",
                TfidfVectorizer(
                    max_features=3000,
                    ngram_range=(1, 2),
                    sublinear_tf=True,
                    stop_words=STOPWORDS_PT_EBOOK,
                    lowercase=True,
                ),
            ),
            (
                "clf",
                GridSearchCV(
                    LogisticRegression(
                        class_weight="balanced", max_iter=1000, random_state=42
                    ),
                    param_grid={"C": [0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0]},
                    cv=cv,
                    scoring="f1_macro",
                ),
            ),
        ]
    )


def make_embedding_logreg_cv(cv: int | BaseCrossValidator = 5) -> GridSearchCV:
    """Cabeça linear regularizada sobre embeddings congelados (DoZero 1.5M / 7.5M)."""
    return GridSearchCV(
        LogisticRegression(class_weight="balanced", max_iter=1000, random_state=42),
        param_grid={"C": [0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0]},
        cv=cv,
        scoring="f1_macro",
    )
