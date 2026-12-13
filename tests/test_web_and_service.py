"""
Testes unitários para formatação e carregamento de métricas em app/services/projeto_service.py.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.services.projeto_service import fmt_dec, fmt_int, fmt_pct, load_avaliacao


def test_formatters_pt_br() -> None:
    assert fmt_int(1199) == "1.199"
    assert fmt_int(19959) == "19.959"
    assert fmt_dec(0.6439, 3) == "0,644"
    assert fmt_dec(None, 3) == "—"
    assert fmt_pct(0.645, 1) == "64,5%"
    assert fmt_pct(None, 1) == "—"


def test_load_avaliacao_missing_file_returns_none(tmp_path: Path) -> None:
    assert load_avaliacao(tmp_path / "inexistente.json") is None


def test_load_avaliacao_parses_both_suites(tmp_path: Path) -> None:
    sample = {
        "protocolo": {"bootstrap_resamples": 1000, "zero_data_leakage": True},
        "rotulos_3classes": {
            "n_total": 1199,
            "splits": {"train": 839, "val": 120, "test": 240},
            "models": {
                "TF-IDF + Regressão Logística": {
                    "role": "linear supervisionado",
                    "val_120_f1_macro": 0.61,
                    "total_eval_seconds": 1.2,
                    "test_240": {
                        "accuracy": 0.70,
                        "f1_macro": 0.62,
                        "f1_macro_ci95": [0.55, 0.69],
                        "roc_auc": 0.80,
                        "confusion_matrix": [[20, 10, 2], [8, 130, 10], [3, 9, 48]],
                        "per_class": {
                            "Negativo": {"precision": 0.65, "recall": 0.62, "f1": 0.63, "support": 32},
                            "Neutro": {"precision": 0.87, "recall": 0.88, "f1": 0.87, "support": 148},
                            "Positivo": {"precision": 0.80, "recall": 0.80, "f1": 0.80, "support": 60},
                        },
                    },
                }
            },
            "mcnemar": [
                {
                    "modelo_a": "BERTimbau (fine-tuning)",
                    "modelo_b": "TF-IDF + Regressão Logística",
                    "test_240": {
                        "a_only_correct_b": 18,
                        "b_only_correct_c": 9,
                        "p_value": 0.1221,
                        "significant_at_0_05": False,
                    },
                }
            ],
            "headline_probes": [],
        },
        "cap7_binario": {
            "n_rotuladas": 200,
            "n_sem_rotulo": 645,
            "models": {
                "TF-IDF + LinearSVC (Cap. 7)": {
                    "oof_cv5_all200": {
                        "accuracy": 0.645,
                        "f1_macro": 0.6439,
                        "f1_macro_ci95": [0.5749, 0.7034],
                        "roc_auc": 0.6931,
                    },
                    "temporal_split": {"f1_macro": 0.605, "roc_auc": 0.6507},
                    "cap7_split": {"f1_macro": 0.596},
                    "total_eval_seconds": 0.25,
                }
            },
            "mcnemar": [],
            "cpu_speed": {},
            "headline_probes": [],
            "unlabeled_645_agreement": {
                "total": 645,
                "consenso_todos_3": 358,
                "divergentes_active_learning": 287,
                "consenso_pct": 55.5,
            },
        },
    }
    p = tmp_path / "avaliacao.json"
    p.write_text(json.dumps(sample), encoding="utf-8")

    parsed = load_avaliacao(p)
    assert parsed is not None
    assert parsed["rotulos_3classes"]["n_total_fmt"] == "1.199"
    m3 = parsed["rotulos_3classes"]["models"][0]
    assert m3["f1_macro"] == "0,620"
    assert m3["is_best"] is True
    mc = parsed["cap7_binario"]["models"][0]
    assert mc["oof_f1"] == "0,644"
    assert parsed["cap7_binario"]["agreement"]["consenso"] == 358


def test_index_page_renders_models_paper_and_updates(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    from app import create_app

    app = create_app()
    resp = app.test_client().get("/")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "DoZero: Tiny Portuguese Embedding Models Trained from Scratch" in html
    assert "arXiv:2612.13444v1" in html
    assert "Tardelli Ronan Coelho Stekel" in html
    assert "TF-IDF + LinearSVC e Regressão Logística" in html
    assert "BERTimbau" in html
    assert "Atualizações feitas no projeto" in html

