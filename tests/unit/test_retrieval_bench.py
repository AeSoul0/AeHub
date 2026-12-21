"""
@file tests/unit/test_retrieval_bench.py
@description Z7 (ADR-068): the retrieval benchmark of the document search and
the light stem of the lexical ranking. The benchmark passes its floors on
the committed corpus, the gate catches a drop, a lost question and a
citation to the wrong place, and the stem matches word forms the same way
in Python and in the PostgreSQL query.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.evaluation import retrieval
from app.memory.store import stem, stemmed_terms, ts_query_text

ROOT = Path(__file__).resolve().parents[2]


def test_the_corpus_passes_the_committed_baseline():
    report = retrieval.run_bench()
    baseline = json.loads((ROOT / "evals" / "retrieval_baseline.json").read_text(encoding="utf-8"))

    assert retrieval.compare(report, baseline) == []
    assert report["metrics"]["questions"] == len(retrieval.load_questions())


def test_the_gate_catches_a_drop_and_a_lost_question():
    baseline = {
        "metrics": {"recall_at_5": 1.0, "recall_at_1": 1.0, "mrr": 1.0, "citation_accuracy": 1.0},
        "questions": [{"id": "a", "found": True}],
    }
    report = {
        "metrics": {"recall_at_5": 0.95, "recall_at_1": 1.0, "mrr": 1.0, "citation_accuracy": 0.5},
        "questions": [{"id": "a", "rank": None}],
    }

    problems = retrieval.compare(report, baseline)

    assert any(problem.startswith("recall_at_5 regressed") for problem in problems)
    assert any(problem.startswith("citation_accuracy below the floor") for problem in problems)
    assert any("['a']" in problem for problem in problems)


def test_a_citation_to_the_wrong_place_is_wrong(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    # Two chunks: the question's words are in the first, the answer in the second.
    first = "\n".join(["Garage notes: the garage door code."] + ["filler line about tools"] * 60)
    second = "\n".join(["The code itself is 4417."] + ["other filler about paint"] * 10)
    (corpus / "garage.md").write_text(first + "\n" + second, encoding="utf-8")
    questions = [{"id": "code", "question": "garage door code", "path": "garage.md", "answer": "4417"}]

    report = retrieval.run_bench(questions, corpus=corpus)

    assert report["questions"][0]["rank"] == 1
    assert report["questions"][0]["citation_correct"] is False
    assert report["metrics"]["citation_accuracy"] == 0.0


def test_a_question_must_name_a_file_of_the_corpus(tmp_path):
    path = tmp_path / "questions.json"
    path.write_text(json.dumps([{"id": "x", "question": "q", "path": "nowhere.md", "answer": "a"}]))

    with pytest.raises(ValueError):
        retrieval.load_questions(path)


def test_the_stem_joins_word_forms():
    assert stem("rimborso") == stem("rimborsano") == stem("rimborsi") == "rimbo"
    assert stem("visita") == stem("visite")
    assert stem("casa") == "casa"
    assert stemmed_terms(["rimborso", "rimborsano", "casa"]) == ["rimbo", "casa"]


def test_the_postgres_query_matches_as_the_stem():
    # A truncated stem matches every word that starts with it; a short word only itself.
    assert ts_query_text(["rimborsano", "casa", "visite", "visita"]) == "rimbo:* | casa | visit:*"
