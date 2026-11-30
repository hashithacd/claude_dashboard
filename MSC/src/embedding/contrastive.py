"""
Supervised Contrastive Learning for denial category embeddings.

Implements SupConLoss (Khosla et al., 2020) to produce geometrically
structured embedding spaces where same-denial-category claims cluster
together and different-category claims are pushed apart.

Standard cross-entropy (used by the base EmbeddingPipeline) optimises
only classification boundaries — it does not explicitly structure the
embedding space. SupCon directly optimises inter-class separation in the
representation space, producing more discriminative features especially
for rare denial categories.

Two-stage training:
  Stage 1 (pretrain): SupCon loss trains the encoder + projection head
  Stage 2 (finetune): CrossEntropy fine-tunes with the projection head dropped
"""
import logging
import numpy as np
from pathlib import Path
from typing import Dict, List, Optional

import tensorflow as tf
from tensorflow import keras
from tensorflow.keras import layers

from config.config import (
    CONTRASTIVE_CONFIG, EMBEDDING_CONFIG,
    PREPROCESSING_CONFIG, get_client_paths,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# SupCon loss (TensorFlow implementation)
# ---------------------------------------------------------------------------

class SupConLoss:
    """
    Supervised Contrastive Loss.

    For each anchor i, the loss pulls all positives (same denial category)
    closer while pushing all negatives (different denial category) away:

        L = -Σ_i (1/|P(i)|) Σ_{p∈P(i)} log [
                exp(z_i · z_p / τ) / Σ_{a≠i} exp(z_i · z_a / τ)
            ]

    where z are L2-normalised projection embeddings and τ is temperature.

    Reference: Khosla et al., "Supervised Contrastive Learning", NeurIPS 2020.
    """

    def __init__(self, temperature: float = None):
        self.temperature = temperature or CONTRASTIVE_CONFIG['temperature']

    def __call__(self, features: tf.Tensor, labels: tf.Tensor) -> tf.Tensor:
        """
        Compute SupCon loss.

        Args:
            features: (batch, dim) — L2-normalised projection embeddings.
            labels:   (batch,)    — integer class labels.

        Returns:
            Scalar loss tensor.
        """
        batch_size = tf.shape(features)[0]
        tau = self.temperature

        # L2 normalise (in case not already done)
        features = tf.math.l2_normalize(features, axis=1)

        # Pairwise cosine similarity matrix: (B, B)
        sim = tf.matmul(features, features, transpose_b=True) / tau

        # Numerically stable: subtract row-wise max
        sim_max = tf.reduce_max(sim, axis=1, keepdims=True)
        sim = sim - tf.stop_gradient(sim_max)

        # Build positive pair mask: 1 where same class, 0 otherwise
        labels = tf.reshape(tf.cast(labels, tf.int32), (-1, 1))
        mask_pos = tf.cast(
            tf.equal(labels, tf.transpose(labels)), tf.float32
        )                                                     # (B, B)

        # Exclude diagonal (self-pairs) from both numerator and denominator
        mask_diag = 1.0 - tf.eye(tf.cast(batch_size, tf.int32))
        mask_pos = mask_pos * mask_diag

        # Denominator: sum over all non-self pairs
        exp_sim = tf.exp(sim) * mask_diag                    # (B, B)
        log_denom = tf.math.log(
            tf.reduce_sum(exp_sim, axis=1, keepdims=True) + 1e-8
        )                                                     # (B, 1)

        # Log-probability of each positive pair
        log_prob = sim - log_denom                           # (B, B)

        # Average over positive pairs per anchor
        n_pos = tf.reduce_sum(mask_pos, axis=1)              # (B,)
        mean_log_prob_pos = tf.reduce_sum(
            mask_pos * log_prob, axis=1
        ) / (n_pos + 1e-8)                                   # (B,)

        # Mean over valid anchors (those with at least one positive)
        valid = tf.cast(n_pos > 0, tf.float32)
        loss = -tf.reduce_sum(mean_log_prob_pos * valid) / (
            tf.reduce_sum(valid) + 1e-8
        )

        return loss


# ---------------------------------------------------------------------------
# Contrastive Embedding Network
# ---------------------------------------------------------------------------

class ContrastiveEmbeddingNetwork:
    """
    EmbeddingNetwork extended with a projection head for contrastive training.

    Architecture:
        Encoder  :  Embedding lookups → Dense(256) → Dense(128) → Dense(64)
        Proj head:  Dense(128, relu) → Dense(projection_dim, L2-norm)
        Classifier: Dense(n_classes, softmax)   [only used in fine-tune stage]
    """

    def __init__(self, feature_cardinalities: Dict[str, int],
                 embedding_dim: int = 50,
                 projection_dim: int = None):
        self.feature_cardinalities = feature_cardinalities
        self.embedding_dim = embedding_dim
        self.projection_dim = projection_dim or CONTRASTIVE_CONFIG['projection_dim']
        self.encoder = None        # Full encoder model (inputs → 64-dim)
        self.proj_model = None     # inputs → projection head output (normalised)
        self.classifier = None     # Full model with softmax head (fine-tune)

    def build(self, n_classes: int):
        """Build encoder, projection head, and classifier."""
        inputs = {}
        embeddings = []

        for feat, vocab_size in self.feature_cardinalities.items():
            inp = layers.Input(shape=(1,), name=f'{feat}_input')
            inputs[feat] = inp
            emb = layers.Embedding(vocab_size, self.embedding_dim,
                                   name=f'{feat}_embedding')(inp)
            embeddings.append(layers.Flatten()(emb))

        concat = layers.Concatenate()(embeddings) if len(embeddings) > 1 else embeddings[0]

        # Shared encoder trunk
        x = layers.Dense(256, activation='relu')(concat)
        x = layers.Dropout(0.3)(x)
        x = layers.Dense(128, activation='relu')(x)
        x = layers.Dropout(0.3)(x)
        encoded = layers.Dense(64, activation='relu', name='encoder_out')(x)

        # Projection head (SupCon stage)
        proj = layers.Dense(128, activation='relu')(encoded)
        proj_norm = layers.Lambda(
            lambda v: tf.math.l2_normalize(v, axis=1),
            name='projection'
        )(proj)

        # Classifier head (fine-tune stage)
        logits = layers.Dense(n_classes, activation='softmax', name='output')(encoded)

        self.encoder = keras.Model(inputs=inputs, outputs=encoded, name='encoder')
        self.proj_model = keras.Model(inputs=inputs, outputs=proj_norm, name='projection_model')
        self.classifier = keras.Model(inputs=inputs, outputs=logits, name='classifier')

        logger.info(
            f"ContrastiveEmbeddingNetwork built — "
            f"encoder params: {self.encoder.count_params()}"
        )

    def pretrain_supcon(self, X_train: Dict, y_train: np.ndarray,
                        X_val: Dict = None, y_val: np.ndarray = None) -> None:
        """
        Stage 1: Supervised contrastive pretraining.
        Trains encoder + projection head with SupConLoss.
        """
        cfg = CONTRASTIVE_CONFIG
        supcon = SupConLoss(temperature=cfg['temperature'])
        optimizer = keras.optimizers.Adam(learning_rate=cfg['learning_rate'])

        patience = cfg['early_stopping_patience']
        best_loss = float('inf')
        wait = 0
        best_weights = None

        n = next(iter(X_train.values())).shape[0]
        batch_size = cfg['batch_size']

        logger.info("Stage 1: SupCon pretraining...")

        for epoch in range(cfg['pretrain_epochs']):
            idx = np.random.permutation(n)
            epoch_loss = 0.0
            n_batches = 0

            for start in range(0, n, batch_size):
                b = idx[start:start + batch_size]
                X_b = {k: v[b] for k, v in X_train.items()}
                y_b = tf.constant(y_train[b], dtype=tf.int32)

                with tf.GradientTape() as tape:
                    proj = self.proj_model(X_b, training=True)
                    loss = supcon(proj, y_b)

                grads = tape.gradient(loss, self.proj_model.trainable_variables)
                optimizer.apply_gradients(
                    zip(grads, self.proj_model.trainable_variables)
                )
                epoch_loss += float(loss)
                n_batches += 1

            avg = epoch_loss / max(n_batches, 1)

            if X_val is not None:
                # Mini-batch the validation loss — SupConLoss builds an O(B^2)
                # similarity matrix, so passing the full val set at once OOMs.
                n_val = next(iter(X_val.values())).shape[0]
                val_loss_sum = 0.0
                val_batches = 0
                for vs in range(0, n_val, batch_size):
                    X_vb = {k: v[vs:vs + batch_size] for k, v in X_val.items()}
                    y_vb = tf.constant(y_val[vs:vs + batch_size], dtype=tf.int32)
                    val_proj = self.proj_model(X_vb, training=False)
                    val_loss_sum += float(supcon(val_proj, y_vb))
                    val_batches += 1
                val_loss = val_loss_sum / max(val_batches, 1)
                monitor = val_loss
            else:
                monitor = avg

            if monitor < best_loss:
                best_loss = monitor
                wait = 0
                best_weights = self.proj_model.get_weights()
            else:
                wait += 1
                if wait >= patience:
                    logger.info(f"  Early stopping at epoch {epoch + 1}")
                    self.proj_model.set_weights(best_weights)
                    break

            logger.info(f"  Epoch {epoch + 1}/{cfg['pretrain_epochs']} "
                        f"loss={avg:.4f}" +
                        (f"  val_loss={val_loss:.4f}" if X_val is not None else ""))

    def finetune_classifier(self, X_train: Dict, y_train: np.ndarray,
                            X_val: Dict = None, y_val: np.ndarray = None) -> None:
        """
        Stage 2: CrossEntropy fine-tuning.
        Trains the full classifier (encoder + softmax head) from the pretrained encoder.
        """
        cfg = CONTRASTIVE_CONFIG
        self.classifier.compile(
            optimizer=keras.optimizers.Adam(learning_rate=cfg['learning_rate']),
            loss='sparse_categorical_crossentropy',
            metrics=['accuracy']
        )

        cbs = [
            keras.callbacks.EarlyStopping(
                monitor='val_loss' if X_val is not None else 'loss',
                patience=cfg['early_stopping_patience'],
                restore_best_weights=True
            ),
            keras.callbacks.ReduceLROnPlateau(factor=0.5, patience=3, min_lr=1e-6),
        ]

        val_data = (X_val, y_val) if X_val is not None else None

        logger.info("Stage 2: CrossEntropy fine-tuning...")
        self.classifier.fit(
            X_train, y_train,
            batch_size=cfg['batch_size'],
            epochs=cfg['finetune_epochs'],
            validation_data=val_data,
            callbacks=cbs,
            verbose=1
        )

    def extract_embeddings(self, X: Dict) -> np.ndarray:
        """Extract 64-dim encoder output."""
        return self.encoder.predict(X)

    def save(self, models_dir: Path) -> None:
        models_dir = Path(models_dir)
        self.classifier.save(models_dir / 'contrastive_classifier.h5')
        logger.info(f"Contrastive model saved to {models_dir}")

    def load(self, models_dir: Path) -> None:
        models_dir = Path(models_dir)
        self.classifier = keras.models.load_model(
            models_dir / 'contrastive_classifier.h5'
        )
        # Rebuild encoder reference from loaded model
        self.encoder = keras.Model(
            inputs=self.classifier.input,
            outputs=self.classifier.get_layer('encoder_out').output
        )
        logger.info(f"Contrastive model loaded from {models_dir}")


# ---------------------------------------------------------------------------
# ContrastiveEmbeddingPipeline — drop-in replacement for EmbeddingPipeline
# ---------------------------------------------------------------------------

class ContrastiveEmbeddingPipeline:
    """
    Drop-in replacement for EmbeddingPipeline using supervised contrastive pretraining.

    Usage::

        pipeline = ContrastiveEmbeddingPipeline(
            categorical_features=PREPROCESSING_CONFIG['categorical_features'],
            client_id='hospital_a'
        )
        pipeline.fit(df_train, y_train)
        embeddings = pipeline.transform(df_test)   # 64-dim per claim
    """

    def __init__(self, categorical_features: List[str],
                 embedding_dim: int = 50,
                 client_id: str = 'default'):
        from embedding.embedding_network import CategoricalFeatureSelector
        self.categorical_features = categorical_features
        self.embedding_dim = embedding_dim
        self.client_id = client_id
        self.feature_selector = CategoricalFeatureSelector(categorical_features)
        self.network = None
        paths = get_client_paths(client_id)
        self._models_dir = paths['models_dir']
        self._processed_dir = paths['processed_dir']

    def fit(self, df, target: np.ndarray, validation_split: float = 0.2) -> None:
        """Build vocabularies, then run two-stage contrastive training."""
        # Vocabulary
        self.feature_selector.build_vocabularies(
            df, min_frequency=EMBEDDING_CONFIG['min_frequency']
        )
        self.feature_selector.save_vocabularies(
            self._processed_dir / 'vocabularies.pkl'
        )

        encoded = self.feature_selector.encode_features(df)

        # Train/val split
        n = len(target)
        n_val = int(n * validation_split)
        idx = np.random.permutation(n)
        val_idx, train_idx = idx[:n_val], idx[n_val:]

        X_tr = {k: v[train_idx] for k, v in encoded.items()}
        y_tr = target[train_idx]
        X_val = {k: v[val_idx] for k, v in encoded.items()}
        y_val = target[val_idx]

        # Build and train
        n_classes = len(np.unique(target))
        self.network = ContrastiveEmbeddingNetwork(
            self.feature_selector.feature_cardinalities,
            self.embedding_dim
        )
        self.network.build(n_classes)
        self.network.pretrain_supcon(X_tr, y_tr, X_val, y_val)
        self.network.finetune_classifier(X_tr, y_tr, X_val, y_val)
        self.network.save(self._models_dir)

    def transform(self, df) -> np.ndarray:
        """Return 64-dim encoder embeddings for each row in df."""
        encoded = self.feature_selector.encode_features(df)
        return self.network.extract_embeddings(encoded)

    def load(self) -> None:
        """Load vocabularies and trained model from client paths."""
        self.feature_selector.load_vocabularies(
            self._processed_dir / 'vocabularies.pkl'
        )
        self.network = ContrastiveEmbeddingNetwork(
            self.feature_selector.feature_cardinalities,
            self.embedding_dim
        )
        self.network.load(self._models_dir)
