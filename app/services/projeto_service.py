"""
services/projeto_service.py

Números exibidos na página de apresentação do projeto.

- Contagens do corpus: lidas do banco (ao vivo), com fallback se o banco falhar.
- Estatísticas do dataset anotado: lidas de data/labels/rotulos.csv (versionado),
  para que a página nunca diverja dos rótulos publicados.
- Resultados dos experimentos de sentimento: lidos de data/benchmarks/avaliacao_modelos.json
  (versionado), formatados no padrão brasileiro (vírgula decimal) para exibição direta.
- Números do processo de construção do dataset (funil e concordância): constantes
  registradas em docs/guia_anotacao.md, calculadas na extração de nov/2026.
"""

from __future__ import annotations

import csv
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from .. import db
from ..models import Noticia

ROOT_DIR = Path(__file__).resolve().parents[2]
ROTULOS_CSV = ROOT_DIR / "data" / "labels" / "rotulos.csv"
AVALIACAO_JSON = ROOT_DIR / "data" / "benchmarks" / "avaliacao_modelos.json"

# Funil de construção do dataset (extração de nov/2026)
FUNIL_BRUTO = 19959
FUNIL_LIMPO = 16433

# Concordância com os rótulos humanos antigos (conjunto "gold", anotação cega)
GOLD_N = 199
GOLD_ACORDO_BINARIO = 89.3
GOLD_KAPPA_BINARIO = 0.76
GOLD_N_BINARIO = 103
GOLD_DISPUTADOS = 11

FONTES = ["G1", "Exame", "InfoMoney", "UOL", "Suno", "Livecoins", "Folha"]

_ORDEM_CLASSES = ["Positivo", "Neutro", "Negativo"]
_NOMES_SPLIT = {"train": "Treino", "val": "Validação", "test": "Teste"}


def fmt_int(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def fmt_dec(val: float | None, digits: int = 3) -> str:
    if val is None:
        return "—"
    return f"{val:.{digits}f}".replace(".", ",")


def fmt_pct(val: float | None, digits: int = 1) -> str:
    if val is None:
        return "—"
    return f"{val * 100:.{digits}f}%".replace(".", ",")


def _data_br(iso: str) -> str:
    d = iso[:10].split("-")
    return f"{d[2]}/{d[1]}/{d[0]}" if len(d) == 3 else iso


def _short_model_name(name: str) -> str:
    return (
        name.replace("BERTimbau (fine-tuning)", "BERTimbau FT")
        .replace("TF-IDF + Regressão Logística", "TF-IDF + LogReg")
        .replace("DoZero-7.5M + LogRegCV", "DoZero-7.5M")
        .replace("DoZero-1.5M + LogRegCV", "DoZero-1.5M")
        .replace("TF-IDF + LinearSVC (Cap. 7)", "TF-IDF + LinearSVC")
    )


def _tag_class(label: str) -> str:
    if label == "Positivo":
        return "pos"
    if label == "Negativo":
        return "neg"
    return "neu"


@lru_cache(maxsize=1)
def _dataset() -> dict[str, Any] | None:
    try:
        with open(ROTULOS_CSV, newline="", encoding="utf-8") as f:
            linhas = list(csv.DictReader(f))
    except OSError:
        return None
    if not linhas:
        return None

    total = len(linhas)
    contagem: dict[str, int] = {}
    for r in linhas:
        contagem[r["rotulo"]] = contagem.get(r["rotulo"], 0) + 1
    classes = [
        {"nome": c, "n": contagem.get(c, 0), "pct": round(100 * contagem.get(c, 0) / total, 1)}
        for c in _ORDEM_CLASSES
    ]

    splits = []
    for chave in ("train", "val", "test"):
        grupo = [r for r in linhas if r["split"] == chave]
        if not grupo:
            continue
        datas = sorted(r["data_publicacao"] for r in grupo)
        splits.append(
            {
                "nome": _NOMES_SPLIT[chave],
                "n": len(grupo),
                "pct": round(100 * len(grupo) / total, 1),
                "ini": _data_br(datas[0]),
                "fim": _data_br(datas[-1]),
            }
        )

    return {"n": total, "classes": classes, "splits": splits}


def load_avaliacao(path: Path = AVALIACAO_JSON) -> dict[str, Any] | None:
    """Lê e formata o JSON consolidado dos benchmarks (3 classes e Cap. 7 binário)."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    out: dict[str, Any] = {"protocolo": raw.get("protocolo", {})}

    # 1) Benchmark oficial de 3 classes (rotulos.csv, teste temporal n = 240)
    r3 = raw.get("rotulos_3classes")
    if r3 and "models" in r3:
        rows_3c = []
        best_f1_3c = max(
            (m["test_240"]["f1_macro"] for m in r3["models"].values()),
            default=0.0,
        )
        for nome, info in r3["models"].items():
            t = info["test_240"]
            ci = t["f1_macro_ci95"]
            pc = t["per_class"]
            rows_3c.append(
                {
                    "nome": nome,
                    "role": info.get("role", ""),
                    "is_best": abs(t["f1_macro"] - best_f1_3c) < 1e-4,
                    "f1_macro_raw": t["f1_macro"],
                    "f1_macro": fmt_dec(t["f1_macro"], 3),
                    "ci_low": fmt_dec(ci[0], 3),
                    "ci_high": fmt_dec(ci[1], 3),
                    "ci_left_pct": round(ci[0] * 100, 1),
                    "ci_width_pct": round(max(1.5, (ci[1] - ci[0]) * 100), 1),
                    "point_pct": round(t["f1_macro"] * 100, 1),
                    "acc": fmt_pct(t["accuracy"], 1),
                    "roc_auc": fmt_dec(t.get("roc_auc"), 3),
                    "f1_pos": fmt_dec(pc["Positivo"]["f1"], 3),
                    "f1_neu": fmt_dec(pc["Neutro"]["f1"], 3),
                    "f1_neg": fmt_dec(pc["Negativo"]["f1"], 3),
                    "prec_pos": fmt_dec(pc["Positivo"]["precision"], 2),
                    "rec_pos": fmt_dec(pc["Positivo"]["recall"], 2),
                    "prec_neu": fmt_dec(pc["Neutro"]["precision"], 2),
                    "rec_neu": fmt_dec(pc["Neutro"]["recall"], 2),
                    "prec_neg": fmt_dec(pc["Negativo"]["precision"], 2),
                    "rec_neg": fmt_dec(pc["Negativo"]["recall"], 2),
                    "cm": t["confusion_matrix"],
                    "val_f1": fmt_dec(info.get("val_120_f1_macro"), 3),
                    "tempo_s": f"{fmt_dec(info.get('total_eval_seconds', 0.0), 2)} s",
                }
            )
        mcnemar_3c = [
            {
                "par": f"{_short_model_name(m['modelo_a'])} vs. {_short_model_name(m['modelo_b'])}",
                "b": m["test_240"]["a_only_correct_b"],
                "c": m["test_240"]["b_only_correct_c"],
                "p_valor": fmt_dec(m["test_240"]["p_value"], 4),
                "sig": m["test_240"]["significant_at_0_05"],
            }
            for m in r3.get("mcnemar", [])
        ]
        probes_3c = [
            {
                "origem": p["origem"],
                "titulo": p["titulo"],
                "esperado": p["esperado"],
                "esperado_cls": _tag_class(p["esperado"]),
                "vader_pred": p["vader_pred"],
                "vader_cls": _tag_class(p["vader_pred"]),
                "vader_ok": p["vader_pred"] == p["esperado"],
                "vader_score": fmt_dec(p["vader_score"], 2),
                "tfidf_pred": p["tfidf_logreg_pred"],
                "tfidf_cls": _tag_class(p["tfidf_logreg_pred"]),
                "tfidf_ok": p["tfidf_logreg_pred"] == p["esperado"],
                "tfidf_conf": fmt_dec(p["tfidf_logreg_conf"], 2),
                "dozero_pred": p["dozero_7_5m_pred"],
                "dozero_cls": _tag_class(p["dozero_7_5m_pred"]),
                "dozero_ok": p["dozero_7_5m_pred"] == p["esperado"],
                "dozero_conf": fmt_dec(p["dozero_7_5m_conf"], 2),
                "bert_pred": p["bertimbau_pred"],
                "bert_cls": _tag_class(p["bertimbau_pred"]),
                "bert_ok": p["bertimbau_pred"] == p["esperado"],
                "bert_conf": fmt_dec(p["bertimbau_conf"], 2),
            }
            for p in r3.get("headline_probes", [])
        ]
        out["rotulos_3classes"] = {
            "n_total_fmt": fmt_int(r3["n_total"]),
            "splits": r3["splits"],
            "models": rows_3c,
            "mcnemar": mcnemar_3c,
            "probes": probes_3c,
        }

    # 2) Experimento controlado binário do Cap. 7 (noticias.csv, n = 200 + 645 sem rótulo)
    c7 = raw.get("cap7_binario")
    if c7 and "models" in c7:
        ordem_c7 = [
            "TF-IDF + LinearSVC (Cap. 7)",
            "TF-IDF + Regressão Logística",
            "DoZero-7.5M + LogRegCV",
            "DoZero-1.5M + LogRegCV",
            "BERTimbau (fine-tuning)",
        ]
        nomes_ordenados = [k for k in ordem_c7 if k in c7["models"]] + [
            k for k in c7["models"] if k not in ordem_c7
        ]
        rows_c7 = []
        best_oof = max(
            (m["oof_cv5_all200"]["f1_macro"] for m in c7["models"].values()),
            default=0.0,
        )
        for nome in nomes_ordenados:
            info = c7["models"][nome]
            oof = info["oof_cv5_all200"]
            tmp = info["temporal_split"]
            sp7 = info["cap7_split"]
            ci = oof["f1_macro_ci95"]
            rows_c7.append(
                {
                    "nome": nome,
                    "is_best": abs(oof["f1_macro"] - best_oof) < 1e-3,
                    "oof_f1": fmt_dec(oof["f1_macro"], 3),
                    "ci_low": fmt_dec(ci[0], 3),
                    "ci_high": fmt_dec(ci[1], 3),
                    "oof_acc": fmt_pct(oof["accuracy"], 1),
                    "oof_auc": fmt_dec(oof.get("roc_auc"), 3),
                    "temp_f1": fmt_dec(tmp["f1_macro"], 3),
                    "temp_auc": fmt_dec(tmp.get("roc_auc"), 3),
                    "cap7_f1": fmt_dec(sp7["f1_macro"], 3),
                    "tempo_s": f"{fmt_dec(info.get('total_eval_seconds', 0.0), 2)} s",
                }
            )
        mcnemar_c7 = [
            {
                "par": f"{m['modelo_a']} vs. {m['modelo_b']}",
                "b": m["oof_200"]["a_only_correct_b"],
                "c": m["oof_200"]["b_only_correct_c"],
                "oof_p": fmt_dec(m["oof_200"]["p_value"], 4),
                "temp_p": fmt_dec(m["temporal_40"]["p_value"], 4),
                "sig": m["oof_200"]["significant_at_0_05"],
            }
            for m in c7.get("mcnemar", [])
        ]
        speed_rows = []
        bert_tps = (
            c7.get("cpu_speed", {})
            .get("BERTimbau-base", {})
            .get("texts_per_sec_batch", 28.19)
        )
        for m_nome in ("DoZero-1.5M", "DoZero-7.5M", "BERTimbau-base"):
            sp = c7.get("cpu_speed", {}).get(m_nome)
            if not sp:
                continue
            tps = float(sp["texts_per_sec_batch"])
            speedup = sp.get("speedup_vs_bertimbau_batch") or round(tps / max(bert_tps, 1e-6), 1)
            tps_str = fmt_int(round(tps)) if tps >= 100 else fmt_dec(tps, 1)
            speed_rows.append(
                {
                    "nome": m_nome,
                    "params": sp.get("params", ""),
                    "backend": sp.get("backend", ""),
                    "tps": tps_str,
                    "latency_ms": f"{fmt_dec(float(sp['single_query_ms']), 2)} ms",
                    "speedup": f"{fmt_dec(float(speedup), 1)}×",
                }
            )
        probes_c7 = [
            {
                "origem": p["origem"],
                "titulo": p["titulo"],
                "esperado": p["esperado"],
                "esperado_cls": _tag_class(p["esperado"]),
                "tfidf_pred": p["tfidf_logreg_pred"],
                "tfidf_cls": _tag_class(p["tfidf_logreg_pred"]),
                "tfidf_ok": p["tfidf_logreg_pred"] == p["esperado"],
                "tfidf_prob": fmt_dec(p["tfidf_logreg_prob"], 3),
                "dozero_pred": p["dozero_7_5m_pred"],
                "dozero_cls": _tag_class(p["dozero_7_5m_pred"]),
                "dozero_ok": p["dozero_7_5m_pred"] == p["esperado"],
                "dozero_prob": fmt_dec(p["dozero_7_5m_prob"], 3),
                "bert_pred": p["bertimbau_pred"],
                "bert_cls": _tag_class(p["bertimbau_pred"]),
                "bert_ok": p["bertimbau_pred"] == p["esperado"],
                "bert_prob": fmt_dec(p["bertimbau_prob"], 3),
            }
            for p in c7.get("headline_probes", [])
        ]
        ag = c7.get("unlabeled_645_agreement", {})
        out["cap7_binario"] = {
            "n_rotuladas": c7.get("n_rotuladas", 200),
            "n_sem_rotulo": c7.get("n_sem_rotulo", 645),
            "models": rows_c7,
            "mcnemar": mcnemar_c7,
            "cpu_speed": speed_rows,
            "probes": probes_c7,
            "agreement": {
                "total": ag.get("total", 645),
                "consenso": ag.get("consenso_todos_3", 358),
                "divergentes": ag.get("divergentes_active_learning", 287),
                "consenso_pct": fmt_dec(ag.get("consenso_pct", 55.5), 1),
                "divergentes_pct": fmt_dec(100.0 - float(ag.get("consenso_pct", 55.5)), 1),
            },
        }

    return out


def _corpus() -> dict[str, Any]:
    """Total e período do corpus, ao vivo. Falha de banco não derruba a página."""
    try:
        total = Noticia.query.count()
        ini, fim = db.session.query(
            db.func.min(Noticia.data_publicacao), db.func.max(Noticia.data_publicacao)
        ).one()
        return {
            "total": total,
            "total_fmt": fmt_int(total),
            "ini": ini.strftime("%m/%Y") if ini else None,
            "fim": fim.strftime("%m/%Y") if fim else None,
        }
    except Exception:
        db.session.rollback()
        return {"total": None, "total_fmt": "—", "ini": None, "fim": None}


def stats_projeto() -> dict[str, Any]:
    ds = _dataset()
    return {
        "corpus": _corpus(),
        "dataset": ds,
        "dataset_n_fmt": fmt_int(ds["n"]) if ds else "—",
        "funil": {
            "bruto": FUNIL_BRUTO,
            "bruto_fmt": fmt_int(FUNIL_BRUTO),
            "limpo": FUNIL_LIMPO,
            "limpo_fmt": fmt_int(FUNIL_LIMPO),
            "limpo_pct": round(100 * FUNIL_LIMPO / FUNIL_BRUTO),
            "anotado_pct": max(3, round(100 * (ds["n"] if ds else 0) / FUNIL_BRUTO)),
        },
        "gold": {
            "n": GOLD_N,
            "n_binario": GOLD_N_BINARIO,
            "acordo": str(GOLD_ACORDO_BINARIO).replace(".", ","),
            "kappa": str(GOLD_KAPPA_BINARIO).replace(".", ","),
            "disputados": GOLD_DISPUTADOS,
        },
        "fontes": FONTES,
        "avaliacao": load_avaliacao(),
    }
