"""
Embedding Network for categorical features
Implements claims embedding networks for feature representation learning
"""
import numpy as np
import pandas as pd
import logging
import pickle
from pathlib import Path
from typing import Dict, List, Tuple
import tensorflow as tf
from tensorflow import keras
from tensorflow.keras import layers, Model, callbacks
from sklearn.preprocessing import LabelEncoder

from config.config import EMBEDDING_CONFIG, MODELS_DIR, PROCESSED_DATA_DIR, get_client_paths

logger = logging.getLogger(__name__)


class CategoricalFeatureSelector:
    """Selects and prepares categorical features for embedding"""

    def __init__(self, categorical_features: List[str]):
        self.categorical_features = categorical_features
        self.vocabularies = {}
        self.feature_cardinalities = {}

    def build_vocabularies(self, df: pd.DataFrame, min_frequency: int = 5):
        """
        Build vocabularies for categorical features

        Args:
            df: Input DataFrame
            min_frequency: Minimum frequency for a value to be included

        Returns:
            Dictionary of vocabularies
        """
        logger.info("Building vocabularies for categorical features...")

        for feature in self.categorical_features:
            if feature not in df.columns:
                logger.warning(f"Feature {feature} not found in DataFrame")
                continue

            # Count value frequencies
            value_counts = df[feature].value_counts()

            # Filter by minimum frequency
            frequent_values = value_counts[value_counts >= min_frequency].index.tolist()

            # Create vocabulary (including special tokens)
            vocab = ['<PAD>', '<UNK>'] + frequent_values

            self.vocabularies[feature] = vocab
            self.feature_cardinalities[feature] = len(vocab)

            logger.info(f"Feature '{feature}': vocabulary size = {len(vocab)}")

        return self.vocabularies

    def encode_features(self, df: pd.DataFrame) -> Dict[str, np.ndarray]:
        """
        Encode categorical features using vocabularies

        Args:
            df: Input DataFrame

        Returns:
            Dictionary of encoded features
        """
        encoded_features = {}

        for feature in self.categorical_features:
            if feature not in self.vocabularies:
                logger.warning(f"No vocabulary for feature {feature}")
                continue

            vocab = self.vocabularies[feature]

            # Create mapping
            value_to_idx = {val: idx for idx, val in enumerate(vocab)}

            # Encode values
            encoded = df[feature].apply(
                lambda x: value_to_idx.get(x, 1)  # 1 is <UNK>
            ).values

            encoded_features[feature] = encoded

        return encoded_features

    def save_vocabularies(self, filepath: Path = None):
        """Save vocabularies to file"""
        if filepath is None:
            filepath = PROCESSED_DATA_DIR / 'vocabularies.pkl'

        vocab_data = {
            'vocabularies': self.vocabularies,
            'feature_cardinalities': self.feature_cardinalities,
            'categorical_features': self.categorical_features
        }

        with open(filepath, 'wb') as f:
            pickle.dump(vocab_data, f)

        logger.info(f"Vocabularies saved to {filepath}")

    def load_vocabularies(self, filepath: Path = None):
        """Load vocabularies from file"""
        if filepath is None:
            filepath = PROCESSED_DATA_DIR / 'vocabularies.pkl'

        with open(filepath, 'rb') as f:
            vocab_data = pickle.load(f)

        self.vocabularies = vocab_data['vocabularies']
        self.feature_cardinalities = vocab_data['feature_cardinalities']
        self.categorical_features = vocab_data['categorical_features']

        logger.info(f"Vocabularies loaded from {filepath}")


class EmbeddingNetwork:
    """Neural network for learning feature embeddings"""

    def __init__(self, feature_cardinalities: Dict[str, int],
                 embedding_dim: int = 50):
        """
        Initialize embedding network

        Args:
            feature_cardinalities: Dictionary mapping feature names to vocabulary sizes
            embedding_dim: Dimension of embedding vectors
        """
        self.feature_cardinalities = feature_cardinalities
        self.embedding_dim = embedding_dim
        self.model = None
        self.embedding_models = {}
        self.history = None

    def build_model(self, output_dim: int):
        """
        Build embedding network model

        Args:
            output_dim: Dimension of output (number of classes)

        Returns:
            Keras Model
        """
        logger.info("Building embedding network...")

        inputs = {}
        embeddings = []

        # Create embedding layer for each categorical feature
        for feature_name, vocab_size in self.feature_cardinalities.items():
            # Input layer
            input_layer = layers.Input(shape=(1,), name=f'{feature_name}_input')
            inputs[feature_name] = input_layer

            # Embedding layer
            embedding = layers.Embedding(
                input_dim=vocab_size,
                output_dim=self.embedding_dim,
                name=f'{feature_name}_embedding'
            )(input_layer)

            # Flatten
            embedding = layers.Flatten()(embedding)
            embeddings.append(embedding)

        # Concatenate all embeddings
        if len(embeddings) > 1:
            concatenated = layers.Concatenate()(embeddings)
        else:
            concatenated = embeddings[0]

        # Dense layers
        x = layers.Dense(256, activation='relu')(concatenated)
        x = layers.Dropout(0.3)(x)
        x = layers.Dense(128, activation='relu')(x)
        x = layers.Dropout(0.3)(x)
        x = layers.Dense(64, activation='relu')(x)

        # Output layer
        output = layers.Dense(output_dim, activation='softmax', name='output')(x)

        # Create model
        model = Model(inputs=inputs, outputs=output, name='embedding_network')

        # Compile model
        model.compile(
            optimizer=keras.optimizers.Adam(learning_rate=EMBEDDING_CONFIG['learning_rate']),
            loss='sparse_categorical_crossentropy',
            metrics=['accuracy']
        )

        self.model = model
        logger.info(f"Model built with {model.count_params()} parameters")

        return model

    def train(self, X_train: Dict[str, np.ndarray], y_train: np.ndarray,
             X_val: Dict[str, np.ndarray] = None, y_val: np.ndarray = None):
        """
        Train embedding network

        Args:
            X_train: Dictionary of training features
            y_train: Training labels
            X_val: Dictionary of validation features
            y_val: Validation labels

        Returns:
            Training history
        """
        logger.info("Training embedding network...")

        # Callbacks
        callback_list = [
            callbacks.EarlyStopping(
                monitor='val_loss' if X_val is not None else 'loss',
                patience=EMBEDDING_CONFIG['early_stopping_patience'],
                restore_best_weights=True
            ),
            callbacks.ReduceLROnPlateau(
                monitor='val_loss' if X_val is not None else 'loss',
                factor=0.5,
                patience=3,
                min_lr=1e-6
            )
        ]

        # Prepare validation data
        validation_data = None
        if X_val is not None and y_val is not None:
            validation_data = (X_val, y_val)

        # Train model
        history = self.model.fit(
            X_train,
            y_train,
            batch_size=EMBEDDING_CONFIG['batch_size'],
            epochs=EMBEDDING_CONFIG['epochs'],
            validation_data=validation_data,
            callbacks=callback_list,
            verbose=1
        )

        self.history = history
        logger.info("Training complete")

        return history

    # ------------------------------------------------------------------
    # Federated Learning helpers
    # ------------------------------------------------------------------

    def get_trunk_weights(self) -> list:
        """
        Extract shared dense trunk weights (excludes output head and embedding lookups).

        The trunk is the Dense(256) → Dense(128) → Dense(64) stack whose
        weights are universal across clients and can be federated safely.
        The final Dense(n_classes) output head is client-specific and excluded.

        Returns:
            List of [kernel, bias] pairs for each trunk Dense layer.
        """
        dense_layers = [l for l in self.model.layers
                        if isinstance(l, layers.Dense)]
        trunk = dense_layers[:-1]   # exclude output head
        return [layer.get_weights() for layer in trunk]

    def set_trunk_weights(self, trunk_weights: list) -> None:
        """
        Inject global dense trunk weights received from the FL server.

        Only the shared Dense layers are updated; embedding lookup tables
        (vocab-size-dependent) and the output head (n_classes-dependent)
        remain client-specific and are never overwritten.
        """
        dense_layers = [l for l in self.model.layers
                        if isinstance(l, layers.Dense)]
        trunk = dense_layers[:-1]

        if len(trunk) != len(trunk_weights):
            raise ValueError(
                f"Trunk mismatch: model has {len(trunk)} dense layers "
                f"but received {len(trunk_weights)} weight groups."
            )

        for layer, weights in zip(trunk, trunk_weights):
            layer.set_weights(weights)

    def train_fedprox(
        self,
        X_train: Dict[str, np.ndarray],
        y_train: np.ndarray,
        X_val: Dict[str, np.ndarray] = None,
        y_val: np.ndarray = None,
        global_trunk_weights: list = None,
        n_epochs: int = 5,
        mu: float = 0.01,
    ):
        """
        Train with FedProx proximal regularization.

        Minimises:
            L_total = L_CrossEntropy(y, ŷ)
                    + (μ/2) × ||w_trunk − w_global||²

        The proximal term prevents the local model from drifting too far
        from the global trunk during local training — critical for
        non-IID hospital data distributions.

        Args:
            X_train:              Dict of encoded categorical feature arrays.
            y_train:              Integer-encoded target labels.
            X_val:                Validation features (for early stopping).
            y_val:                Validation labels.
            global_trunk_weights: Dense trunk weights from the FL server.
                                  If None, trains without the proximal term
                                  (equivalent to standard local training).
            n_epochs:             Number of local training epochs per FL round.
            mu:                   Proximal term weight (0 = standard FedAvg).

        Returns:
            self (for chaining)
        """
        import tensorflow as tf

        optimizer = keras.optimizers.Adam(
            learning_rate=EMBEDDING_CONFIG['learning_rate']
        )
        loss_fn = keras.losses.SparseCategoricalCrossentropy()

        # Identify trunk Dense layers (shared with server)
        dense_layers = [l for l in self.model.layers
                        if isinstance(l, layers.Dense)]
        trunk_layers = dense_layers[:-1]   # exclude output head

        # Convert global weights to TF constants once (avoids per-batch conversion)
        global_tensors = None
        if global_trunk_weights is not None and mu > 0:
            global_tensors = [
                [tf.constant(w, dtype=tf.float32) for w in layer_w]
                for layer_w in global_trunk_weights
            ]

        # Early-stopping state
        patience = EMBEDDING_CONFIG['early_stopping_patience']
        patience_count = 0
        best_val_loss = float('inf')
        best_weights = None

        n_samples = next(iter(X_train.values())).shape[0]
        batch_size = EMBEDDING_CONFIG['batch_size']

        for epoch in range(n_epochs):
            # Shuffle indices each epoch
            indices = np.random.permutation(n_samples)
            epoch_loss = 0.0
            n_batches = 0

            for start in range(0, n_samples, batch_size):
                batch_idx = indices[start:start + batch_size]
                X_batch = {k: v[batch_idx] for k, v in X_train.items()}
                y_batch = y_train[batch_idx]

                with tf.GradientTape() as tape:
                    predictions = self.model(X_batch, training=True)
                    ce_loss = loss_fn(y_batch, predictions)

                    # Proximal term: (μ/2) × ||w_local − w_global||²
                    prox = tf.constant(0.0)
                    if global_tensors is not None:
                        for t_layer, g_layer in zip(trunk_layers, global_tensors):
                            for w_local, w_global in zip(
                                t_layer.trainable_variables, g_layer
                            ):
                                prox += tf.reduce_sum(tf.square(w_local - w_global))
                        prox = (mu / 2.0) * prox

                    total_loss = ce_loss + prox

                grads = tape.gradient(total_loss, self.model.trainable_variables)
                optimizer.apply_gradients(
                    zip(grads, self.model.trainable_variables)
                )
                epoch_loss += float(total_loss)
                n_batches += 1

            avg_loss = epoch_loss / max(n_batches, 1)

            # Validation + early stopping
            if X_val is not None and y_val is not None:
                val_pred = self.model(X_val, training=False)
                val_loss = float(loss_fn(y_val, val_pred))

                if val_loss < best_val_loss:
                    best_val_loss = val_loss
                    patience_count = 0
                    best_weights = self.model.get_weights()
                else:
                    patience_count += 1
                    if patience_count >= patience:
                        logger.info(
                            f"FedProx early stopping at epoch {epoch + 1} "
                            f"(val_loss={val_loss:.4f})"
                        )
                        self.model.set_weights(best_weights)
                        break

                logger.info(
                    f"FedProx epoch {epoch + 1}/{n_epochs} — "
                    f"loss={avg_loss:.4f}  val_loss={val_loss:.4f}"
                )
            else:
                logger.info(
                    f"FedProx epoch {epoch + 1}/{n_epochs} — loss={avg_loss:.4f}"
                )

        return self

    # ------------------------------------------------------------------
    # Embedding extraction
    # ------------------------------------------------------------------

    def extract_embeddings(self, X: Dict[str, np.ndarray]) -> np.ndarray:
        """
        Extract learned embeddings for input data

        Args:
            X: Dictionary of input features

        Returns:
            Numpy array of embeddings
        """
        # Get output of the layer before final classification
        embedding_model = Model(
            inputs=self.model.input,
            outputs=self.model.get_layer(index=-2).output
        )

        embeddings = embedding_model.predict(X)

        return embeddings

    def get_feature_embeddings(self) -> Dict[str, np.ndarray]:
        """
        Get learned embedding weights for each feature

        Returns:
            Dictionary mapping feature names to embedding weights
        """
        feature_embeddings = {}

        for feature_name in self.feature_cardinalities.keys():
            embedding_layer = self.model.get_layer(f'{feature_name}_embedding')
            weights = embedding_layer.get_weights()[0]
            feature_embeddings[feature_name] = weights

        return feature_embeddings

    def save_model(self, filepath: Path = None):
        """Save model to file"""
        if filepath is None:
            filepath = MODELS_DIR / 'embedding_network.h5'

        self.model.save(filepath)
        logger.info(f"Model saved to {filepath}")

        # Save embedding weights separately
        embeddings_path = filepath.parent / f"{filepath.stem}_embeddings.pkl"
        feature_embeddings = self.get_feature_embeddings()

        with open(embeddings_path, 'wb') as f:
            pickle.dump(feature_embeddings, f)

        logger.info(f"Feature embeddings saved to {embeddings_path}")

    def load_model(self, filepath: Path = None):
        """Load model from file"""
        if filepath is None:
            filepath = MODELS_DIR / 'embedding_network.h5'

        self.model = keras.models.load_model(filepath)
        logger.info(f"Model loaded from {filepath}")


class EmbeddingPipeline:
    """Complete pipeline for embedding-based feature learning"""

    def __init__(self, categorical_features: List[str], embedding_dim: int = 50,
                 client_id: str = 'default'):
        self.categorical_features = categorical_features
        self.embedding_dim = embedding_dim
        self.client_id = client_id
        self.feature_selector = CategoricalFeatureSelector(categorical_features)
        self.embedding_network = None
        paths = get_client_paths(client_id)
        self._models_dir = paths['models_dir']
        self._processed_dir = paths['processed_dir']

    def fit(self, df: pd.DataFrame, target: np.ndarray, validation_split: float = 0.2):
        """
        Fit embedding pipeline

        Args:
            df: Input DataFrame with categorical features
            target: Target labels
            validation_split: Validation split ratio

        Returns:
            Training history
        """
        # Step 1: Build vocabularies
        min_freq = EMBEDDING_CONFIG['min_frequency']
        self.feature_selector.build_vocabularies(df, min_frequency=min_freq)

        # Step 2: Encode features
        encoded_features = self.feature_selector.encode_features(df)

        # Step 3: Split data
        n_samples = len(target)
        n_val = int(n_samples * validation_split)

        # Create train/val split
        indices = np.arange(n_samples)
        np.random.shuffle(indices)

        train_indices = indices[n_val:]
        val_indices = indices[:n_val]

        X_train = {name: features[train_indices] for name, features in encoded_features.items()}
        y_train = target[train_indices]

        X_val = {name: features[val_indices] for name, features in encoded_features.items()}
        y_val = target[val_indices]

        # Step 4: Build and train embedding network
        n_classes = len(np.unique(target))
        self.embedding_network = EmbeddingNetwork(
            self.feature_selector.feature_cardinalities,
            self.embedding_dim
        )

        self.embedding_network.build_model(output_dim=n_classes)

        history = self.embedding_network.train(X_train, y_train, X_val, y_val)

        # Step 5: Save components to client-specific paths
        self.feature_selector.save_vocabularies(self._processed_dir / 'vocabularies.pkl')
        self.embedding_network.save_model(self._models_dir / 'embedding_network.h5')

        return history

    def transform(self, df: pd.DataFrame) -> np.ndarray:
        """
        Transform data using learned embeddings

        Args:
            df: Input DataFrame

        Returns:
            Embedding vectors
        """
        # Encode features
        encoded_features = self.feature_selector.encode_features(df)

        # Extract embeddings
        embeddings = self.embedding_network.extract_embeddings(encoded_features)

        return embeddings

    def fit_transform(self, df: pd.DataFrame, target: np.ndarray) -> np.ndarray:
        """
        Fit and transform in one step

        Args:
            df: Input DataFrame
            target: Target labels

        Returns:
            Embedding vectors
        """
        self.fit(df, target)
        return self.transform(df)

    def load(self):
        """Load saved vocabularies and embedding network from client-specific paths."""
        self.feature_selector.load_vocabularies(self._processed_dir / 'vocabularies.pkl')
        self.embedding_network = EmbeddingNetwork(
            self.feature_selector.feature_cardinalities,
            self.embedding_dim
        )
        self.embedding_network.load_model(self._models_dir / 'embedding_network.h5')
        logger.info(f"Embedding pipeline loaded for client '{self.client_id}'")
