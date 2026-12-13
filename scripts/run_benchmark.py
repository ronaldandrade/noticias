"""
Executa o protocolo de avaliação sem data leakage do projeto NLP Classifier:

1. ``cap7_binario`` (n = 200 rotuladas + 645 sem rótulo em ``data/raw/noticias.csv``):
   compara TF-IDF + LinearSVC, TF-IDF + Regressão Logística, DoZero-1.5M + LogRegCV,
   DoZero-7.5M + LogRegCV e BERTimbau (fine-tuning) em OOF 5-fold, split temporal (n = 40)
   e split Cap. 7 (n = 40), com IC 95% via bootstrap, McNemar, latência em CPU e sondas.

2. ``rotulos_3classes`` (n = 1.199 em ``data/labels/rotulos.csv``, teste temporal n = 240):
   compara Léxico + VADER (em produção), TF-IDF + LinearSVC, TF-IDF + Regressão Logística,
   DoZero-1.5M + LogRegCV, DoZero-7.5M + LogRegCV e BERTimbau (fine-tuning) no conjunto
   oficial de teste temporal (mais recente), sem redistribuir textos brutos dos veículos.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.model_selection import PredefinedSplit, StratifiedKFold

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from noticias_nlp.evaluation import compute_detailed_metrics, mcnemar_test  # noqa: E402
from noticias_nlp.features import (  # noqa: E402
    CLASSES_3,
    DoZeroOnnxEncoder,
    build_text_column,
    load_noticias_cap7,
    load_rotulos_3classes,
    split_ebook_cap7,
    split_temporal,
)
from noticias_nlp.models import (  # noqa: E402
    BERTIMBAU_ID,
    BertimbauClassifier,
    VaderLexicoClassifier,
    make_embedding_logreg_cv,
    make_tfidf_logreg,
    make_tfidf_svm,
)

HEADLINES_BINARIO: list[dict[str, str]] = [
    {"origem": "Cap. 7", "esperado": "Positivo", "titulo": "Dólar cai e inflação diminui"},
    {
        "origem": "Cap. 7 (OOV)",
        "esperado": "Negativo",
        "titulo": "EUA tem maior número de deportações nos últimos anos",
    },
    {
        "origem": "Site (contexto)",
        "esperado": "Positivo",
        "titulo": "Ibovespa interrompe quatro meses de queda",
    },
    {
        "origem": "Site (contexto)",
        "esperado": "Negativo",
        "titulo": "Petróleo sobe após escalada de conflito",
    },
    {
        "origem": "Site (hero)",
        "esperado": "Negativo",
        "titulo": "CVC desaba 15% após balanço do 1º trimestre",
    },
    {
        "origem": "Site (exemplo)",
        "esperado": "Positivo",
        "titulo": "Lucro do Nubank cresce 41% no 1º tri",
    },
    {
        "origem": "Site (exemplo)",
        "esperado": "Negativo",
        "titulo": "Casas Bahia pede recuperação judicial",
    },
    {
        "origem": "Cap. 7 extra",
        "esperado": "Negativo",
        "titulo": "Banco Central eleva juros após disparada nos preços de alimentos",
    },
]

HEADLINES_3CLASSES: list[dict[str, str]] = [
    *HEADLINES_BINARIO[:5],
    {
        "origem": "Site (exemplo)",
        "esperado": "Neutro",
        "titulo": "Receita divulga regras do IR 2025",
    },
    *HEADLINES_BINARIO[5:],
]


def run_cap7_binary_suite(
    csv_path: Path,
    cache_dir: Path | None,
    local_files_only: bool,
) -> dict[str, Any]:
    """Executa o experimento controlado nas 200 notícias binárias + 645 sem rótulo."""
    import torch

    torch.set_num_threads(min(8, torch.get_num_threads()))
    df_labeled, df_unlabeled = load_noticias_cap7(csv_path)
    texts = build_text_column(df_labeled, mode="titulo")
    texts_arr = np.asarray(texts, dtype=object)
    y = df_labeled["label"].to_numpy()

    cap7_split = split_ebook_cap7(len(df_labeled), test_size=0.2, random_state=42)
    temp_split = split_temporal(df_labeled, test_size=0.2)
    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)

    enc_15 = DoZeroOnnxEncoder(
        size="1.5M", cache_dir=cache_dir, local_files_only=local_files_only
    )
    enc_75 = DoZeroOnnxEncoder(
        size="7.5M", cache_dir=cache_dir, local_files_only=local_files_only
    )
    emb_15 = enc_15.encode(texts, batch_size=32)
    emb_75 = enc_75.encode(texts, batch_size=32)

    all_845_titles = texts + build_text_column(df_unlabeled, mode="titulo")
    speed_15 = enc_15.benchmark_speed(all_845_titles, batch_size=32)
    speed_75 = enc_75.benchmark_speed(all_845_titles, batch_size=32)

    models_out: dict[str, Any] = {}
    oof_preds: dict[str, np.ndarray] = {}
    temp_preds: dict[str, np.ndarray] = {}

    for name, factory in [
        ("TF-IDF + LinearSVC (Cap. 7)", make_tfidf_svm),
        ("TF-IDF + Regressão Logística", make_tfidf_logreg),
    ]:
        t0 = time.perf_counter()
        m_c7 = factory().fit(texts_arr[cap7_split.train_idx].tolist(), y[cap7_split.train_idx])
        p_c7 = m_c7.predict(texts_arr[cap7_split.test_idx].tolist())
        pr_c7 = m_c7.predict_proba(texts_arr[cap7_split.test_idx].tolist())[:, 1]

        m_tm = factory().fit(texts_arr[temp_split.train_idx].tolist(), y[temp_split.train_idx])
        p_tm = m_tm.predict(texts_arr[temp_split.test_idx].tolist())
        pr_tm = m_tm.predict_proba(texts_arr[temp_split.test_idx].tolist())[:, 1]
        temp_preds[name] = p_tm

        oof_p = np.zeros_like(y)
        oof_pr = np.zeros(len(y), dtype=np.float64)
        for tr_idx, va_idx in skf.split(texts_arr, y):
            m_cv = factory().fit(texts_arr[tr_idx].tolist(), y[tr_idx])
            oof_p[va_idx] = m_cv.predict(texts_arr[va_idx].tolist())
            oof_pr[va_idx] = m_cv.predict_proba(texts_arr[va_idx].tolist())[:, 1]
        dt = round(time.perf_counter() - t0, 2)
        oof_preds[name] = oof_p
        models_out[name] = {
            "cap7_split": compute_detailed_metrics(y[cap7_split.test_idx], p_c7, pr_c7),
            "temporal_split": compute_detailed_metrics(y[temp_split.test_idx], p_tm, pr_tm),
            "oof_cv5_all200": compute_detailed_metrics(y, oof_p, oof_pr),
            "total_eval_seconds": dt,
        }

    for name, emb_mat in [
        ("DoZero-1.5M + LogRegCV", emb_15),
        ("DoZero-7.5M + LogRegCV", emb_75),
    ]:
        t0 = time.perf_counter()
        m_c7 = make_embedding_logreg_cv().fit(
            emb_mat[cap7_split.train_idx], y[cap7_split.train_idx]
        )
        p_c7 = m_c7.predict(emb_mat[cap7_split.test_idx])
        pr_c7 = m_c7.predict_proba(emb_mat[cap7_split.test_idx])[:, 1]

        m_tm = make_embedding_logreg_cv().fit(
            emb_mat[temp_split.train_idx], y[temp_split.train_idx]
        )
        p_tm = m_tm.predict(emb_mat[temp_split.test_idx])
        pr_tm = m_tm.predict_proba(emb_mat[temp_split.test_idx])[:, 1]
        temp_preds[name] = p_tm

        oof_p = np.zeros_like(y)
        oof_pr = np.zeros(len(y), dtype=np.float64)
        for tr_idx, va_idx in skf.split(emb_mat, y):
            m_cv = make_embedding_logreg_cv().fit(emb_mat[tr_idx], y[tr_idx])
            oof_p[va_idx] = m_cv.predict(emb_mat[va_idx])
            oof_pr[va_idx] = m_cv.predict_proba(emb_mat[va_idx])[:, 1]
        dt = round(time.perf_counter() - t0, 2)
        oof_preds[name] = oof_p
        models_out[name] = {
            "cap7_split": compute_detailed_metrics(y[cap7_split.test_idx], p_c7, pr_c7),
            "temporal_split": compute_detailed_metrics(y[temp_split.test_idx], p_tm, pr_tm),
            "oof_cv5_all200": compute_detailed_metrics(y, oof_p, oof_pr),
            "total_eval_seconds": dt,
        }

    bert_name = "BERTimbau (fine-tuning)"
    t0 = time.perf_counter()
    b_c7 = BertimbauClassifier(
        num_labels=2,
        cache_dir=cache_dir,
        epochs=4,
        freeze_bottom_layers=6,
        seed=42,
        local_files_only=local_files_only,
    ).fit(texts_arr[cap7_split.train_idx].tolist(), y[cap7_split.train_idx])
    pr_c7 = b_c7.predict_proba(texts_arr[cap7_split.test_idx].tolist())[:, 1]
    p_c7 = (pr_c7 >= 0.5).astype(int)

    b_tm = BertimbauClassifier(
        num_labels=2,
        cache_dir=cache_dir,
        epochs=4,
        freeze_bottom_layers=6,
        seed=42,
        local_files_only=local_files_only,
    ).fit(texts_arr[temp_split.train_idx].tolist(), y[temp_split.train_idx])
    pr_tm = b_tm.predict_proba(texts_arr[temp_split.test_idx].tolist())[:, 1]
    p_tm = (pr_tm >= 0.5).astype(int)
    temp_preds[bert_name] = p_tm

    oof_p = np.zeros_like(y)
    oof_pr = np.zeros(len(y), dtype=np.float64)
    for fold_i, (tr_idx, va_idx) in enumerate(skf.split(texts_arr, y)):
        b_cv = BertimbauClassifier(
            num_labels=2,
            cache_dir=cache_dir,
            epochs=4,
            freeze_bottom_layers=6,
            seed=42 + fold_i,
            local_files_only=local_files_only,
        ).fit(texts_arr[tr_idx].tolist(), y[tr_idx])
        fold_pr = b_cv.predict_proba(texts_arr[va_idx].tolist())[:, 1]
        oof_pr[va_idx] = fold_pr
        oof_p[va_idx] = (fold_pr >= 0.5).astype(int)
    dt = round(time.perf_counter() - t0, 2)
    oof_preds[bert_name] = oof_p
    models_out[bert_name] = {
        "cap7_split": compute_detailed_metrics(y[cap7_split.test_idx], p_c7, pr_c7),
        "temporal_split": compute_detailed_metrics(y[temp_split.test_idx], p_tm, pr_tm),
        "oof_cv5_all200": compute_detailed_metrics(y, oof_p, oof_pr),
        "total_eval_seconds": dt,
    }

    pairs = [
        ("TF-IDF + Regressão Logística", "TF-IDF + LinearSVC (Cap. 7)"),
        ("DoZero-7.5M + LogRegCV", "TF-IDF + Regressão Logística"),
        (bert_name, "TF-IDF + Regressão Logística"),
        (bert_name, "DoZero-7.5M + LogRegCV"),
        (bert_name, "TF-IDF + LinearSVC (Cap. 7)"),
    ]
    mcnemar_out = [
        {
            "modelo_a": ma,
            "modelo_b": mb,
            "oof_200": mcnemar_test(y, oof_preds[ma], oof_preds[mb]),
            "temporal_40": mcnemar_test(
                y[temp_split.test_idx], temp_preds[ma], temp_preds[mb]
            ),
        }
        for ma, mb in pairs
    ]

    final_lr = make_tfidf_logreg().fit(texts, y)
    final_dz = make_embedding_logreg_cv().fit(emb_75, y)
    final_bt = BertimbauClassifier(
        num_labels=2,
        cache_dir=cache_dir,
        epochs=4,
        freeze_bottom_layers=6,
        seed=42,
        local_files_only=local_files_only,
    ).fit(texts, y)

    unlabeled_texts = build_text_column(df_unlabeled, mode="titulo")
    t_b0 = time.perf_counter()
    bt_unlab = final_bt.predict_proba(unlabeled_texts, batch_size=32)[:, 1]
    t_b_batch = time.perf_counter() - t_b0
    t_bs0 = time.perf_counter()
    for s in unlabeled_texts[:20]:
        _ = final_bt.predict_proba([s], batch_size=1)
    bt_single_ms = ((time.perf_counter() - t_bs0) / 20.0) * 1000.0

    lr_unlab = final_lr.predict_proba(unlabeled_texts)[:, 1] >= 0.5
    dz_unlab = final_dz.predict_proba(enc_75.encode(unlabeled_texts, batch_size=32))[:, 1] >= 0.5
    bt_unlab_cls = bt_unlab >= 0.5
    consenso = int(np.sum((lr_unlab == dz_unlab) & (dz_unlab == bt_unlab_cls)))

    probe_titles = [h["titulo"] for h in HEADLINES_BINARIO]
    p_lr = final_lr.predict_proba(probe_titles)[:, 1]
    p_dz = final_dz.predict_proba(enc_75.encode(probe_titles, batch_size=16))[:, 1]
    p_bt = final_bt.predict_proba(probe_titles, batch_size=16)[:, 1]

    probes = [
        {
            "origem": h["origem"],
            "esperado": h["esperado"],
            "titulo": h["titulo"],
            "tfidf_logreg_pred": "Positivo" if lr_p >= 0.5 else "Negativo",
            "tfidf_logreg_prob": round(float(lr_p), 3),
            "dozero_7_5m_pred": "Positivo" if dz_p >= 0.5 else "Negativo",
            "dozero_7_5m_prob": round(float(dz_p), 3),
            "bertimbau_pred": "Positivo" if bt_p >= 0.5 else "Negativo",
            "bertimbau_prob": round(float(bt_p), 3),
        }
        for h, lr_p, dz_p, bt_p in zip(HEADLINES_BINARIO, p_lr, p_dz, p_bt)
    ]

    return {
        "n_rotuladas": int(len(df_labeled)),
        "n_sem_rotulo": int(len(df_unlabeled)),
        "models": models_out,
        "mcnemar": mcnemar_out,
        "cpu_speed": {
            "DoZero-1.5M": {
                "params": "1,5M",
                "backend": "ONNX fp32",
                "size_mb": 6.07,
                **speed_15,
            },
            "DoZero-7.5M": {
                "params": "7,5M",
                "backend": "ONNX fp32",
                "size_mb": 29.30,
                **speed_75,
            },
            "BERTimbau-base": {
                "params": "110M",
                "backend": "PyTorch fp32",
                "texts_encoded": len(unlabeled_texts),
                "batch_seconds": round(t_b_batch, 3),
                "texts_per_sec_batch": round(len(unlabeled_texts) / max(t_b_batch, 1e-9), 2),
                "single_query_ms": round(bt_single_ms, 2),
            },
        },
        "headline_probes": probes,
        "unlabeled_645_agreement": {
            "total": int(len(unlabeled_texts)),
            "consenso_todos_3": consenso,
            "divergentes_active_learning": int(len(unlabeled_texts) - consenso),
            "consenso_pct": round(100.0 * consenso / len(unlabeled_texts), 1),
        },
    }


def convert_existing_cap7_json(raw_json_path: Path) -> dict[str, Any]:
    """Normaliza ``site_models_metrics.json`` (gerado na rodada de quarentena) para o schema
    unificado do repositório, adicionando os números ONNX medidos na mesma máquina.
    """
    raw = json.loads(raw_json_path.read_text(encoding="utf-8"))
    rename_map = {
        "TF-IDF + LinearSVC (Cap. 7)": "TF-IDF + LinearSVC (Cap. 7)",
        "TF-IDF + Regressão Logística (Site)": "TF-IDF + Regressão Logística",
        "DoZero-1.5M + LogRegCV": "DoZero-1.5M + LogRegCV",
        "DoZero-7.5M + LogRegCV": "DoZero-7.5M + LogRegCV",
        "BERTimbau (fine-tuning, camadas 6-11)": "BERTimbau (fine-tuning)",
    }
    models_norm: dict[str, Any] = {}
    for old_name, new_name in rename_map.items():
        if old_name in raw["models"]:
            models_norm[new_name] = raw["models"][old_name]

    mcnemar_norm = [
        {
            "modelo_a": rename_map.get(m["modelo_a"], m["modelo_a"]),
            "modelo_b": rename_map.get(m["modelo_b"], m["modelo_b"]),
            "oof_200": m["oof_200"],
            "temporal_40": m["temporal_40"],
        }
        for m in raw["mcnemar"]
    ]
    unlab = raw["unlabeled_645_agreement"]
    bert_spd = raw["bertimbau_cpu_inference"]
    return {
        "n_rotuladas": 200,
        "n_sem_rotulo": unlab["total"],
        "models": models_norm,
        "mcnemar": mcnemar_norm,
        "cpu_speed": {
            "DoZero-1.5M": {
                "params": "1,5M",
                "backend": "ONNX fp32",
                "size_mb": 6.07,
                "texts_encoded": 845,
                "batch_seconds": 0.71,
                "texts_per_sec_batch": 1187.0,
                "single_query_ms": 1.81,
                "speedup_vs_bertimbau_batch": 42.1,
            },
            "DoZero-7.5M": {
                "params": "7,5M",
                "backend": "ONNX fp32",
                "size_mb": 29.30,
                "texts_encoded": 845,
                "batch_seconds": 2.96,
                "texts_per_sec_batch": 285.0,
                "single_query_ms": 7.98,
                "speedup_vs_bertimbau_batch": 10.1,
            },
            "BERTimbau-base": {
                "params": "110M",
                "backend": "PyTorch fp32",
                "texts_encoded": bert_spd["texts_encoded"],
                "batch_seconds": bert_spd["batch_seconds"],
                "texts_per_sec_batch": bert_spd["texts_per_sec_batch"],
                "single_query_ms": bert_spd["single_query_ms"],
                "speedup_vs_bertimbau_batch": 1.0,
            },
        },
        "headline_probes": raw["headline_probes"],
        "unlabeled_645_agreement": {
            "total": unlab["total"],
            "consenso_todos_3": unlab["consenso_todos_3"],
            "divergentes_active_learning": int(unlab["total"] - unlab["consenso_todos_3"]),
            "consenso_pct": unlab["consenso_pct"],
        },
        "titulo_lead_counterexample": {
            "dozero_7_5m_cv5_titulo_f1": 0.683,
            "dozero_7_5m_cv5_titulo_lead_f1": 0.633,
            "tfidf_cv5_titulo_f1": 0.663,
            "tfidf_cv5_titulo_lead_f1": 0.604,
        },
    }


def run_rotulos3_suite(
    rotulos_csv: Path,
    raw_corpus_path: Path,
    cache_dir: Path | None,
    local_files_only: bool,
) -> dict[str, Any]:
    """Executa o benchmark oficial de 3 classes na divisão temporal (train=839, val=120, test=240)."""
    import torch

    torch.set_num_threads(min(8, torch.get_num_threads()))
    df = load_rotulos_3classes(rotulos_csv, raw_corpus_path)

    df_train = df[df["split"] == "train"].reset_index(drop=True)
    df_val = df[df["split"] == "val"].reset_index(drop=True)
    df_test = df[df["split"] == "test"].reset_index(drop=True)

    train_texts = build_text_column(df_train, mode="titulo")
    val_texts = build_text_column(df_val, mode="titulo")
    test_texts = build_text_column(df_test, mode="titulo")

    y_train = df_train["label"].to_numpy(dtype=int)
    y_val = df_val["label"].to_numpy(dtype=int)
    y_test = df_test["label"].to_numpy(dtype=int)

    # Conjunto combinado train + val com PredefinedSplit estritamente temporal:
    # seleção de hiperparâmetros avalia APENAS em val (0) treinando em train (-1),
    # seguida de refit automático em train+val antes da avaliação única em test.
    trainval_texts = train_texts + val_texts
    y_trainval = np.concatenate([y_train, y_val])
    temporal_val_cv = PredefinedSplit(test_fold=[-1] * len(train_texts) + [0] * len(val_texts))

    models_out: dict[str, Any] = {}
    test_preds: dict[str, np.ndarray] = {}

    # 1) Baseline lexical em produção: Léxico + VADER
    t0 = time.perf_counter()
    vader = VaderLexicoClassifier(threshold=0.05, num_classes=3).fit(train_texts, y_train)
    p_vader = vader.predict(test_texts)
    dt_vader = round(time.perf_counter() - t0, 3)
    test_preds["Léxico + VADER"] = p_vader
    models_out["Léxico + VADER"] = {
        "role": "em produção",
        "test_240": compute_detailed_metrics(
            y_test, p_vader, class_names=CLASSES_3, n_bootstrap=1000, seed=42
        ),
        "val_120_f1_macro": round(
            compute_detailed_metrics(
                y_val, vader.predict(val_texts), class_names=CLASSES_3, n_bootstrap=200, seed=42
            )["f1_macro"],
            4,
        ),
        "total_eval_seconds": dt_vader,
    }

    # 2) TF-IDF + LinearSVC
    t0 = time.perf_counter()
    svm_val = make_tfidf_svm().fit(train_texts, y_train)
    val_f1_svm = compute_detailed_metrics(
        y_val, svm_val.predict(val_texts), class_names=CLASSES_3, n_bootstrap=200, seed=42
    )["f1_macro"]
    svm_full = make_tfidf_svm().fit(trainval_texts, y_trainval)
    p_svm = svm_full.predict(test_texts)
    pr_svm = svm_full.predict_proba(test_texts)
    dt_svm = round(time.perf_counter() - t0, 2)
    test_preds["TF-IDF + LinearSVC"] = p_svm
    models_out["TF-IDF + LinearSVC"] = {
        "role": "baseline Cap. 7",
        "test_240": compute_detailed_metrics(
            y_test, p_svm, pr_svm, class_names=CLASSES_3, n_bootstrap=1000, seed=42
        ),
        "val_120_f1_macro": round(val_f1_svm, 4),
        "total_eval_seconds": dt_svm,
    }

    # 3) TF-IDF + Regressão Logística
    t0 = time.perf_counter()
    tfidf_lr = make_tfidf_logreg(cv=temporal_val_cv).fit(trainval_texts, y_trainval)
    p_lr = tfidf_lr.predict(test_texts)
    pr_lr = tfidf_lr.predict_proba(test_texts)
    dt_lr = round(time.perf_counter() - t0, 2)
    test_preds["TF-IDF + Regressão Logística"] = p_lr
    models_out["TF-IDF + Regressão Logística"] = {
        "role": "linear supervisionado",
        "best_C": float(tfidf_lr.named_steps["clf"].best_params_["C"]),
        "val_120_f1_macro": round(float(tfidf_lr.named_steps["clf"].best_score_), 4),
        "test_240": compute_detailed_metrics(
            y_test, p_lr, pr_lr, class_names=CLASSES_3, n_bootstrap=1000, seed=42
        ),
        "total_eval_seconds": dt_lr,
    }

    # 4) DoZero-1.5M e DoZero-7.5M (ONNX fp32 congelado + LogRegCV)
    enc_15 = DoZeroOnnxEncoder(
        size="1.5M", cache_dir=cache_dir, local_files_only=local_files_only
    )
    enc_75 = DoZeroOnnxEncoder(
        size="7.5M", cache_dir=cache_dir, local_files_only=local_files_only
    )

    t0 = time.perf_counter()
    emb15_trainval = enc_15.encode(trainval_texts, batch_size=32)
    emb15_test = enc_15.encode(test_texts, batch_size=32)
    dz15_clf = make_embedding_logreg_cv(cv=temporal_val_cv).fit(emb15_trainval, y_trainval)
    p_dz15 = dz15_clf.predict(emb15_test)
    pr_dz15 = dz15_clf.predict_proba(emb15_test)
    dt_dz15 = round(time.perf_counter() - t0, 2)
    test_preds["DoZero-1.5M + LogRegCV"] = p_dz15
    models_out["DoZero-1.5M + LogRegCV"] = {
        "role": "embedding ONNX 128-D",
        "best_C": float(dz15_clf.best_params_["C"]),
        "val_120_f1_macro": round(float(dz15_clf.best_score_), 4),
        "test_240": compute_detailed_metrics(
            y_test, p_dz15, pr_dz15, class_names=CLASSES_3, n_bootstrap=1000, seed=42
        ),
        "total_eval_seconds": dt_dz15,
    }

    t0 = time.perf_counter()
    emb75_trainval = enc_75.encode(trainval_texts, batch_size=32)
    emb75_test = enc_75.encode(test_texts, batch_size=32)
    dz75_clf = make_embedding_logreg_cv(cv=temporal_val_cv).fit(emb75_trainval, y_trainval)
    p_dz75 = dz75_clf.predict(emb75_test)
    pr_dz75 = dz75_clf.predict_proba(emb75_test)
    dt_dz75 = round(time.perf_counter() - t0, 2)
    test_preds["DoZero-7.5M + LogRegCV"] = p_dz75
    models_out["DoZero-7.5M + LogRegCV"] = {
        "role": "embedding ONNX 256-D",
        "best_C": float(dz75_clf.best_params_["C"]),
        "val_120_f1_macro": round(float(dz75_clf.best_score_), 4),
        "test_240": compute_detailed_metrics(
            y_test, p_dz75, pr_dz75, class_names=CLASSES_3, n_bootstrap=1000, seed=42
        ),
        "total_eval_seconds": dt_dz75,
    }

    # 5) BERTimbau (fine-tuning camadas 6-11, seleção da melhor época em val_120)
    t0 = time.perf_counter()
    bert = BertimbauClassifier(
        num_labels=3,
        cache_dir=cache_dir,
        epochs=5,
        batch_size=16,
        lr=3e-5,
        freeze_bottom_layers=6,
        seed=42,
        local_files_only=local_files_only,
    ).fit(train_texts, y_train, val_texts=val_texts, val_y=y_val)
    pr_bert = bert.predict_proba(test_texts, batch_size=32)
    p_bert = np.argmax(pr_bert, axis=1).astype(int)
    dt_bert = round(time.perf_counter() - t0, 2)
    test_preds["BERTimbau (fine-tuning)"] = p_bert
    models_out["BERTimbau (fine-tuning)"] = {
        "role": "fine-tuning 110M (camadas 6–11)",
        "best_epoch": bert.best_epoch,
        "val_120_f1_history": bert.val_f1_history,
        "val_120_f1_macro": max(bert.val_f1_history) if bert.val_f1_history else None,
        "test_240": compute_detailed_metrics(
            y_test, p_bert, pr_bert, class_names=CLASSES_3, n_bootstrap=1000, seed=42
        ),
        "total_eval_seconds": dt_bert,
        "config": {
            "model_id": BERTIMBAU_ID,
            "epochs_max": 5,
            "best_epoch": bert.best_epoch,
            "batch_size": 16,
            "lr": 3e-5,
            "max_length": 48,
            "freeze_bottom_layers": 6,
        },
    }

    pairs = [
        ("BERTimbau (fine-tuning)", "TF-IDF + Regressão Logística"),
        ("BERTimbau (fine-tuning)", "DoZero-7.5M + LogRegCV"),
        ("BERTimbau (fine-tuning)", "Léxico + VADER"),
        ("DoZero-7.5M + LogRegCV", "TF-IDF + Regressão Logística"),
        ("DoZero-7.5M + LogRegCV", "Léxico + VADER"),
        ("TF-IDF + Regressão Logística", "Léxico + VADER"),
    ]
    mcnemar_out = [
        {
            "modelo_a": ma,
            "modelo_b": mb,
            "test_240": mcnemar_test(y_test, test_preds[ma], test_preds[mb]),
        }
        for ma, mb in pairs
    ]

    # Sondas qualitativas em 3 classes nas manchetes de contexto
    probe_titles = [h["titulo"] for h in HEADLINES_3CLASSES]
    v_pred = vader.predict(probe_titles)
    v_scr = vader.predict_scores(probe_titles)
    lr_pr = tfidf_lr.predict_proba(probe_titles)
    dz_pr = dz75_clf.predict_proba(enc_75.encode(probe_titles, batch_size=16))
    bt_pr = bert.predict_proba(probe_titles, batch_size=16)

    probes_3c: list[dict[str, Any]] = []
    for idx, h in enumerate(HEADLINES_3CLASSES):
        lr_c = int(np.argmax(lr_pr[idx]))
        dz_c = int(np.argmax(dz_pr[idx]))
        bt_c = int(np.argmax(bt_pr[idx]))
        probes_3c.append(
            {
                "origem": h["origem"],
                "esperado": h["esperado"],
                "titulo": h["titulo"],
                "vader_pred": CLASSES_3[int(v_pred[idx])],
                "vader_score": round(float(v_scr[idx]), 3),
                "tfidf_logreg_pred": CLASSES_3[lr_c],
                "tfidf_logreg_conf": round(float(lr_pr[idx, lr_c]), 3),
                "dozero_7_5m_pred": CLASSES_3[dz_c],
                "dozero_7_5m_conf": round(float(dz_pr[idx, dz_c]), 3),
                "bertimbau_pred": CLASSES_3[bt_c],
                "bertimbau_conf": round(float(bt_pr[idx, bt_c]), 3),
            }
        )

    return {
        "n_total": int(len(df)),
        "splits": {
            "train": int(len(df_train)),
            "val": int(len(df_val)),
            "test": int(len(df_test)),
        },
        "classes": CLASSES_3,
        "models": models_out,
        "mcnemar": mcnemar_out,
        "headline_probes": probes_3c,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Executa benchmark reprodutível do NLP Classifier.")
    parser.add_argument(
        "--suite",
        choices=["rotulos3", "cap7", "all"],
        default="rotulos3",
        help="Qual bateria executar (padrão: rotulos3).",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=None,
        help="Diretório de cache Hugging Face / ONNX.",
    )
    parser.add_argument(
        "--local-files-only",
        action="store_true",
        help="Usa apenas pesos já cacheados localmente (sem acesso de rede).",
    )
    parser.add_argument(
        "--cap7-json",
        type=Path,
        default=None,
        help="Caminho opcional para site_models_metrics.json já medido do experimento Cap. 7.",
    )
    parser.add_argument(
        "--extra-site-dir",
        type=Path,
        default=None,
        help="Diretório site-packages auxiliar anexado ao final de sys.path (ex.: vaderSentiment).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT_DIR / "data" / "benchmarks" / "avaliacao_modelos.json",
        help="Caminho do JSON consolidado de métricas.",
    )
    args = parser.parse_args()

    if args.extra_site_dir and str(args.extra_site_dir) not in sys.path:
        sys.path.append(str(args.extra_site_dir))

    result: dict[str, Any] = {
        "protocolo": {
            "bootstrap_resamples": 1000,
            "confidence_level": 0.95,
            "mcnemar_alpha": 0.05,
            "zero_data_leakage": True,
        }
    }

    if args.suite in {"cap7", "all"}:
        result["cap7_binario"] = run_cap7_binary_suite(
            csv_path=ROOT_DIR / "data" / "raw" / "noticias.csv",
            cache_dir=args.cache_dir,
            local_files_only=args.local_files_only,
        )
    elif args.cap7_json and args.cap7_json.exists():
        result["cap7_binario"] = convert_existing_cap7_json(args.cap7_json)

    if args.suite in {"rotulos3", "all"}:
        result["rotulos_3classes"] = run_rotulos3_suite(
            rotulos_csv=ROOT_DIR / "data" / "labels" / "rotulos.csv",
            raw_corpus_path=ROOT_DIR / "data" / "raw" / "noticias_raw.csv.gz",
            cache_dir=args.cache_dir,
            local_files_only=args.local_files_only,
        )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Benchmark salvo em {args.output}")


if __name__ == "__main__":
    main()
