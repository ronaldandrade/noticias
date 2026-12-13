"""
Avaliação estatística sem vazamento: F1 macro, precisão/recall por classe,
matriz de confusão, intervalo de confiança 95% via bootstrap e teste de McNemar.

Compatível tanto com tarefas binárias (Cap. 7: Negativo/Positivo) quanto
multiclasse (dataset oficial de 3 classes: Negativo/Neutro/Positivo).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
from scipy.stats import binomtest, chi2
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)


def bootstrap_metric_ci(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    metric_fn: Callable[[np.ndarray, np.ndarray], float],
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> tuple[float, float]:
    """Intervalo de confiança 95% percentílico via bootstrap não paramétrico."""
    n = len(y_true)
    if n == 0:
        raise ValueError("y_true não pode ser vazio.")
    rng = np.random.default_rng(seed)
    vals = np.empty(n_bootstrap, dtype=np.float64)
    for b in range(n_bootstrap):
        idx = rng.integers(0, n, size=n)
        vals[b] = metric_fn(y_true[idx], y_pred[idx])
    low, high = np.percentile(vals, [2.5, 97.5])
    return float(low), float(high)


def compute_detailed_metrics(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    y_score: np.ndarray | None = None,
    class_names: Sequence[str] | None = None,
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Calcula métricas globais, métricas por classe, matriz de confusão e IC 95% via bootstrap.

    Args:
        y_true: rótulos inteiros ``0..K-1``.
        y_pred: predições inteiras ``0..K-1``.
        y_score: vetor ``(N,)`` de probabilidade da classe positiva (binário) ou matriz ``(N, K)``
            de probabilidades normalizadas por classe (multiclasse).
        class_names: nomes ordenados das classes ``0..K-1``. Padrão: ``["Negativo", "Positivo"]``
            para 2 classes ou ``["Negativo", "Neutro", "Positivo"]`` para 3 classes.
    """
    y_true = np.asarray(y_true, dtype=int)
    y_pred = np.asarray(y_pred, dtype=int)
    if len(y_true) == 0 or len(y_true) != len(y_pred):
        raise ValueError("y_true e y_pred devem ter o mesmo tamanho não vazio.")

    if class_names is None:
        max_lbl = int(max(y_true.max(), y_pred.max()))
        if max_lbl <= 1:
            names = ["Negativo", "Positivo"]
        elif max_lbl == 2:
            names = ["Negativo", "Neutro", "Positivo"]
        else:
            names = [f"classe_{i}" for i in range(max_lbl + 1)]
    else:
        names = list(class_names)

    labels = list(range(len(names)))
    cm = confusion_matrix(y_true, y_pred, labels=labels)

    f1_macro = float(f1_score(y_true, y_pred, labels=labels, average="macro", zero_division=0))
    acc = float(accuracy_score(y_true, y_pred))

    ci_f1_low, ci_f1_high = bootstrap_metric_ci(
        y_true,
        y_pred,
        metric_fn=lambda yt, yp: float(
            f1_score(yt, yp, labels=labels, average="macro", zero_division=0)
        ),
        n_bootstrap=n_bootstrap,
        seed=seed,
    )
    ci_acc_low, ci_acc_high = bootstrap_metric_ci(
        y_true,
        y_pred,
        metric_fn=lambda yt, yp: float(accuracy_score(yt, yp)),
        n_bootstrap=n_bootstrap,
        seed=seed,
    )

    per_class_f1 = f1_score(y_true, y_pred, labels=labels, average=None, zero_division=0)
    per_class_prec = precision_score(y_true, y_pred, labels=labels, average=None, zero_division=0)
    per_class_rec = recall_score(y_true, y_pred, labels=labels, average=None, zero_division=0)

    per_class: dict[str, dict[str, float | int]] = {}
    for idx, cname in enumerate(names):
        per_class[cname] = {
            "precision": round(float(per_class_prec[idx]), 4),
            "recall": round(float(per_class_rec[idx]), 4),
            "f1": round(float(per_class_f1[idx]), 4),
            "support": int(np.sum(y_true == idx)),
        }

    out: dict[str, Any] = {
        "n": int(len(y_true)),
        "classes": names,
        "accuracy": round(acc, 4),
        "accuracy_ci95": [round(ci_acc_low, 4), round(ci_acc_high, 4)],
        "f1_macro": round(f1_macro, 4),
        "f1_macro_ci95": [round(ci_f1_low, 4), round(ci_f1_high, 4)],
        "per_class": per_class,
        "confusion_matrix": cm.tolist(),
    }

    if len(names) == 2:
        tn, fp, fn, tp = cm.ravel()
        out.update(
            {
                "f1_negativo": per_class[names[0]]["f1"],
                "f1_positivo": per_class[names[1]]["f1"],
                "precision_negativo": per_class[names[0]]["precision"],
                "recall_negativo": per_class[names[0]]["recall"],
                "precision_positivo": per_class[names[1]]["precision"],
                "recall_positivo": per_class[names[1]]["recall"],
                "tn": int(tn),
                "fp": int(fp),
                "fn": int(fn),
                "tp": int(tp),
            }
        )
        if y_score is not None and len(np.unique(y_true)) == 2:
            score_arr = np.asarray(y_score, dtype=float)
            if score_arr.ndim == 2:
                score_arr = score_arr[:, 1]
            out["roc_auc"] = round(float(roc_auc_score(y_true, score_arr)), 4)
    elif y_score is not None:
        score_arr = np.asarray(y_score, dtype=float)
        if score_arr.ndim == 2 and score_arr.shape[1] == len(names) and len(np.unique(y_true)) == len(names):
            out["roc_auc"] = round(
                float(roc_auc_score(y_true, score_arr, multi_class="ovr", average="macro")), 4
            )

    return out


def mcnemar_test(
    y_true: np.ndarray, pred_a: np.ndarray, pred_b: np.ndarray
) -> dict[str, Any]:
    """Teste de significância de McNemar para dois classificadores no mesmo conjunto de teste.

    ``b`` = A acerta e B erra; ``c`` = A erra e B acerta.
    Usa teste binomial exato quando ``b + c < 25`` e qui-quadrado com correção de
    continuidade caso contrário.
    """
    y_true = np.asarray(y_true, dtype=int)
    pred_a = np.asarray(pred_a, dtype=int)
    pred_b = np.asarray(pred_b, dtype=int)
    if not (len(y_true) == len(pred_a) == len(pred_b)):
        raise ValueError("Vetores de rótulos e predições devem ter o mesmo tamanho.")

    a_ok = pred_a == y_true
    b_ok = pred_b == y_true
    b = int(np.sum(a_ok & ~b_ok))
    c = int(np.sum(~a_ok & b_ok))
    discordant = b + c

    if discordant == 0:
        p_val = 1.0
        method = "exact_zero_discordant"
    elif discordant < 25:
        p_val = float(binomtest(min(b, c), discordant, p=0.5, alternative="two-sided").pvalue)
        method = "exact_binomial"
    else:
        stat = ((abs(b - c) - 1.0) ** 2) / discordant
        p_val = float(chi2.sf(stat, df=1))
        method = "chi2_continuity_corrected"

    return {
        "a_only_correct_b": b,
        "b_only_correct_c": c,
        "discordant": discordant,
        "p_value": round(p_val, 4),
        "significant_at_0_05": bool(p_val < 0.05),
        "method": method,
    }
