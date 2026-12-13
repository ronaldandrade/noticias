"""
Pré-processamento determinístico de texto, carregamento de datasets e divisões sem data leakage.
"""

from __future__ import annotations

import csv
import gzip
import html
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

STOPWORDS_PT_EBOOK: list[str] = [
    "e",
    "em",
    "de",
    "para",
    "com",
    "que",
    "do",
    "da",
    "no",
    "na",
    "o",
    "a",
    "as",
    "os",
]

CLASSES_3: list[str] = ["Negativo", "Neutro", "Positivo"]
LABEL_TO_ID_3: dict[str, int] = {name: idx for idx, name in enumerate(CLASSES_3)}

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")


def clean_html(raw: object) -> str:
    """Remove tags HTML, decodifica entidades e normaliza espaços."""
    if raw is None or (isinstance(raw, float) and np.isnan(raw)):
        return ""
    text = html.unescape(str(raw))
    text = _HTML_TAG_RE.sub(" ", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def build_text_column(
    df: pd.DataFrame, mode: str = "titulo", max_lead_chars: int = 350
) -> list[str]:
    """Constrói a lista de textos de entrada de forma determinística.

    Args:
        df: DataFrame contendo ao menos a coluna ``titulo`` (e ``conteudo`` para ``titulo_lead``).
        mode: ``"titulo"`` (padrão) ou ``"titulo_lead"`` (título + início do corpo limpo).
        max_lead_chars: limite de caracteres do corpo limpo quando ``mode == "titulo_lead"``.
    """
    if "titulo" not in df.columns:
        raise ValueError("DataFrame deve conter a coluna 'titulo'.")
    if mode not in {"titulo", "titulo_lead"}:
        raise ValueError(f"Modo inválido: {mode!r}. Use 'titulo' ou 'titulo_lead'.")

    titles = [clean_html(t) for t in df["titulo"].tolist()]
    if mode == "titulo":
        return titles

    if "conteudo" not in df.columns:
        raise ValueError("DataFrame deve conter a coluna 'conteudo' para mode='titulo_lead'.")

    contents = [clean_html(c)[:max_lead_chars].strip() for c in df["conteudo"].tolist()]
    return [f"{title}. {lead}" if lead else title for title, lead in zip(titles, contents)]


def load_noticias_cap7(csv_path: str | Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Carrega o dataset binário do Cap. 7 (845 notícias: 200 rotuladas + 645 sem rótulo)."""
    df = pd.read_csv(csv_path)
    required = {"id", "titulo", "data_publicacao", "sentimento"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Colunas obrigatórias ausentes no CSV: {sorted(missing)}")

    df = df.copy()
    df["data_publicacao_dt"] = pd.to_datetime(df["data_publicacao"], errors="coerce")
    df["sentimento_limpo"] = df["sentimento"].where(df["sentimento"].notna(), None)
    df["sentimento_limpo"] = df["sentimento_limpo"].map(
        lambda v: v.strip() if isinstance(v, str) and v.strip() else None
    )

    labeled = df[df["sentimento_limpo"].isin(["Positivo", "Negativo"])].copy()
    labeled["label"] = (labeled["sentimento_limpo"] == "Positivo").astype(int)
    unlabeled = df[df["sentimento_limpo"].isna()].copy()
    return labeled.reset_index(drop=True), unlabeled.reset_index(drop=True)


def load_rotulos_3classes(
    rotulos_csv_path: str | Path,
    raw_corpus_path: str | Path,
) -> pd.DataFrame:
    """Cruza ``data/labels/rotulos.csv`` (1.199 rótulos, 3 classes, split temporal oficial)
    com o corpus bruto local (``.csv.gz`` ou ``.parquet``) para recuperar os títulos.

    Verifica estritamente a ausência de vazamento temporal entre ``train``, ``val`` e ``test``.
    """
    rotulos_path = Path(rotulos_csv_path)
    corpus_path = Path(raw_corpus_path)

    with open(rotulos_path, newline="", encoding="utf-8") as f:
        rotulos_rows = list(csv.DictReader(f))
    if not rotulos_rows:
        raise ValueError(f"Nenhum rótulo encontrado em {rotulos_path}")

    target_ids = {str(r["id"]) for r in rotulos_rows}
    corpus_map: dict[str, dict[str, str]] = {}

    if corpus_path.name.endswith(".csv.gz"):
        with gzip.open(corpus_path, "rt", encoding="utf-8", newline="") as gz:
            for row in csv.DictReader(gz):
                rid = str(row.get("id", ""))
                if rid in target_ids:
                    corpus_map[rid] = {
                        "titulo": row.get("titulo") or "",
                        "conteudo": row.get("conteudo") or "",
                    }
    elif corpus_path.suffix == ".parquet":
        df_raw = pd.read_parquet(corpus_path, columns=["id", "titulo", "conteudo"])
        for row in df_raw.itertuples(index=False):
            rid = str(row.id)
            if rid in target_ids:
                corpus_map[rid] = {
                    "titulo": str(row.titulo or ""),
                    "conteudo": str(row.conteudo or ""),
                }
    else:
        with open(corpus_path, newline="", encoding="utf-8") as cf:
            for row in csv.DictReader(cf):
                rid = str(row.get("id", ""))
                if rid in target_ids:
                    corpus_map[rid] = {
                        "titulo": row.get("titulo") or "",
                        "conteudo": row.get("conteudo") or "",
                    }

    merged: list[dict[str, object]] = []
    for r in rotulos_rows:
        rid = str(r["id"])
        texto = corpus_map.get(rid)
        if not texto or not texto["titulo"].strip():
            raise ValueError(f"Título ausente no corpus local para id={rid}")
        rotulo = r["rotulo"].strip()
        if rotulo not in LABEL_TO_ID_3:
            raise ValueError(f"Rótulo inesperado {rotulo!r} para id={rid}")
        merged.append(
            {
                "id": int(rid),
                "url": r["url"],
                "fonte": r["fonte"],
                "data_publicacao": r["data_publicacao"],
                "conjunto": r["conjunto"],
                "rotulo": rotulo,
                "label": LABEL_TO_ID_3[rotulo],
                "split": r["split"].strip(),
                "titulo": texto["titulo"],
                "conteudo": texto["conteudo"],
            }
        )

    df = pd.DataFrame(merged)
    df["data_publicacao_dt"] = pd.to_datetime(df["data_publicacao"], errors="raise")

    # Garantia explícita contra data leakage temporal entre train -> val -> test
    train_max = df.loc[df["split"] == "train", "data_publicacao_dt"].max()
    val_min = df.loc[df["split"] == "val", "data_publicacao_dt"].min()
    val_max = df.loc[df["split"] == "val", "data_publicacao_dt"].max()
    test_min = df.loc[df["split"] == "test", "data_publicacao_dt"].min()
    if train_max > val_min or val_max > test_min:
        raise AssertionError(
            "Vazamento temporal detectado nos splits oficiais de rotulos.csv "
            f"(train_max={train_max}, val=[{val_min}, {val_max}], test_min={test_min})."
        )
    return df


@dataclass(frozen=True)
class SplitIndices:
    train_idx: np.ndarray
    test_idx: np.ndarray


def split_ebook_cap7(
    n_samples: int, test_size: float = 0.2, random_state: int = 42
) -> SplitIndices:
    """Reproduz exatamente o train_test_split do Capítulo 7 do e-book."""
    if n_samples < 2:
        raise ValueError("São necessários ao menos 2 exemplos para dividir treino e teste.")
    indices = np.arange(n_samples)
    train_idx, test_idx = train_test_split(
        indices, test_size=test_size, random_state=random_state
    )
    return SplitIndices(train_idx=np.asarray(train_idx), test_idx=np.asarray(test_idx))


def split_temporal(df_labeled: pd.DataFrame, test_size: float = 0.2) -> SplitIndices:
    """Divide estritamente no tempo: passado no treino, futuro no teste (zero leakage temporal)."""
    if "data_publicacao_dt" not in df_labeled.columns:
        raise ValueError("DataFrame deve conter 'data_publicacao_dt'.")
    if df_labeled["data_publicacao_dt"].isna().any():
        raise ValueError("Há datas inválidas em 'data_publicacao_dt'.")

    order = np.argsort(df_labeled["data_publicacao_dt"].to_numpy(), kind="mergesort")
    n_total = len(order)
    n_test = max(1, int(round(n_total * test_size)))
    n_train = n_total - n_test
    if n_train < 1:
        raise ValueError("Tamanho de treino insuficiente após divisão temporal.")

    train_idx = order[:n_train]
    test_idx = order[n_train:]

    max_train_dt = df_labeled.iloc[train_idx]["data_publicacao_dt"].max()
    min_test_dt = df_labeled.iloc[test_idx]["data_publicacao_dt"].min()
    if max_train_dt > min_test_dt:
        raise AssertionError(
            "Vazamento temporal detectado: data máxima de treino excede mínima de teste."
        )

    return SplitIndices(train_idx=train_idx, test_idx=test_idx)
