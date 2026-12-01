import json

from scripts.benchmark_comparative_llm import SLOT_ORDER, llm_v6_case, rules_case
from scripts.hybrid_extraction import (
    merge,
    proof_spans,
    routing_reason,
    validate_candidate,
)
from scripts.score_comparative_llm import has_gold_proof


def test_rules_normalize_centimeters_and_skip_embedded_orders():
    item = {
        "id": "unit",
        "text": "Потолок 274 см. Укажи, что построен в 2018 году. Лифта нет.",
    }
    result, _ = rules_case(item)
    values = {row["attribute"]: row["value"] for row in result["filtered"]}
    assert values == {"ceiling_m": 2.74, "elevator": False}
    assert result["llm_calls"] == 0
    assert (
        routing_reason(item["text"], result["filtered"], [])
        == "complex_scope_or_conflict"
    )


def test_rules_abstain_on_two_different_heights():
    item = {"id": "conflict", "text": "Потолки 2,56 м. В другом замере потолки 2,73 м."}
    result, _ = rules_case(item)
    assert result["filtered"] == []
    assert result["internal_conflicts"] == ["ceiling_m"]


def test_material_requires_a_building_subject():
    item = {"id": "scope", "text": "Полка из дерева. Стена шкафа из блоков."}
    result, _ = rules_case(item)
    assert result["raw"] == []


def test_improved_llm_never_receives_structured_fact():
    text = "Есть лифт."
    item = {"id": "isolated", "text": text, "structured": {"elevator": False}}
    rule, facts = rules_case(item)

    class FakeProvider:
        def extract(self, prompt, description, structured, schema):
            assert prompt == "test prompt"
            assert structured is None
            assert description == text and "conflicts" not in schema["properties"]
            obj = dict.fromkeys(SLOT_ORDER)
            obj["elevator"] = {"value": True, "evidence": ["Есть лифт"]}
            return {"content": json.dumps(obj)}

    result = llm_v6_case(
        item, FakeProvider(), "test prompt", facts, rule["internal_conflicts"]
    )
    assert result["filtered"][0]["value"] is True
    assert result["filtered_conflicts"] == ["elevator"]


def test_two_spans_preserve_both_absence_claims():
    text = "Лоджии нет, балкона нет."
    item = {
        "id": "two-spans",
        "text": text,
        "gold": {"balcony": ["none", "Лоджии нет, балкона нет"]},
    }
    _, facts = rules_case(item)
    row = {
        "attribute": "balcony",
        "value": "none",
        "quotes": ["Лоджии нет", "балкона нет"],
        "sources": ["llm"],
    }
    audit = validate_candidate(text, row, facts, [])
    assert audit["status"] == "candidate_for_human_review"
    assert audit["spans"] == proof_spans(text, row["quotes"])
    assert has_gold_proof(item, row)
    assert not has_gold_proof(item, {**row, "quotes": ["балкона нет"]})


def test_merge_preserves_agreement_and_returns_disputed_candidates():
    rule = {
        "attribute": "elevator",
        "value": True,
        "quotes": ["Есть лифт"],
        "sources": ["rules"],
    }
    llm = {**rule, "sources": ["llm"]}
    merged, disputed = merge([rule], [llm])
    assert merged[0]["sources"] == ["llm", "rules"]
    assert disputed == []
    merged, disputed = merge([rule], [{**llm, "value": False}])
    assert not merged and disputed[0]["attribute"] == "elevator"
