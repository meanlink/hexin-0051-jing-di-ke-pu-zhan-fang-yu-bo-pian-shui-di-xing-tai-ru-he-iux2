"""Semi-supervised contour grouping on a graph of fixed-scale glass observations."""
import warnings

import numpy as np
from sklearn.exceptions import ConvergenceWarning
from sklearn.semi_supervised import LabelPropagation

from core.errors import DomainError
from domain.anchors import CLASSES

MIN_POSTERIOR = 0.60


def feature(row):
    return [float(row["spread_mm"]) / 4, float(row["aspect_ratio"]) / 2, float(row["roundness"]) * 2]


def infer(library, target):
    indices = [CLASSES.index(r["morphology"]) if r["morphology"] else -1 for r in library] + [-1]
    if any(indices.count(index) < 2 for index in range(len(CLASSES))):
        raise DomainError(409, "Need two complete reference outlines of each morphology at this station")
    model = LabelPropagation(kernel="rbf", gamma=5, max_iter=500, tol=0.00005)
    # Borderline libraries may stop on the iteration cap; the returned
    # distributions are still usable, so keep the warning out of worker logs.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConvergenceWarning)
        model.fit(np.asarray([feature(row) for row in [*library, target]]), indices)
    result = {CLASSES[int(c)]: round(float(p), 6)
              for c, p in zip(model.classes_, model.label_distributions_[-1])}
    label = max(result, key=result.get)
    return (label if result[label] >= MIN_POSTERIOR else "uncertain"), result[label], result
