"""
Codificador ONNX (fp32 em CPU) para os embeddings em PT-BR do DoZero (Stekel, 2026).

Implementa mean pooling mascarado seguido de normalização L2 (Eq. 3 do paper) sem
exigir PyTorch para extração de features.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from pathlib import Path

import numpy as np

DOZERO_REPOS: dict[str, str] = {
    "1.5M": "tardellirs/DoZero-Embed-PT-1.5M",
    "7.5M": "tardellirs/DoZero-Embed-PT-7.5M",
}


def mean_pool_and_normalize(
    hidden_states: np.ndarray, attention_mask: np.ndarray
) -> np.ndarray:
    """Aplica mean pooling mascarado seguido de normalização L2 (Eq. 3 do paper DoZero).

    Args:
        hidden_states: array ``(B, L, d)`` com estados ocultos finais.
        attention_mask: array ``(B, L)`` com valores binários ``{0, 1}``.

    Returns:
        Array ``(B, d)`` em float32 com norma L2 unitária por linha.
    """
    if hidden_states.ndim != 3:
        raise ValueError(
            f"hidden_states deve ser 3D (B, L, d); recebido shape={hidden_states.shape}"
        )
    if attention_mask.ndim != 2:
        raise ValueError(
            f"attention_mask deve ser 2D (B, L); recebido shape={attention_mask.shape}"
        )
    if hidden_states.shape[:2] != attention_mask.shape:
        raise ValueError(
            f"Dimensões incompatíveis: hidden_states={hidden_states.shape[:2]} "
            f"vs mask={attention_mask.shape}"
        )

    mask = attention_mask[..., None].astype(np.float32)
    denom = np.clip(mask.sum(axis=1), a_min=1e-9, a_max=None)
    pooled = (hidden_states.astype(np.float32) * mask).sum(axis=1) / denom
    norms = np.clip(np.linalg.norm(pooled, axis=1, keepdims=True), a_min=1e-12, a_max=None)
    return (pooled / norms).astype(np.float32)


class DoZeroOnnxEncoder:
    """Wrapper minimalista para a visão single-vector do DoZero via export ONNX oficial (fp32)."""

    def __init__(
        self,
        size: str = "7.5M",
        cache_dir: str | Path | None = None,
        max_length: int = 511,
        num_threads: int = 4,
        local_files_only: bool = False,
    ) -> None:
        if size not in DOZERO_REPOS:
            raise ValueError(f"Tamanho inválido: {size!r}. Opções: {sorted(DOZERO_REPOS)}")

        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from transformers import AutoTokenizer

        self.size = size
        self.repo_id = DOZERO_REPOS[size]
        self.revision = "single-vector"
        self.max_length = max_length
        self.cache_dir = str(cache_dir) if cache_dir is not None else None

        self.tokenizer = AutoTokenizer.from_pretrained(
            self.repo_id,
            revision=self.revision,
            cache_dir=self.cache_dir,
            local_files_only=local_files_only,
        )
        onnx_path = hf_hub_download(
            repo_id=self.repo_id,
            filename="onnx/model.onnx",
            revision=self.revision,
            cache_dir=self.cache_dir,
            local_files_only=local_files_only,
        )
        sess_opts = ort.SessionOptions()
        sess_opts.intra_op_num_threads = num_threads
        sess_opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            onnx_path,
            sess_options=sess_opts,
            providers=["CPUExecutionProvider"],
        )
        self.input_names = {inp.name for inp in self.session.get_inputs()}

    def encode(self, texts: Sequence[str], batch_size: int = 32) -> np.ndarray:
        """Codifica uma lista de textos em embeddings normalizados L2 (float32)."""
        if not texts:
            raise ValueError("A lista de textos não pode estar vazia.")
        clean_texts = [t if isinstance(t, str) and t.strip() else " " for t in texts]

        chunks: list[np.ndarray] = []
        for start in range(0, len(clean_texts), batch_size):
            batch = clean_texts[start : start + batch_size]
            enc = self.tokenizer(
                batch,
                padding=True,
                truncation=True,
                max_length=self.max_length,
                return_tensors="np",
            )
            feed = {
                "input_ids": enc["input_ids"].astype(np.int64),
                "attention_mask": enc["attention_mask"].astype(np.int64),
            }
            if "token_type_ids" in self.input_names and "token_type_ids" in enc:
                feed["token_type_ids"] = enc["token_type_ids"].astype(np.int64)

            hidden = self.session.run(None, feed)[0]
            emb = mean_pool_and_normalize(hidden, enc["attention_mask"])
            chunks.append(emb)

        return np.vstack(chunks)

    def benchmark_speed(self, texts: Sequence[str], batch_size: int = 32) -> dict[str, float]:
        """Mede throughput em lote e latência por consulta única na CPU atual."""
        _ = self.encode(texts[: min(8, len(texts))], batch_size=batch_size)

        t0 = time.perf_counter()
        _ = self.encode(texts, batch_size=batch_size)
        dt_batch = time.perf_counter() - t0

        sample_single = list(texts[: min(20, len(texts))])
        t1 = time.perf_counter()
        for item in sample_single:
            _ = self.encode([item], batch_size=1)
        dt_single = time.perf_counter() - t1

        return {
            "texts_encoded": float(len(texts)),
            "batch_seconds": round(dt_batch, 4),
            "texts_per_sec_batch": round(len(texts) / max(dt_batch, 1e-9), 2),
            "single_query_ms": round((dt_single / len(sample_single)) * 1000.0, 2),
        }
