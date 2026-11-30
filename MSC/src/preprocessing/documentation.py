"""
Documentation module for preprocessing pipeline
Tracks preprocessing steps, transformations, and data lineage
"""
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any
import numpy as np
import pandas as pd

from config.config import PROCESSED_DATA_DIR, LOGS_DIR

logger = logging.getLogger(__name__)


class NumpyEncoder(json.JSONEncoder):
    """Custom JSON encoder for numpy types"""
    def default(self, obj):
        if isinstance(obj, (np.integer, np.int64, np.int32)):
            return int(obj)
        elif isinstance(obj, (np.floating, np.float64, np.float32)):
            return float(obj)
        elif isinstance(obj, np.ndarray):
            return obj.tolist()
        elif isinstance(obj, np.bool_):
            return bool(obj)
        elif pd.isna(obj):
            return None
        return super(NumpyEncoder, self).default(obj)


class PreprocessingDocumentation:
    """Documents preprocessing steps and data transformations"""

    def __init__(self):
        self.documentation = {
            'pipeline_id': self._generate_pipeline_id(),
            'created_at': datetime.now().isoformat(),
            'steps': [],
            'features': {},
            'statistics': {},
            'transformations': []
        }

    def _generate_pipeline_id(self):
        """Generate unique pipeline ID"""
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        return f"preprocessing_pipeline_{timestamp}"

    def add_step(self, step_name: str, description: str,
                 input_shape: tuple = None, output_shape: tuple = None,
                 parameters: Dict = None):
        """
        Document a preprocessing step

        Args:
            step_name: Name of the preprocessing step
            description: Description of what the step does
            input_shape: Shape of input data
            output_shape: Shape of output data
            parameters: Parameters used in the step
        """
        step_doc = {
            'step_number': len(self.documentation['steps']) + 1,
            'step_name': step_name,
            'description': description,
            'timestamp': datetime.now().isoformat(),
            'input_shape': input_shape,
            'output_shape': output_shape,
            'parameters': parameters or {}
        }

        self.documentation['steps'].append(step_doc)
        logger.info(f"Documented step: {step_name}")

    def add_feature(self, feature_name: str, feature_type: str,
                   description: str, source: str = None,
                   transformation: str = None):
        """
        Document a feature

        Args:
            feature_name: Name of the feature
            feature_type: Type of feature (categorical, numerical, derived)
            description: Description of the feature
            source: Source of the feature (original, engineered)
            transformation: Transformation applied to the feature
        """
        self.documentation['features'][feature_name] = {
            'type': feature_type,
            'description': description,
            'source': source,
            'transformation': transformation
        }

    def add_statistics(self, dataset_name: str, stats: Dict[str, Any]):
        """
        Document dataset statistics

        Args:
            dataset_name: Name of the dataset (train, validation, test)
            stats: Dictionary of statistics
        """
        self.documentation['statistics'][dataset_name] = {
            'timestamp': datetime.now().isoformat(),
            **stats
        }

    def add_transformation(self, transformation_name: str,
                          features_affected: List[str],
                          method: str, parameters: Dict = None):
        """
        Document a transformation

        Args:
            transformation_name: Name of the transformation
            features_affected: List of features affected
            method: Method used for transformation
            parameters: Parameters used
        """
        transformation_doc = {
            'name': transformation_name,
            'features_affected': features_affected,
            'method': method,
            'parameters': parameters or {},
            'timestamp': datetime.now().isoformat()
        }

        self.documentation['transformations'].append(transformation_doc)

    def document_data_quality(self, df, stage: str):
        """
        Document data quality metrics

        Args:
            df: DataFrame to analyze
            stage: Processing stage (raw, cleaned, processed)
        """
        quality_metrics = {
            'total_records': len(df),
            'total_features': len(df.columns),
            'missing_values': df.isnull().sum().to_dict(),
            'duplicate_records': df.duplicated().sum(),
            'data_types': df.dtypes.astype(str).to_dict()
        }

        self.add_statistics(f"{stage}_data_quality", quality_metrics)
        logger.info(f"Documented data quality for {stage} stage")

    def document_feature_distributions(self, df, numerical_features: List[str],
                                       categorical_features: List[str]):
        """
        Document feature distributions

        Args:
            df: DataFrame with features
            numerical_features: List of numerical feature names
            categorical_features: List of categorical feature names
        """
        # Numerical feature statistics
        numerical_stats = {}
        for feature in numerical_features:
            if feature in df.columns:
                numerical_stats[feature] = {
                    'mean': float(df[feature].mean()),
                    'std': float(df[feature].std()),
                    'min': float(df[feature].min()),
                    'max': float(df[feature].max()),
                    'median': float(df[feature].median()),
                    'missing_count': int(df[feature].isnull().sum())
                }

        self.add_statistics('numerical_features', numerical_stats)

        # Categorical feature statistics
        categorical_stats = {}
        for feature in categorical_features:
            if feature in df.columns:
                value_counts = df[feature].value_counts()
                categorical_stats[feature] = {
                    'unique_values': int(df[feature].nunique()),
                    'missing_count': int(df[feature].isnull().sum()),
                    'top_5_values': value_counts.head(5).to_dict(),
                    'mode': str(df[feature].mode()[0]) if len(df[feature].mode()) > 0 else None
                }

        self.add_statistics('categorical_features', categorical_stats)
        logger.info("Documented feature distributions")

    def document_target_distribution(self, y, target_name: str = 'target'):
        """
        Document target variable distribution

        Args:
            y: Target variable (Series or array)
            target_name: Name of the target variable
        """
        import pandas as pd

        if not isinstance(y, pd.Series):
            y = pd.Series(y)

        value_counts = y.value_counts()
        target_stats = {
            'name': target_name,
            'unique_classes': int(y.nunique()),
            'class_distribution': value_counts.to_dict(),
            'class_percentages': (value_counts / len(y) * 100).to_dict(),
            'imbalance_ratio': float(value_counts.max() / value_counts.min())
        }

        self.add_statistics('target_variable', target_stats)
        logger.info(f"Documented target distribution for {target_name}")

    def document_encoding(self, encoder_type: str, features: List[str],
                         encoder_classes: Dict = None):
        """
        Document encoding transformations

        Args:
            encoder_type: Type of encoder used
            features: Features that were encoded
            encoder_classes: Mapping of encoded classes
        """
        encoding_doc = {
            'encoder_type': encoder_type,
            'features_encoded': features,
            'encoder_classes': encoder_classes or {},
            'timestamp': datetime.now().isoformat()
        }

        self.documentation['transformations'].append(encoding_doc)
        logger.info(f"Documented {encoder_type} encoding for {len(features)} features")

    def save_documentation(self, filepath: Path = None):
        """
        Save documentation to JSON file

        Args:
            filepath: Path to save documentation
        """
        if filepath is None:
            pipeline_id = self.documentation['pipeline_id']
            filepath = PROCESSED_DATA_DIR / f"{pipeline_id}_documentation.json"

        # Convert Path objects to strings for JSON serialization
        filepath = Path(filepath)
        filepath.parent.mkdir(parents=True, exist_ok=True)

        with open(filepath, 'w') as f:
            json.dump(self.documentation, f, indent=2, cls=NumpyEncoder)

        logger.info(f"Documentation saved to {filepath}")
        return filepath

    def load_documentation(self, filepath: Path):
        """
        Load documentation from JSON file

        Args:
            filepath: Path to load documentation from
        """
        with open(filepath, 'r') as f:
            self.documentation = json.load(f)

        logger.info(f"Documentation loaded from {filepath}")

    def generate_report(self):
        """
        Generate a human-readable report

        Returns:
            Formatted string report
        """
        report_lines = []
        report_lines.append("=" * 80)
        report_lines.append("PREPROCESSING PIPELINE DOCUMENTATION")
        report_lines.append("=" * 80)
        report_lines.append(f"Pipeline ID: {self.documentation['pipeline_id']}")
        report_lines.append(f"Created At: {self.documentation['created_at']}")
        report_lines.append("")

        # Processing Steps
        report_lines.append("PROCESSING STEPS:")
        report_lines.append("-" * 80)
        for step in self.documentation['steps']:
            report_lines.append(f"{step['step_number']}. {step['step_name']}")
            report_lines.append(f"   Description: {step['description']}")
            if step['input_shape']:
                report_lines.append(f"   Input Shape: {step['input_shape']}")
            if step['output_shape']:
                report_lines.append(f"   Output Shape: {step['output_shape']}")
            report_lines.append("")

        # Features
        if self.documentation['features']:
            report_lines.append("FEATURES:")
            report_lines.append("-" * 80)
            for feature_name, feature_info in self.documentation['features'].items():
                report_lines.append(f"- {feature_name} ({feature_info['type']})")
                report_lines.append(f"  {feature_info['description']}")
                report_lines.append("")

        # Statistics
        if self.documentation['statistics']:
            report_lines.append("STATISTICS:")
            report_lines.append("-" * 80)
            for stat_name, stat_info in self.documentation['statistics'].items():
                report_lines.append(f"{stat_name}:")
                for key, value in stat_info.items():
                    if key != 'timestamp':
                        report_lines.append(f"  {key}: {value}")
                report_lines.append("")

        report_lines.append("=" * 80)

        report = "\n".join(report_lines)
        return report

    def save_report(self, filepath: Path = None):
        """
        Save human-readable report to text file

        Args:
            filepath: Path to save report
        """
        if filepath is None:
            pipeline_id = self.documentation['pipeline_id']
            filepath = LOGS_DIR / f"{pipeline_id}_report.txt"

        filepath = Path(filepath)
        filepath.parent.mkdir(parents=True, exist_ok=True)

        report = self.generate_report()

        with open(filepath, 'w') as f:
            f.write(report)

        logger.info(f"Report saved to {filepath}")
        return filepath
