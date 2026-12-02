"""CPU-only estimators in a bounded subprocess. The exchange format is JSON."""

import json
import math
import random
import sys
from collections import defaultdict
from hashlib import sha256


class StudyError(ValueError):
    """A bounded sample cannot support the requested experiment."""


def split_rows(rows, strategy, seed):
    groups = defaultdict(list)
    for index, row in enumerate(rows):
        groups[row["__group"]].append(index)
    if strategy == "spatial":
        parent = {}

        def root(key):
            parent.setdefault(key, key)
            while parent[key] != key:
                parent[key] = parent[parent[key]]
                key = parent[key]
            return key

        for indices in groups.values():
            cells = []
            for index in indices:
                row = rows[index]
                if row["__latitude"] is None or row["__longitude"] is None:
                    raise StudyError("ml_spatial_coverage")
                cells.append(
                    (
                        math.floor(row["__latitude"] * 200),
                        math.floor(row["__longitude"] * 200),
                    )
                )
            for cell in cells[1:]:
                parent[root(cell)] = root(cells[0])
        units = defaultdict(list)
        for indices in groups.values():
            row = rows[indices[0]]
            cell = (
                math.floor(row["__latitude"] * 200),
                math.floor(row["__longitude"] * 200),
            )
            units[root(cell)].extend(indices)
        ordered = list(units.values())
    elif strategy == "temporal":
        if any(not row["__observed"] for row in rows):
            raise StudyError("ml_temporal_coverage")
        spans = []
        for indices in groups.values():
            dates = [rows[index]["__observed"] for index in indices]
            spans.append((min(dates), max(dates), indices))
        ordered = []
        end = ""
        for first, last, indices in sorted(spans):
            if ordered and first <= end:
                ordered[-1].extend(indices)
            else:
                ordered.append(indices.copy())
            end = max(end, last)
    else:
        ordered = list(groups.values())
    if strategy != "temporal":
        random.Random(seed).shuffle(ordered)
    if len(ordered) < 5:
        raise StudyError("ml_split_units")
    offsets = [0]
    for indices in ordered:
        offsets.append(offsets[-1] + len(indices))
    left = min(
        range(1, len(ordered) - 1), key=lambda i: abs(offsets[i] - 0.6 * len(rows))
    )
    right = min(
        range(left + 1, len(ordered)), key=lambda i: abs(offsets[i] - 0.8 * len(rows))
    )
    splits = [
        [i for group in ordered[a:b] for i in group]
        for a, b in ((0, left), (left, right), (right, len(ordered)))
    ]
    if min(map(len, splits)) < 2:
        raise StudyError("ml_split_small")
    return splits


def _preprocess(definitions):
    from sklearn.compose import ColumnTransformer
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    numeric = [
        i for i, field in enumerate(definitions) if field["data_type"] == "number"
    ]
    categorical = [i for i in range(len(definitions)) if i not in numeric]
    transformers = []
    if numeric:
        transformers.append(
            (
                "numeric",
                make_pipeline(
                    SimpleImputer(strategy="median", keep_empty_features=True),
                    StandardScaler(),
                ),
                numeric,
            )
        )
    if categorical:
        transformers.append(
            (
                "categorical",
                make_pipeline(
                    SimpleImputer(
                        strategy="constant", fill_value="(missing)", missing_values=None
                    ),
                    OneHotEncoder(
                        handle_unknown="ignore", max_categories=20, sparse_output=False
                    ),
                ),
                categorical,
            )
        )
    return ColumnTransformer(transformers)


def _matrix(rows, definitions):
    import numpy as np

    return np.array(
        [
            [
                row[field["id"]]
                if field["data_type"] == "number" or row[field["id"]] is None
                else json.dumps(row[field["id"]], ensure_ascii=False)
                for field in definitions
            ]
            for row in rows
        ],
        dtype=object,
    )


def _transform_state(preprocess):
    output = {}
    if "numeric" in preprocess.named_transformers_:
        pipe = preprocess.named_transformers_["numeric"]
        output["numeric"] = {
            "median": pipe[0].statistics_.tolist(),
            "mean": pipe[1].mean_.tolist(),
            "scale": pipe[1].scale_.tolist(),
        }
    if "categorical" in preprocess.named_transformers_:
        encoder = preprocess.named_transformers_["categorical"][1]
        output["categorical"] = {
            "missing": "(missing)",
            "categories": [items.tolist() for items in encoder.categories_],
            "infrequent": [
                items.tolist() if items is not None else None
                for items in encoder.infrequent_categories_
            ],
        }
    return output


def _cluster(rows, matrix, definitions, command, preprocess):
    from sklearn.cluster import KMeans
    from sklearn.decomposition import PCA
    from sklearn.metrics import silhouette_score

    k, seed = command["clusters"], command["seed"]
    if len(rows) <= k:
        raise StudyError("ml_cluster_small")
    transformed = preprocess.fit_transform(matrix)
    model = KMeans(n_clusters=k, random_state=seed, n_init=10, max_iter=300).fit(
        transformed
    )
    labels = model.labels_.tolist()
    distinct = set(labels)
    if len(distinct) < k:
        raise StudyError("ml_distinct_clusters")
    profiles = []
    for label in sorted(distinct):
        members = [row for row, key in zip(rows, labels, strict=True) if key == label]
        profile = {}
        for field in definitions:
            key = field["id"]
            values = [row[key] for row in members if row[key] is not None]
            if values and field["data_type"] == "number":
                profile[key] = {"mean": sum(values) / len(values), "valid": len(values)}
            elif values:
                amounts = defaultdict(int)
                for value in values:
                    amounts[str(value)] += 1
                profile[key] = {
                    "mode": max(amounts, key=amounts.get),
                    "valid": len(values),
                }
        profiles.append({"cluster": label, "count": len(members), "features": profile})
    points = []
    if transformed.shape[1] >= 2:
        coordinates = PCA(n_components=2, svd_solver="full").fit_transform(transformed)
        sampled = sorted(
            random.Random(seed).sample(range(len(rows)), min(len(rows), 500))
        )
        points = [
            {
                "x": float(coordinates[i, 0]),
                "y": float(coordinates[i, 1]),
                "cluster": labels[i],
            }
            for i in sampled
        ]
    out = {
        "rows": len(rows),
        "inertia": model.inertia_,
        "iterations": model.n_iter_,
        "profiles": profiles,
        "points": points,
        "silhouette": float(
            silhouette_score(
                transformed, labels, sample_size=min(len(rows), 1000), random_state=seed
            )
        ),
    }
    return out, {"centers": model.cluster_centers_.tolist()}


def _regress(rows, matrix, command, preprocess):
    import numpy as np
    from sklearn.dummy import DummyRegressor
    from sklearn.linear_model import LinearRegression, Ridge
    from sklearn.metrics import (
        mean_absolute_error,
        mean_absolute_percentage_error,
        median_absolute_error,
        r2_score,
        root_mean_squared_error,
    )

    splits = split_rows(rows, command["split"], command["seed"])
    train, validation, test = splits
    actual = np.array([row["__offer"] for row in rows])
    model = {
        "dummy": DummyRegressor(),
        "linear": LinearRegression(),
        "ridge": Ridge(alpha=command["alpha"]),
    }[command["algorithm"]]
    learned = preprocess.fit_transform(matrix[train])
    model.fit(learned, actual[train])
    baseline = DummyRegressor().fit(learned, actual[train])

    def scores(target, predicted):
        return {
            "mae": mean_absolute_error(target, predicted),
            "rmse": root_mean_squared_error(target, predicted),
            "r2": r2_score(target, predicted) if np.ptp(target) > 0 else None,
            "medae": median_absolute_error(target, predicted),
            "mape_pct": 100 * mean_absolute_percentage_error(target, predicted)
            if np.all(target > 0)
            else None,
        }

    metrics, predictions = {}, []
    for phase, indices in (("validation", validation), ("test", test)):
        values = preprocess.transform(matrix[indices])
        estimate = model.predict(values)
        dummy = baseline.predict(values)
        metrics[phase] = {
            "model": scores(actual[indices], estimate),
            "dummy": scores(actual[indices], dummy),
        }
        for j, index in list(enumerate(indices))[:250]:
            predictions.append(
                {
                    "partition": phase,
                    "row": rows[index]["source_row"],
                    "actual": actual[index],
                    "prediction": estimate[j],
                    "dummy": dummy[j],
                    "residual": actual[index] - estimate[j],
                }
            )
    memberships = [[rows[i]["source_row"] for i in part] for part in splits]
    split_digest = sha256(
        json.dumps(memberships, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "rows": len(rows),
        "currency": rows[0]["__currency"],
        "metrics": metrics,
        "predictions": predictions,
        "split_id": split_digest,
        "split_counts": dict(
            zip(("train", "validation", "test"), map(len, splits), strict=True)
        ),
        "split_groups": {
            name: len({rows[i]["__group"] for i in part})
            for name, part in zip(("train", "validation", "test"), splits, strict=True)
        },
    }, (
        {"coefficients": model.coef_.tolist(), "intercept": float(model.intercept_)}
        if hasattr(model, "coef_")
        else {"constant": float(model.constant_[0][0])}
    )


def run(payload):
    import numpy
    import scipy
    import sklearn
    from threadpoolctl import threadpool_limits

    rows, definitions, command = (
        payload[key] for key in ("rows", "definitions", "command")
    )
    clustering = command["algorithm"] == "kmeans"
    eligible = [
        row
        for row in rows
        if row["__quality"] == "accepted" and (clustering or row["__offer"] is not None)
    ]
    if len(eligible) < 12:
        raise StudyError("ml_sample_small")
    if not clustering:
        currency = {row["__currency"] for row in eligible}
        if len(currency) != 1 or None in currency:
            raise StudyError("ml_single_currency")
    if any(all(row[field["id"]] is None for row in eligible) for field in definitions):
        raise StudyError("ml_feature_empty")
    preprocess = _preprocess(definitions)
    matrix = _matrix(eligible, definitions)
    with threadpool_limits(limits=2):
        if clustering:
            result, model = _cluster(eligible, matrix, definitions, command, preprocess)
        else:
            result, model = _regress(eligible, matrix, command, preprocess)
    result["excluded"] = len(rows) - len(eligible)
    return {
        "result": result,
        "state": {
            "format": "reip-estimator-json-v1",
            "model": model,
            "preprocessing": _transform_state(preprocess),
        },
        "libraries": {
            "scikit-learn": sklearn.__version__,
            "numpy": numpy.__version__,
            "scipy": scipy.__version__,
        },
    }


if __name__ == "__main__":
    try:
        response = run(json.loads(sys.stdin.buffer.read()))
    except StudyError as error:
        response = {"error": str(error)}
    sys.stdout.buffer.write(
        json.dumps(response, allow_nan=False, ensure_ascii=False).encode("utf-8")
    )
