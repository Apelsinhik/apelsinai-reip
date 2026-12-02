"""Compare local E5 and lexical cosine over the eight frozen synthetic queries."""

import json
import re
from collections import Counter
from time import perf_counter

from backend.reip.config import Settings
from backend.reip.embeddings import DIMENSIONS, PROFILE, E5Provider
from backend.reip.storage import ArtifactStore
from scripts.evaluate_local_ai import load_corpus, score_embeddings


def lexical_vectors(texts: dict[str, str]) -> dict:
    tokens = {
        key: Counter(re.findall(r"\w+", text.casefold())) for key, text in texts.items()
    }
    vocabulary = sorted({word for bag in tokens.values() for word in bag})
    return {
        "dimension": len(vocabulary),
        "vectors": {
            key: {"values": [weights[word] for word in vocabulary]}
            for key, weights in tokens.items()
        },
    }


def benchmark(settings: Settings) -> dict:
    corpus = load_corpus()
    docs = {
        item["id"]: item["text"]
        for item in corpus["items"]
        if item["split"] == "control"
    }
    queries = {
        item["id"]: item["text"] for item in corpus["queries"] if "anchor" not in item
    }
    with ArtifactStore(settings.data_dir).inference_slot():
        provider = E5Provider(settings.embedding_dir, settings.data_dir)
        start = perf_counter()
        indexed = provider.encode(list(docs.values()), "passage")
        index_wall = round((perf_counter() - start) * 1000, 2)
        start = perf_counter()
        searched = provider.encode(list(queries.values()), "query")
        query_wall = round((perf_counter() - start) * 1000, 2)
    vectors = dict(zip(docs, indexed.pop("vectors"), strict=True))
    vectors.update(zip(queries, searched.pop("vectors"), strict=True))
    e5 = score_embeddings(
        corpus,
        {
            "dimension": DIMENSIONS,
            "vectors": {key: {"values": value} for key, value in vectors.items()},
        },
    )
    lexical = score_embeddings(corpus, lexical_vectors(docs | queries))
    return {
        "profile": PROFILE,
        "document_count": len(docs),
        "query_count": len(queries),
        "index_vector_bytes": len(docs) * DIMENSIONS * 4,
        "index_measurements": indexed | {"wall_ms": index_wall},
        "query_measurements": searched | {"wall_ms": query_wall},
        "semantic": e5,
        "lexical": lexical,
    }


def main() -> int:
    result = benchmark(Settings.from_env())
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
