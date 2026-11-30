"""
Clustering module for carrier grouping
Implements carrier-specific segmentation using unsupervised learning
"""
import numpy as np
import pandas as pd
import logging
import pickle
from pathlib import Path
from typing import Dict, Tuple
from sklearn.cluster import KMeans, DBSCAN, AgglomerativeClustering
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import silhouette_score, davies_bouldin_score
from scipy.cluster.hierarchy import dendrogram, linkage
import matplotlib.pyplot as plt

from config.config import CLUSTERING_CONFIG, MODELS_DIR, get_client_paths
from database.database import db_manager
from database.models import Carrier, ClusterInfo, Claim

logger = logging.getLogger(__name__)


class CarrierClusterer:
    """Performs clustering of carriers based on their characteristics"""

    def __init__(self, algorithm='kmeans', n_clusters=5, client_id: str = 'default'):
        """
        Initialize carrier clusterer

        Args:
            algorithm: Clustering algorithm ('kmeans', 'hierarchical', 'dbscan')
            n_clusters: Number of clusters (for kmeans and hierarchical)
            client_id: Client identifier for data and model isolation
        """
        self.algorithm = algorithm
        self.n_clusters = n_clusters
        self.client_id = client_id
        self.model = None
        self.scaler = StandardScaler()
        self.cluster_labels = None
        self.feature_names = None
        self.cluster_statistics = {}
        self._models_dir = get_client_paths(client_id)['models_dir']

    def prepare_carrier_features(self, df: pd.DataFrame = None) -> pd.DataFrame:
        """
        Prepare carrier-level features for clustering

        Args:
            df: Optional DataFrame with claims data (if None, load from database)

        Returns:
            DataFrame with carrier features
        """
        logger.info("Preparing carrier features...")

        # Load data from database if not provided
        if df is None:
            with db_manager.session_scope() as session:
                claims = session.query(Claim).filter(Claim.client_id == self.client_id).all()
                df = pd.DataFrame([{
                    'carrier_name': c.carrier_name,
                    'payer_id': c.payer_id,
                    'claim_amount': c.claim_amount,
                    'denial_status': c.denial_status,
                    'denial_category': c.denial_category
                } for c in claims])

        # Aggregate by carrier
        carrier_features = df.groupby(['carrier_name', 'payer_id']).agg({
            'claim_amount': ['count', 'mean', 'std', 'sum'],
            'denial_status': lambda x: (x == 'DENIED').sum()
        }).reset_index()

        # Flatten column names
        carrier_features.columns = [
            'carrier_name', 'payer_id',
            'total_claims', 'avg_claim_amount', 'std_claim_amount', 'total_amount',
            'denied_claims'
        ]

        # Calculate denial rate
        carrier_features['denial_rate'] = (
            carrier_features['denied_claims'] / carrier_features['total_claims']
        )

        # Get denial categories distribution
        denial_cats = df.groupby(['carrier_name', 'payer_id'])['denial_category'].apply(
            lambda x: x.value_counts().to_dict()
        ).reset_index()

        carrier_features = carrier_features.merge(
            denial_cats, on=['carrier_name', 'payer_id'], how='left'
        )

        # Fill missing values
        carrier_features.fillna(0, inplace=True)

        logger.info(f"Prepared features for {len(carrier_features)} carriers")

        return carrier_features

    def select_optimal_clusters(self, X: np.ndarray, max_clusters: int = 10) -> int:
        """
        Select optimal number of clusters using silhouette score

        Args:
            X: Feature matrix
            max_clusters: Maximum number of clusters to try

        Returns:
            Optimal number of clusters
        """
        logger.info("Selecting optimal number of clusters...")

        silhouette_scores = []
        cluster_range = range(2, min(max_clusters + 1, len(X)))

        for n in cluster_range:
            kmeans = KMeans(n_clusters=n, random_state=CLUSTERING_CONFIG['random_state'])
            labels = kmeans.fit_predict(X)
            score = silhouette_score(X, labels)
            silhouette_scores.append(score)
            logger.info(f"n_clusters={n}, silhouette_score={score:.4f}")

        # Select cluster with highest silhouette score
        optimal_n = cluster_range[np.argmax(silhouette_scores)]
        logger.info(f"Optimal number of clusters: {optimal_n}")

        return optimal_n

    def fit(self, carrier_features: pd.DataFrame, features_for_clustering: list = None):
        """
        Fit clustering model

        Args:
            carrier_features: DataFrame with carrier features
            features_for_clustering: List of features to use for clustering

        Returns:
            Cluster labels
        """
        logger.info(f"Fitting {self.algorithm} clustering model...")

        # Select features
        if features_for_clustering is None:
            features_for_clustering = [
                'total_claims', 'avg_claim_amount', 'denial_rate'
            ]

        self.feature_names = features_for_clustering

        # Get feature matrix
        X = carrier_features[features_for_clustering].values

        # Scale features
        X_scaled = self.scaler.fit_transform(X)

        # Fit clustering model
        if self.algorithm == 'kmeans':
            # Optionally select optimal number of clusters
            if self.n_clusters == 'auto':
                self.n_clusters = self.select_optimal_clusters(
                    X_scaled,
                    max_clusters=CLUSTERING_CONFIG['max_clusters']
                )

            self.model = KMeans(
                n_clusters=self.n_clusters,
                random_state=CLUSTERING_CONFIG['random_state']
            )
            self.cluster_labels = self.model.fit_predict(X_scaled)

        elif self.algorithm == 'hierarchical':
            self.model = AgglomerativeClustering(
                n_clusters=self.n_clusters
            )
            self.cluster_labels = self.model.fit_predict(X_scaled)

        elif self.algorithm == 'dbscan':
            self.model = DBSCAN(eps=0.5, min_samples=5)
            self.cluster_labels = self.model.fit_predict(X_scaled)
            self.n_clusters = len(set(self.cluster_labels)) - (1 if -1 in self.cluster_labels else 0)

        else:
            raise ValueError(f"Unsupported algorithm: {self.algorithm}")

        # Calculate clustering metrics
        silhouette = silhouette_score(X_scaled, self.cluster_labels)
        davies_bouldin = davies_bouldin_score(X_scaled, self.cluster_labels)

        logger.info(f"Clustering complete. n_clusters={self.n_clusters}")
        logger.info(f"Silhouette score: {silhouette:.4f}")
        logger.info(f"Davies-Bouldin score: {davies_bouldin:.4f}")

        # Calculate cluster statistics
        self._calculate_cluster_statistics(carrier_features, X_scaled)

        return self.cluster_labels

    def _calculate_cluster_statistics(self, carrier_features: pd.DataFrame, X_scaled: np.ndarray):
        """Calculate statistics for each cluster"""
        for cluster_id in range(self.n_clusters):
            mask = self.cluster_labels == cluster_id
            cluster_data = carrier_features[mask]

            stats = {
                'n_carriers': int(mask.sum()),
                'avg_denial_rate': float(cluster_data['denial_rate'].mean()),
                'avg_total_claims': float(cluster_data['total_claims'].mean()),
                'avg_claim_amount': float(cluster_data['avg_claim_amount'].mean())
            }

            self.cluster_statistics[cluster_id] = stats
            logger.info(f"Cluster {cluster_id}: {stats}")

    def predict(self, carrier_features: pd.DataFrame) -> np.ndarray:
        """
        Predict cluster for new carriers

        Args:
            carrier_features: DataFrame with carrier features

        Returns:
            Cluster labels
        """
        X = carrier_features[self.feature_names].values
        X_scaled = self.scaler.transform(X)

        if self.algorithm in ['kmeans']:
            labels = self.model.predict(X_scaled)
        else:
            # For hierarchical and DBSCAN, we need to use fit_predict
            logger.warning(f"{self.algorithm} doesn't support prediction. Using fit_predict.")
            labels = self.model.fit_predict(X_scaled)

        return labels

    def save_model(self, filepath: Path = None):
        """Save clustering model"""
        if filepath is None:
            filepath = self._models_dir / 'carrier_clustering.pkl'

        model_data = {
            'algorithm': self.algorithm,
            'n_clusters': self.n_clusters,
            'model': self.model,
            'scaler': self.scaler,
            'feature_names': self.feature_names,
            'cluster_statistics': self.cluster_statistics
        }

        with open(filepath, 'wb') as f:
            pickle.dump(model_data, f)

        logger.info(f"Clustering model saved to {filepath}")

    def load_model(self, filepath: Path = None):
        """Load clustering model"""
        if filepath is None:
            filepath = self._models_dir / 'carrier_clustering.pkl'

        with open(filepath, 'rb') as f:
            model_data = pickle.load(f)

        self.algorithm = model_data['algorithm']
        self.n_clusters = model_data['n_clusters']
        self.model = model_data['model']
        self.scaler = model_data['scaler']
        self.feature_names = model_data['feature_names']
        self.cluster_statistics = model_data['cluster_statistics']

        logger.info(f"Clustering model loaded from {filepath}")

    def save_clusters_to_database(self, carrier_features: pd.DataFrame, cluster_labels: np.ndarray):
        """
        Save cluster assignments to database

        Args:
            carrier_features: DataFrame with carrier features
            cluster_labels: Cluster labels for each carrier
        """
        try:
            with db_manager.session_scope() as session:
                # Update carriers with cluster assignments
                for idx, row in carrier_features.iterrows():
                    carrier = session.query(Carrier).filter_by(
                        carrier_name=row['carrier_name'],
                        payer_id=row['payer_id']
                    ).first()

                    if carrier:
                        carrier.cluster_id = int(cluster_labels[idx])
                        carrier.avg_denial_rate = float(row['denial_rate'])
                        carrier.total_claims_processed = int(row['total_claims'])

                # Save cluster information
                for cluster_id, stats in self.cluster_statistics.items():
                    cluster_info = session.query(ClusterInfo).filter_by(
                        client_id=self.client_id,
                        cluster_id=cluster_id
                    ).first()

                    if cluster_info:
                        # Update existing
                        cluster_info.n_carriers = stats['n_carriers']
                        cluster_info.avg_denial_rate = stats['avg_denial_rate']
                    else:
                        # Create new
                        cluster_info = ClusterInfo(
                            client_id=self.client_id,
                            cluster_id=cluster_id,
                            cluster_name=f"Cluster_{cluster_id}",
                            n_carriers=stats['n_carriers'],
                            avg_denial_rate=stats['avg_denial_rate'],
                            silhouette_score=None  # Set from metrics
                        )
                        session.add(cluster_info)

                logger.info("Cluster assignments saved to database")

        except Exception as e:
            logger.error(f"Error saving clusters to database: {e}")
            raise

    def visualize_clusters(self, carrier_features: pd.DataFrame,
                          save_path: Path = None):
        """
        Visualize clusters

        Args:
            carrier_features: DataFrame with carrier features
            save_path: Path to save visualization
        """
        if len(self.feature_names) < 2:
            logger.warning("Need at least 2 features for visualization")
            return

        # Use first two features for 2D visualization
        X = carrier_features[self.feature_names[:2]].values
        X_scaled = self.scaler.transform(
            carrier_features[self.feature_names].values
        )[:, :2]

        plt.figure(figsize=(10, 6))
        scatter = plt.scatter(
            X_scaled[:, 0], X_scaled[:, 1],
            c=self.cluster_labels, cmap='viridis', alpha=0.6
        )
        plt.colorbar(scatter, label='Cluster')
        plt.xlabel(self.feature_names[0])
        plt.ylabel(self.feature_names[1])
        plt.title(f'Carrier Clustering ({self.algorithm})')
        plt.grid(True, alpha=0.3)

        if save_path:
            plt.savefig(save_path, dpi=300, bbox_inches='tight')
            logger.info(f"Cluster visualization saved to {save_path}")

        plt.close()


def perform_carrier_clustering(df: pd.DataFrame = None,
                               algorithm: str = None,
                               n_clusters: int = None,
                               client_id: str = 'default') -> Tuple[np.ndarray, pd.DataFrame]:
    """
    Convenience function to perform carrier clustering

    Args:
        df: Optional DataFrame with claims data
        algorithm: Clustering algorithm
        n_clusters: Number of clusters

    Returns:
        Tuple of (cluster_labels, carrier_features)
    """
    if algorithm is None:
        algorithm = CLUSTERING_CONFIG['algorithm']
    if n_clusters is None:
        n_clusters = CLUSTERING_CONFIG['n_clusters']

    # Initialize clusterer with client context
    clusterer = CarrierClusterer(algorithm=algorithm, n_clusters=n_clusters, client_id=client_id)

    # Prepare features
    carrier_features = clusterer.prepare_carrier_features(df)

    # Fit clustering
    features_for_clustering = CLUSTERING_CONFIG.get('features_for_clustering')
    cluster_labels = clusterer.fit(carrier_features, features_for_clustering)

    # Save model
    clusterer.save_model()

    # Save to database
    clusterer.save_clusters_to_database(carrier_features, cluster_labels)

    # Visualize
    clusterer.visualize_clusters(carrier_features,
                                 save_path=clusterer._models_dir / 'cluster_visualization.png')

    return cluster_labels, carrier_features
