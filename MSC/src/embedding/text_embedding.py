"""
Clinical NLP text embeddings for the denial_reason field.

The denial_reason VARCHAR(255) column is completely unused by all models.
It contains semi-structured clinical denial language such as:
    "Not medically necessary per LCD L33896"
    "Missing prior authorization for CPT 27447"
    "Duplicate claim submission within 90 days"

This module encodes that text into dense vectors and appends them to the
augmented feature matrix, adding a multimodal signal to the denial classifier.

Primary backend: ClinicalBERT (emilyalsentzer/Bio_ClinicalBERT) — mean-pool
                 token embeddings → PCA projection to output_dim.
Fallback backend: TF-IDF + TruncatedSVD — used when the transformers library
                  is not installed or when running in CPU-only environments.
"""
import logging
import pickle
import numpy as np
import pandas as pd
from pathlib import Path
from typing import List, Optional

from config.config import TEXT_EMBEDDING_CONFIG

logger = logging.getLogger(__name__)


class DenialReasonEncoder:
    """
    Encode denial_reason text into fixed-size dense vectors.

    Lifecycle::

        enc = DenialReasonEncoder()
        enc.fit(df['denial_reason'])          # build vocab / load BERT
        vectors = enc.transform(df['denial_reason'])   # (n, output_dim)
        enc.save(path)
        enc.load(path)

    The encoder detects whether the transformers library is available
    and selects the appropriate backend automatically.
    """

    def __init__(self,
                 model_name: str = None,
                 output_dim: int = None,
                 max_length: int = None):
        cfg = TEXT_EMBEDDING_CONFIG
        self.model_name  = model_name  or cfg['model_name']
        self.output_dim  = output_dim  or cfg['output_dim']
        self.max_length  = max_length  or cfg['max_length']
        self.batch_size  = cfg['batch_size']

        self._mode: Optional[str] = None    # 'bert' or 'tfidf'
        self._tokenizer  = None
        self._bert       = None
        self._projection = None             # sklearn PCA (BERT → output_dim)
        self._tfidf      = None
        self._svd        = None

    # ------------------------------------------------------------------
    # Fit
    # ------------------------------------------------------------------

    def fit(self, texts: pd.Series) -> 'DenialReasonEncoder':
        """
        Fit the encoder on a Series of denial reason strings.
        Tries ClinicalBERT first; falls back to TF-IDF + SVD.
        """
        texts = self._clean(texts)

        if self._try_bert_init():
            logger.info(
                f"Fitting ClinicalBERT encoder ({self.model_name}) — "
                f"computing PCA projection to {self.output_dim} dims..."
            )
            raw = self._bert_encode(texts.tolist())
            if raw.shape[1] != self.output_dim:
                from sklearn.decomposition import PCA
                self._projection = PCA(
                    n_components=self.output_dim, random_state=42
                )
                self._projection.fit(raw)
            self._mode = 'bert'
            logger.info("ClinicalBERT encoder fitted")
        else:
            logger.info(
                f"Fitting TF-IDF + SVD encoder "
                f"(transformers not available) → {self.output_dim} dims"
            )
            from sklearn.feature_extraction.text import TfidfVectorizer
            from sklearn.decomposition import TruncatedSVD

            cfg = TEXT_EMBEDDING_CONFIG
            self._tfidf = TfidfVectorizer(
                max_features=cfg['tfidf_max_features'],
                sublinear_tf=True,
                ngram_range=(1, 2)
            )
            X = self._tfidf.fit_transform(texts)
            self._svd = TruncatedSVD(
                n_components=min(self.output_dim, X.shape[1] - 1),
                random_state=42
            )
            self._svd.fit(X)
            self._mode = 'tfidf'
            logger.info("TF-IDF + SVD encoder fitted")

        return self

    # ------------------------------------------------------------------
    # Transform
    # ------------------------------------------------------------------

    def transform(self, texts: pd.Series) -> np.ndarray:
        """
        Encode denial reason strings to (n, output_dim) float32 matrix.
        Missing values are replaced with the zero vector.
        """
        if self._mode is None:
            raise RuntimeError("Call fit() before transform()")

        texts = self._clean(texts)

        if self._mode == 'bert':
            raw = self._bert_encode(texts.tolist())
            if self._projection is not None:
                return self._projection.transform(raw).astype(np.float32)
            return raw.astype(np.float32)
        else:
            X = self._tfidf.transform(texts)
            return self._svd.transform(X).astype(np.float32)

    def fit_transform(self, texts: pd.Series) -> np.ndarray:
        return self.fit(texts).transform(texts)

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        state = {
            'mode': self._mode,
            'model_name': self.model_name,
            'output_dim': self.output_dim,
            'max_length': self.max_length,
        }

        if self._mode == 'bert':
            state['projection'] = self._projection
        else:
            state['tfidf'] = self._tfidf
            state['svd'] = self._svd

        with open(path, 'wb') as f:
            pickle.dump(state, f)
        logger.info(f"DenialReasonEncoder saved → {path}")

    def load(self, path: Path) -> 'DenialReasonEncoder':
        with open(path, 'rb') as f:
            state = pickle.load(f)

        self._mode = state['mode']
        self.model_name = state['model_name']
        self.output_dim = state['output_dim']
        self.max_length = state['max_length']

        if self._mode == 'bert':
            self._projection = state.get('projection')
            self._try_bert_init()
        else:
            self._tfidf = state['tfidf']
            self._svd = state['svd']

        logger.info(f"DenialReasonEncoder loaded ← {path}  (mode={self._mode})")
        return self

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _clean(texts: pd.Series) -> pd.Series:
        """Fill NaN and cast to str."""
        return texts.fillna('No denial reason specified').astype(str)

    def _try_bert_init(self) -> bool:
        """Attempt to load the BERT tokenizer and model. Return True on success."""
        if self._tokenizer is not None:
            return True
        try:
            from transformers import AutoTokenizer, AutoModel
            self._tokenizer = AutoTokenizer.from_pretrained(self.model_name)
            self._bert = AutoModel.from_pretrained(self.model_name)
            self._bert.eval()
            return True
        except Exception as exc:
            logger.warning(
                f"Could not load '{self.model_name}': {exc} — "
                f"falling back to TF-IDF"
            )
            return False

    def _bert_encode(self, texts: List[str]) -> np.ndarray:
        """Mean-pool token embeddings over all texts, returned as numpy array."""
        import torch

        all_embeddings = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start:start + self.batch_size]
            enc = self._tokenizer(
                batch,
                padding=True,
                truncation=True,
                max_length=self.max_length,
                return_tensors='pt'
            )
            with torch.no_grad():
                out = self._bert(**enc)

            # Attention-mask-weighted mean pooling
            mask = enc['attention_mask'].unsqueeze(-1).float()
            token_emb = out.last_hidden_state
            mean_emb = (token_emb * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1e-8)
            all_embeddings.append(mean_emb.cpu().numpy())

        return np.vstack(all_embeddings)
