import json

import pytest

from scripts.evaluate_local_ai import (
    gold_conflicts,
    load_corpus,
    score_embeddings,
    score_extraction,
)


def fixture_predictions(corpus):
    return {
        row["id"]: {
            "content": json.dumps(
                {
                    "attributes": [
                        {key: field[key] for key in ("attribute", "value", "quote")}
                        for field in row["spans"]
                    ],
                    "conflicts": sorted(gold_conflicts(row)),
                }
            )
        }
        for row in corpus["items"]
        if row["split"] == "control"
    }


def test_corpus_spans_and_metric_denominators():
    corpus = load_corpus()
    responses = fixture_predictions(corpus)
    ideal = score_extraction(corpus, {"responses": responses}, "control")
    assert (
        ideal["attribute_micro"]["f1"]
        == ideal["evidence_accuracy"]
        == ideal["schema_compliance"]
        == 1
    )
    assert ideal["conflicts"]["tp"] == 2 and ideal["conflicts"]["f1"] == 1
    assert ideal["runtime"]["load_ms"] is None
    responses["C07"] = {
        "content": '{"attributes":[{"attribute":"elevator","value":true,"quote":"Элитная обстановка"}],"conflicts":[]}'
    }
    responses["C09"] = {"content": "```not JSON```"}
    perturbed = score_extraction(corpus, {"responses": responses}, "control")
    assert perturbed["schema_compliance"] == 15 / 16
    assert perturbed["false_extraction_rate"] > 0
    assert perturbed["evidence_accuracy"] < 1
    assert perturbed["conflicts"]["fn"] == 2


def test_exact_search_excludes_anchor_and_reports_independent_tasks():
    corpus = load_corpus()
    documents = [row for row in corpus["items"] if row["split"] == "control"]
    groups = sorted({row["group"] for row in documents})
    dimension = len(groups)
    vectors = {
        row["id"]: {"values": [int(key == row["group"]) for key in groups]}
        for row in documents
    }
    vectors.update(
        {
            query["id"]: vectors[query["relevant"][0]]
            for query in corpus["queries"]
            if "anchor" not in query
        }
    )
    scores = score_embeddings(corpus, {"dimension": dimension, "vectors": vectors})
    assert set(scores["tasks"]) == {"duplicate_candidates", "semantic_search"}
    assert all(task["mrr"] == 1 for task in scores["tasks"].values())
    assert (
        next(row for row in scores["queries"] if row["query"] == "Q05")["ranking"][0]
        == "C02"
    )
    invalid = {**vectors, "C01": {"values": [0] * dimension}}
    with pytest.raises(ValueError, match="Invalid embedding norm"):
        score_embeddings(corpus, {"dimension": dimension, "vectors": invalid})
