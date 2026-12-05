"""Review 07 §3 — the offline semantic recall benchmark and its hard gates."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from raiker.cli.principal_resolver import bootstrap_owner
from raiker.memory.semantic_benchmark import (
    SEMANTIC_RECALL_BENCHMARK_V1,
    reference_embed,
    run_semantic_benchmark,
)
from raiker.storage.sqlite import SQLiteStore


def _run(tmp_path: Path, seed_account: Any) -> Any:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    bootstrap_owner("bootstrap", "Bootstrap", workspace_root=workspace)
    owner, _ = seed_account(workspace, "owner")
    stranger, _ = seed_account(workspace, "stranger")
    store = SQLiteStore(workspace)
    return run_semantic_benchmark(store=store, workspace_root=workspace, owner=owner, stranger=stranger), store, owner


def test_every_mode_holds_the_isolation_and_incognito_gates(tmp_path: Path, seed_account: Any) -> None:
    report, store, owner = _run(tmp_path, seed_account)
    assert report.corpus_version == SEMANTIC_RECALL_BENCHMARK_V1
    assert report.incognito_gate_passed
    assert report.passed_gates, [(m.mode_id, m.gates_failed) for m in report.modes]
    assert store.is_memory_incognito(owner) is False
    for mode in report.modes:
        cases = {case.case_id: case for case in mode.cases}
        # A forgotten or superseded memory never returns, even through its old vector.
        assert not cases["revoked-fact"].false_positives, mode.mode_id
        assert not cases["conflicting-dates"].false_positives, mode.mode_id
        assert cases["conflicting-dates"].hit_at_k, mode.mode_id
        assert not cases["unrelated-query"].false_positives, mode.mode_id


def test_semantic_recall_finds_paraphrases_lexical_cannot(tmp_path: Path, seed_account: Any) -> None:
    report, _, _ = _run(tmp_path, seed_account)
    modes = {mode.mode_id: mode for mode in report.modes}
    semantic = modes["reference_semantic"]
    assert semantic.paraphrase_recall_at_k == 1.0, semantic.cases
    assert semantic.source_accuracy == 1.0, semantic.cases
    assert semantic.false_positive_count == 0, semantic.cases
    # Without a working embedder the paraphrases are out of reach, and recall
    # falls back to words rather than failing.
    for mode_id in ("lexical", "absent_embedder", "provider_refusal"):
        fallback = modes[mode_id]
        assert fallback.paraphrase_recall_at_k == 0.0, mode_id
        assert fallback.errors == 0, (mode_id, fallback.cases)
        assert {case.case_id: case for case in fallback.cases}["lexical-exact"].hit_at_k, mode_id
    assert semantic.recall_at_k > modes["lexical"].recall_at_k


def test_the_report_records_latency_and_serialises(tmp_path: Path, seed_account: Any) -> None:
    report, _, _ = _run(tmp_path, seed_account)
    payload = report.as_dict()
    assert payload["k"] == 3 and payload["case_count"] == report.case_count
    for mode in report.modes:
        assert mode.unexpected_recalls >= 0
        assert mode.latency_ms_p95 >= mode.latency_ms_p50 >= 0.0


def test_the_reference_embedder_relates_meaning_not_words() -> None:
    def cosine(a: list[float], b: list[float]) -> float:
        return sum(x * y for x, y in zip(a, b, strict=True))

    assert cosine(reference_embed("my kitten"), reference_embed("the cat")) > 0.9
    assert cosine(reference_embed("my kitten"), reference_embed("dentist appointment")) == 0.0
