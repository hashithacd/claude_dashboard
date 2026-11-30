"""
Evaluation metrics utilities
"""
import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score, precision_score, recall_score, f1_score,
    roc_auc_score, confusion_matrix, classification_report
)
from typing import Dict, List
import matplotlib.pyplot as plt
import seaborn as sns


def calculate_classification_metrics(y_true: np.ndarray, y_pred: np.ndarray,
                                     y_pred_proba: np.ndarray = None,
                                     labels: List = None) -> Dict:
    """
    Calculate comprehensive classification metrics

    Args:
        y_true: True labels
        y_pred: Predicted labels
        y_pred_proba: Predicted probabilities (optional)
        labels: Class labels (optional)

    Returns:
        Dictionary of metrics
    """
    metrics = {
        'accuracy': accuracy_score(y_true, y_pred),
        'precision_macro': precision_score(y_true, y_pred, average='macro', zero_division=0),
        'precision_weighted': precision_score(y_true, y_pred, average='weighted', zero_division=0),
        'recall_macro': recall_score(y_true, y_pred, average='macro', zero_division=0),
        'recall_weighted': recall_score(y_true, y_pred, average='weighted', zero_division=0),
        'f1_macro': f1_score(y_true, y_pred, average='macro', zero_division=0),
        'f1_weighted': f1_score(y_true, y_pred, average='weighted', zero_division=0)
    }

    # Add ROC AUC for multi-class if probabilities provided
    if y_pred_proba is not None and len(np.unique(y_true)) > 2:
        try:
            metrics['roc_auc'] = roc_auc_score(y_true, y_pred_proba, multi_class='ovr')
        except:
            pass

    return metrics


def print_classification_report(y_true: np.ndarray, y_pred: np.ndarray,
                                target_names: List[str] = None):
    """
    Print detailed classification report

    Args:
        y_true: True labels
        y_pred: Predicted labels
        target_names: Names of target classes
    """
    report = classification_report(y_true, y_pred, target_names=target_names, zero_division=0)
    print("\nClassification Report:")
    print("=" * 80)
    print(report)
    print("=" * 80)


def plot_confusion_matrix(y_true: np.ndarray, y_pred: np.ndarray,
                         labels: List[str] = None, normalize: bool = False,
                         save_path: str = None):
    """
    Plot confusion matrix

    Args:
        y_true: True labels
        y_pred: Predicted labels
        labels: Class labels
        normalize: Whether to normalize the matrix
        save_path: Path to save the plot
    """
    cm = confusion_matrix(y_true, y_pred)

    if normalize:
        cm = cm.astype('float') / cm.sum(axis=1)[:, np.newaxis]

    plt.figure(figsize=(10, 8))
    sns.heatmap(cm, annot=True, fmt='.2f' if normalize else 'd',
                cmap='Blues', xticklabels=labels, yticklabels=labels)
    plt.ylabel('True Label')
    plt.xlabel('Predicted Label')
    plt.title('Confusion Matrix' + (' (Normalized)' if normalize else ''))

    if save_path:
        plt.savefig(save_path, dpi=300, bbox_inches='tight')

    plt.close()


def calculate_per_class_metrics(y_true: np.ndarray, y_pred: np.ndarray,
                                labels: List[str] = None) -> pd.DataFrame:
    """
    Calculate metrics for each class

    Args:
        y_true: True labels
        y_pred: Predicted labels
        labels: Class labels

    Returns:
        DataFrame with per-class metrics
    """
    precision = precision_score(y_true, y_pred, average=None, zero_division=0)
    recall = recall_score(y_true, y_pred, average=None, zero_division=0)
    f1 = f1_score(y_true, y_pred, average=None, zero_division=0)

    if labels is None:
        labels = [f'Class_{i}' for i in range(len(precision))]

    metrics_df = pd.DataFrame({
        'Class': labels,
        'Precision': precision,
        'Recall': recall,
        'F1-Score': f1
    })

    return metrics_df


def calculate_financial_impact(y_true: np.ndarray, y_pred: np.ndarray,
                               claim_amounts: np.ndarray) -> Dict:
    """
    Calculate financial impact metrics

    Args:
        y_true: True denial status (1 = denied, 0 = approved)
        y_pred: Predicted denial status
        claim_amounts: Claim amount values

    Returns:
        Dictionary with financial metrics
    """
    # True Positives: Correctly predicted denials
    tp_mask = (y_true == 1) & (y_pred == 1)
    tp_amount = claim_amounts[tp_mask].sum()

    # False Negatives: Missed denials
    fn_mask = (y_true == 1) & (y_pred == 0)
    fn_amount = claim_amounts[fn_mask].sum()

    # False Positives: Incorrectly predicted denials
    fp_mask = (y_true == 0) & (y_pred == 1)
    fp_amount = claim_amounts[fp_mask].sum()

    # True Negatives: Correctly predicted approvals
    tn_mask = (y_true == 0) & (y_pred == 0)
    tn_amount = claim_amounts[tn_mask].sum()

    metrics = {
        'total_amount': claim_amounts.sum(),
        'true_denied_amount': claim_amounts[y_true == 1].sum(),
        'predicted_denied_amount': claim_amounts[y_pred == 1].sum(),
        'correctly_predicted_denial_amount': tp_amount,
        'missed_denial_amount': fn_amount,
        'false_alarm_amount': fp_amount,
        'correctly_predicted_approval_amount': tn_amount,
        'denial_prevention_rate': tp_amount / claim_amounts[y_true == 1].sum() if (y_true == 1).any() else 0
    }

    return metrics


def plot_metrics_comparison(metrics_dict: Dict[str, Dict], save_path: str = None):
    """
    Plot comparison of metrics across different models

    Args:
        metrics_dict: Dictionary mapping model names to their metrics
        save_path: Path to save the plot
    """
    metrics_df = pd.DataFrame(metrics_dict).T

    # Select key metrics
    key_metrics = ['accuracy', 'precision_weighted', 'recall_weighted', 'f1_weighted']
    metrics_to_plot = metrics_df[key_metrics] if all(m in metrics_df.columns for m in key_metrics) else metrics_df

    fig, ax = plt.subplots(figsize=(12, 6))
    metrics_to_plot.plot(kind='bar', ax=ax)
    plt.xlabel('Model')
    plt.ylabel('Score')
    plt.title('Model Performance Comparison')
    plt.xticks(rotation=45, ha='right')
    plt.legend(loc='best')
    plt.tight_layout()

    if save_path:
        plt.savefig(save_path, dpi=300, bbox_inches='tight')

    plt.close()
