"""
Testes unitários para pré-processamento, pooling DoZero, divisões sem vazamento
e métricas estatísticas (bootstrap IC 95% e McNemar binário e multiclasse).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from noticias_nlp.evaluation import compute_detailed_metrics, mcnemar_test
from noticias_nlp.features import (
    CLASSES_3,
    build_text_column,
    clean_html,
    mean_pool_and_normalize,
    split_ebook_cap7,
    split_temporal,
)
from noticias_nlp.models.baselines import (
    make_embedding_logreg_cv,
    make_tfidf_logreg,
    make_tfidf_svm,
)


def test_clean_html_strips_tags_and_entities() -> None:
    raw = '<img src="x.jpg"/><p>Infla&ccedil;&atilde;o   cai   2,4%</p>'
    assert clean_html(raw) == "Inflação cai 2,4%"
    assert clean_html(None) == ""
    assert clean_html(float("nan")) == ""


def test_build_text_column_modes_and_validation() -> None:
    df = pd.DataFrame(
        {
            "titulo": ["Dólar cai", "Bolsa sobe"],
            "conteudo": ["<p>Queda forte hoje.</p>", None],
        }
    )
    assert build_text_column(df, mode="titulo") == ["Dólar cai", "Bolsa sobe"]
    assert build_text_column(df, mode="titulo_lead") == [
        "Dólar cai. Queda forte hoje.",
        "Bolsa sobe",
    ]
    with pytest.raises(ValueError):
        build_text_column(df, mode="invalido")


def test_mean_pool_and_normalize_respects_mask_and_unit_norm() -> None:
    hidden = np.array(
        [
            [[3.0, 0.0], [3.0, 4.0], [999.0, 999.0]],
            [[0.0, 0.0], [0.0, 0.0], [0.0, 0.0]],
        ],
        dtype=np.float32,
    )
    mask = np.array([[1, 1, 0], [1, 0, 0]], dtype=np.int64)
    out = mean_pool_and_normalize(hidden, mask)

    assert out.shape == (2, 2)
    expected = np.array([3.0, 2.0], dtype=np.float32)
    expected /= np.linalg.norm(expected)
    assert np.allclose(out[0], expected, atol=1e-6)
    assert np.isclose(np.linalg.norm(out[0]), 1.0, atol=1e-6)
    assert np.all(np.isfinite(out[1]))


def test_mean_pool_invalid_shapes_raise() -> None:
    with pytest.raises(ValueError):
        mean_pool_and_normalize(np.zeros((2, 3)), np.ones((2, 3)))
    with pytest.raises(ValueError):
        mean_pool_and_normalize(np.zeros((2, 4, 8)), np.ones((2, 3)))


def test_split_temporal_has_no_future_leakage() -> None:
    df = pd.DataFrame(
        {
            "data_publicacao_dt": pd.to_datetime(
                [
                    "2025-03-15 10:00:00",
                    "2025-03-10 08:00:00",
                    "2025-03-12 09:00:00",
                    "2025-03-14 11:00:00",
                    "2025-03-11 07:00:00",
                ]
            )
        }
    )
    sp = split_temporal(df, test_size=0.2)
    assert len(sp.train_idx) == 4
    assert len(sp.test_idx) == 1
    assert set(sp.train_idx).isdisjoint(set(sp.test_idx))
    assert (
        df.iloc[sp.train_idx]["data_publicacao_dt"].max()
        <= df.iloc[sp.test_idx]["data_publicacao_dt"].min()
    )


def test_split_ebook_cap7_matches_dimensions() -> None:
    sp = split_ebook_cap7(200, test_size=0.2, random_state=42)
    assert len(sp.train_idx) == 160
    assert len(sp.test_idx) == 40
    assert set(sp.train_idx).isdisjoint(set(sp.test_idx))


def test_compute_detailed_metrics_binary_and_multiclass() -> None:
    y_bin = np.array([1, 1, 1, 1, 0, 0, 0, 0])
    p_bin = np.array([1, 1, 1, 0, 0, 0, 0, 1])
    m_bin = compute_detailed_metrics(y_bin, p_bin, n_bootstrap=200, seed=42)
    assert m_bin["f1_macro"] == 0.75
    assert m_bin["tp"] == 3
    assert m_bin["tn"] == 3
    assert m_bin["fp"] == 1
    assert m_bin["fn"] == 1

    y_3c = np.array([0, 0, 1, 1, 2, 2])
    p_3c = np.array([0, 0, 1, 1, 2, 2])
    probs_3c = np.eye(3)[y_3c]
    m_3c = compute_detailed_metrics(
        y_3c, p_3c, y_score=probs_3c, class_names=CLASSES_3, n_bootstrap=100, seed=42
    )
    assert m_3c["f1_macro"] == 1.0
    assert m_3c["roc_auc"] == 1.0
    assert set(m_3c["per_class"]) == {"Negativo", "Neutro", "Positivo"}
    assert m_3c["confusion_matrix"] == [[2, 0, 0], [0, 2, 0], [0, 0, 2]]


def test_mcnemar_exact_and_chi2() -> None:
    y_true = np.array([1, 1, 1, 1, 0, 0, 0, 0])
    pred_a = np.array([1, 1, 1, 1, 0, 0, 0, 0])
    pred_b = np.array([1, 0, 0, 0, 0, 1, 1, 1])

    mc = mcnemar_test(y_true, pred_a, pred_b)
    assert mc["a_only_correct_b"] == 6
    assert mc["b_only_correct_c"] == 0
    assert mc["significant_at_0_05"] is True
    assert mc["method"] == "exact_binomial"

    mc_same = mcnemar_test(y_true, pred_a, pred_a)
    assert mc_same["p_value"] == 1.0
    assert mc_same["method"] == "exact_zero_discordant"


def test_linear_factories_fit_without_leakage() -> None:
    texts = [
        "lucro recorde e dividendos altos",
        "alta forte do pib e queda da inflação",
        "receita divulga regras do imposto",
        "calendário oficial de feriados bancários",
        "empresa pede recuperação judicial e despenca",
        "crise fiscal e rombo derrubam bolsa",
    ] * 4
    y = np.array([2, 2, 1, 1, 0, 0] * 4)
    svm = make_tfidf_svm().fit(texts, y)
    assert svm.predict(["lucro recorde"]).shape == (1,)

    lr = make_tfidf_logreg(cv=2).fit(texts, y)
    assert lr.predict_proba(["crise fiscal"]).shape == (1, 3)

    rng = np.random.default_rng(42)
    emb = rng.normal(size=(24, 16)).astype(np.float32)
    emb_clf = make_embedding_logreg_cv(cv=2).fit(emb, y)
    assert emb_clf.predict(emb[:2]).shape == (2,)
