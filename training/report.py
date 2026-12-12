import numpy as np
from sklearn.metrics import ConfusionMatrixDisplay, confusion_matrix

DISPLAY_LABELS = ("Idle / other", "Left", "Right", "Twist", "67")


def predict_labels(model, features, threshold):
    scores = model.predict_proba(features)
    return np.where(scores.max(axis=1) >= threshold, scores.argmax(axis=1), 0)


def save_confusion_matrix(truth, prediction, path, title, classes):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    display = ConfusionMatrixDisplay.from_predictions(
        truth, prediction, labels=classes, display_labels=[DISPLAY_LABELS[label] for label in classes])
    try:
        display.ax_.set_title(title)
        plt.tight_layout()
        plt.savefig(path)
    finally:
        plt.close(display.figure_)


def save_confusion_comparison(truth, variants, path, synthetic):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    count = 5 if 4 in truth or any(4 in prediction for _, _, prediction in variants) else 4
    matrices = [confusion_matrix(truth, prediction, labels=range(count)) for _, _, prediction in variants]
    maximum = max(matrix.max() for matrix in matrices)
    fig, axes = plt.subplots(1, len(variants), figsize=(5 * len(variants), 5), layout="constrained")
    try:
        for ax, (label, fitted_rows, _), matrix in zip(axes, variants, matrices):
            ConfusionMatrixDisplay(matrix, display_labels=DISPLAY_LABELS[:count]).plot(
                ax=ax, colorbar=False, im_kw={"vmin": 0, "vmax": maximum})
            ax.set_title(f"{label}\n{fitted_rows:,} training samples")
        prefix = "SYNTHETIC FIXTURE · " if synthetic else ""
        fig.suptitle(f"{prefix}Validation confusion matrices · {len(truth):,} validation samples per model")
        fig.savefig(path, dpi=150)
    finally:
        plt.close(fig)
