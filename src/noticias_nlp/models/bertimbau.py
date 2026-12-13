"""
Fine-tuning leve e reproduzível do BERTimbau-base (neuralmind/bert-base-portuguese-cased)
para classificação de títulos financeiros em PT-BR (2 ou 3 classes).
"""

from __future__ import annotations

import copy
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from sklearn.metrics import f1_score

BERTIMBAU_ID = "neuralmind/bert-base-portuguese-cased"


class BertimbauClassifier:
    """Fine-tuning do BERTimbau-base com congelamento parcial das camadas inferiores,
    CrossEntropyLoss balanceada por classe e seleção opcional de época via validação temporal.
    """

    def __init__(
        self,
        num_labels: int = 2,
        cache_dir: str | Path | None = None,
        max_length: int = 48,
        epochs: int = 4,
        batch_size: int = 16,
        lr: float = 3e-5,
        weight_decay: float = 0.01,
        freeze_bottom_layers: int = 6,
        seed: int = 42,
        local_files_only: bool = False,
    ) -> None:
        import torch
        from transformers import AutoTokenizer

        self.num_labels = num_labels
        self.cache_dir = str(cache_dir) if cache_dir is not None else None
        self.max_length = max_length
        self.epochs = epochs
        self.batch_size = batch_size
        self.lr = lr
        self.weight_decay = weight_decay
        self.freeze_bottom_layers = freeze_bottom_layers
        self.seed = seed
        self.local_files_only = local_files_only
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.tokenizer = AutoTokenizer.from_pretrained(
            BERTIMBAU_ID,
            cache_dir=self.cache_dir,
            local_files_only=self.local_files_only,
        )
        self.model = None
        self.best_epoch: int | None = None
        self.val_f1_history: list[float] = []

    def _tokenize(self, texts: Sequence[str]):
        return self.tokenizer(
            list(texts),
            padding=True,
            truncation=True,
            max_length=self.max_length,
            return_tensors="pt",
        )

    def fit(
        self,
        texts: Sequence[str],
        y: np.ndarray,
        val_texts: Sequence[str] | None = None,
        val_y: np.ndarray | None = None,
    ) -> BertimbauClassifier:
        import torch
        from torch import nn
        from torch.utils.data import DataLoader, TensorDataset
        from transformers import (
            AutoModelForSequenceClassification,
            get_linear_schedule_with_warmup,
        )

        np.random.seed(self.seed)
        torch.manual_seed(self.seed)

        model = AutoModelForSequenceClassification.from_pretrained(
            BERTIMBAU_ID,
            num_labels=self.num_labels,
            cache_dir=self.cache_dir,
            local_files_only=self.local_files_only,
            use_safetensors=False,
        )

        if self.freeze_bottom_layers > 0:
            for p in model.bert.embeddings.parameters():
                p.requires_grad = False
            for layer in model.bert.encoder.layer[: self.freeze_bottom_layers]:
                for p in layer.parameters():
                    p.requires_grad = False

        model.to(self.device)
        enc = self._tokenize(texts)
        y_arr = np.asarray(y, dtype=int)
        labels_t = torch.tensor(y_arr, dtype=torch.long)
        ds = TensorDataset(enc["input_ids"], enc["attention_mask"], labels_t)
        gen = torch.Generator()
        gen.manual_seed(self.seed)
        loader = DataLoader(ds, batch_size=self.batch_size, shuffle=True, generator=gen)

        counts = np.bincount(y_arr, minlength=self.num_labels).astype(np.float32)
        class_weights = len(y_arr) / (float(self.num_labels) * np.clip(counts, 1.0, None))
        criterion = nn.CrossEntropyLoss(
            weight=torch.tensor(class_weights, dtype=torch.float32, device=self.device)
        )

        trainable = [p for p in model.parameters() if p.requires_grad]
        optimizer = torch.optim.AdamW(trainable, lr=self.lr, weight_decay=self.weight_decay)
        total_steps = len(loader) * self.epochs
        scheduler = get_linear_schedule_with_warmup(
            optimizer,
            num_warmup_steps=max(1, int(0.1 * total_steps)),
            num_training_steps=total_steps,
        )

        best_state = None
        best_val_f1 = -1.0
        self.val_f1_history = []

        for epoch_idx in range(1, self.epochs + 1):
            model.train()
            for input_ids, attention_mask, batch_y in loader:
                input_ids = input_ids.to(self.device)
                attention_mask = attention_mask.to(self.device)
                batch_y = batch_y.to(self.device)

                optimizer.zero_grad()
                logits = model(input_ids=input_ids, attention_mask=attention_mask).logits
                loss = criterion(logits, batch_y)
                loss.backward()
                nn.utils.clip_grad_norm_(trainable, 1.0)
                optimizer.step()
                scheduler.step()

            self.model = model
            if val_texts is not None and val_y is not None:
                val_preds = self.predict(val_texts)
                val_f1 = float(
                    f1_score(
                        np.asarray(val_y, dtype=int),
                        val_preds,
                        average="macro",
                        zero_division=0,
                    )
                )
                self.val_f1_history.append(round(val_f1, 4))
                if val_f1 > best_val_f1:
                    best_val_f1 = val_f1
                    best_state = copy.deepcopy(model.state_dict())
                    self.best_epoch = epoch_idx

        if best_state is not None:
            model.load_state_dict(best_state)
        else:
            self.best_epoch = self.epochs

        model.eval()
        self.model = model
        return self

    def predict_proba(self, texts: Sequence[str], batch_size: int = 32) -> np.ndarray:
        import torch

        if self.model is None:
            raise RuntimeError("Modelo não treinado.")
        self.model.eval()
        probs_list: list[np.ndarray] = []
        text_list = list(texts)
        with torch.no_grad():
            for start in range(0, len(text_list), batch_size):
                batch = text_list[start : start + batch_size]
                enc = self._tokenize(batch)
                logits = self.model(
                    input_ids=enc["input_ids"].to(self.device),
                    attention_mask=enc["attention_mask"].to(self.device),
                ).logits
                probs = torch.softmax(logits, dim=-1).cpu().numpy()
                probs_list.append(probs)
        return np.vstack(probs_list)

    def predict(self, texts: Sequence[str], batch_size: int = 32) -> np.ndarray:
        probs = self.predict_proba(texts, batch_size=batch_size)
        if self.num_labels == 2:
            return (probs[:, 1] >= 0.5).astype(int)
        return np.argmax(probs, axis=1).astype(int)
