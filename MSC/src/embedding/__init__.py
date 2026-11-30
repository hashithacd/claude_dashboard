"""
Embedding package for feature representation learning
"""
from embedding.embedding_network import (
    CategoricalFeatureSelector,
    EmbeddingNetwork,
    EmbeddingPipeline
)

__all__ = [
    'CategoricalFeatureSelector',
    'EmbeddingNetwork',
    'EmbeddingPipeline'
]
