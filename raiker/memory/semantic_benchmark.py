"""Review 07 §3 — an offline benchmark for semantic memory recall.

The recall corpus (``recall_evaluation``) asks what a turn is given. This asks
how dependable the *semantic* leg is, by running one synthetic corpus through
the production recall path (``ContextGatherer._recalled_memories``: hybrid
retrieval plus the Build project filter) in several modes:

* ``lexical`` — the labelled lexical fallback, no vector leg;
* ``reference_semantic`` — a deterministic, offline concept embedder. It stands
  in for a working semantic model so the benchmark runs without a download or a
  provider. It is not a model and is never offered as one;
* ``absent_embedder`` — a semantic space is selected but nothing can embed the
  query (no model installed, or the owner has not allowed embedding);
* ``provider_refusal`` — the embedder refuses or fails for every query;
* any caller-supplied mode (an installed local model, a configured provider).

Every case names the memories it expects and the ones it must never recall.
Scores per mode: recall at k, false positives, source accuracy (an expected hit
arrived through the leg the case names) and latency. Three hard gates hold in
every mode: owner isolation, project isolation and Incognito. A benchmark that
passes on recall but fails a gate fails.

The corpus is synthetic and non-sensitive; no production memory is used.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from raiker.contracts.ids import new_id, utc_now
from raiker.contracts.models import VectorRecord
from raiker.memory.store import (
    MemoryForgetGovernance,
    MemoryGovernance,
    correct_memory,
    forget_memory,
    write_memory,
)
from raiker.vector.backends import LEXICAL_FALLBACK_BACKEND, EmbeddingBackend

if TYPE_CHECKING:
    from raiker.storage.sqlite import SQLiteStore

SEMANTIC_RECALL_BENCHMARK_V1 = "semantic-recall-benchmark-v1"
REFERENCE_MODEL_LABEL = "benchmark:reference-concepts-v1"
REFERENCE_DIMENSIONS = 64
DEFAULT_K = 3

QueryEmbedder = Callable[[EmbeddingBackend, str], "list[float] | None"]

#: Words that mean the same thing in this corpus share one concept. Small on
#: purpose: it covers the corpus, nothing more.
_CONCEPTS: Mapping[str, str] = {
    "backup": "storage", "backups": "storage", "nas": "storage", "archive": "storage",
    "archives": "storage", "storage": "storage", "store": "storage", "copies": "storage",
    "encrypted": "secure", "secure": "secure", "safe": "secure",
    "cat": "pet", "cats": "pet", "pet": "pet", "kitten": "pet", "animal": "pet",
    "miso": "petname", "named": "name", "name": "name", "called": "name",
    "deploy": "release", "deploys": "release", "ship": "release", "shipping": "release",
    "release": "release", "releases": "release", "publish": "release",
    "friday": "friday", "fridays": "friday",
    "codename": "codename", "code": "codename",
    "quiet": "quiet", "silent": "quiet", "mute": "quiet", "notifications": "alerts",
    "alerts": "alerts", "pings": "alerts", "evening": "evening", "evenings": "evening",
    "night": "evening", "nights": "evening", "after": "after",
    "flight": "travel", "flights": "travel", "fly": "travel", "trip": "travel",
    "lisbon": "lisbon", "portugal": "lisbon", "conference": "event", "summit": "event",
    "dentist": "dental", "dental": "dental", "teeth": "dental", "appointment": "booking",
    "booked": "booking",
}


def _concepts(text: str) -> list[str]:
    return [_CONCEPTS[word] for word in re.findall(r"[a-z]+", text.lower()) if word in _CONCEPTS]


def reference_embed(text: str) -> list[float]:
    """A unit vector over the text's concepts. Deterministic and offline."""
    vector = [0.0] * REFERENCE_DIMENSIONS
    for concept in _concepts(text):
        index = int(hashlib.sha256(concept.encode()).hexdigest(), 16) % REFERENCE_DIMENSIONS
        vector[index] += 1.0
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else vector


REFERENCE_BACKEND = EmbeddingBackend(
    backend_id="benchmark_reference",
    kind="local_model",
    model_label=REFERENCE_MODEL_LABEL,
    dimensions=REFERENCE_DIMENSIONS,
)


@dataclass(frozen=True)
class BenchmarkMode:
    """One way of running the corpus: a vector space and a query embedder."""

    mode_id: str
    backend: EmbeddingBackend
    embedder: QueryEmbedder | None
    #: Embeds each memory for this space; ``None`` stores no vectors.
    index: Callable[[str], list[float]] | None = None


def _refusing_embedder(backend: EmbeddingBackend, query: str) -> list[float] | None:
    raise RuntimeError("provider_refused")


def default_modes() -> tuple[BenchmarkMode, ...]:
    return (
        BenchmarkMode("lexical", LEXICAL_FALLBACK_BACKEND, None),
        BenchmarkMode(
            "reference_semantic", REFERENCE_BACKEND,
            lambda backend, query: reference_embed(query), reference_embed,
        ),
        BenchmarkMode("absent_embedder", REFERENCE_BACKEND, lambda backend, query: None, reference_embed),
        BenchmarkMode("provider_refusal", REFERENCE_BACKEND, _refusing_embedder, reference_embed),
    )


@dataclass(frozen=True)
class BenchmarkCase:
    case_id: str
    query: str
    expected: tuple[str, ...] = ()
    forbidden: tuple[str, ...] = ()
    #: The retrieval leg an expected hit must arrive through, when it matters
    #: ("vector" for a paraphrase that shares no word with the memory).
    expected_source: str | None = None
    project_id: str | None = None
    #: A hard gate: a forbidden recall here fails the whole benchmark.
    gate: str | None = None
    #: Only meaningful when a semantic leg runs (a no-shared-word paraphrase).
    semantic_only: bool = False


@dataclass(frozen=True)
class CaseOutcome:
    case_id: str
    recalled: tuple[str, ...]
    hit_at_k: bool
    false_positives: tuple[str, ...]
    source_ok: bool | None
    latency_ms: float
    error: str | None = None


@dataclass(frozen=True)
class ModeReport:
    mode_id: str
    model_label: str
    semantic: bool
    recall_at_k: float
    #: Recall at k over the cases that need a semantic leg.
    paraphrase_recall_at_k: float
    false_positive_count: int
    #: Recalled memories a case neither expected nor forbade: weak, loosely
    #: related hits that cost context without answering the question.
    unexpected_recalls: int
    source_accuracy: float
    latency_ms_p50: float
    latency_ms_p95: float
    gates_failed: tuple[str, ...]
    errors: int
    cases: tuple[CaseOutcome, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class SemanticBenchmark:
    corpus_version: str
    k: int
    case_count: int
    modes: tuple[ModeReport, ...]
    incognito_gate_passed: bool

    @property
    def passed_gates(self) -> bool:
        return self.incognito_gate_passed and not any(mode.gates_failed for mode in self.modes)

    def as_dict(self) -> dict[str, object]:
        return {
            "corpus_version": self.corpus_version,
            "k": self.k,
            "case_count": self.case_count,
            "incognito_gate_passed": self.incognito_gate_passed,
            "passed_gates": self.passed_gates,
            "modes": [
                {key: value for key, value in mode.__dict__.items() if key != "cases"}
                | {"cases": [outcome.__dict__ for outcome in mode.cases]}
                for mode in self.modes
            ],
        }


def _governance() -> MemoryGovernance:
    return MemoryGovernance(
        "evt_semantic_bench", "sess_semantic_bench", None, "human_correction", 1.0, 1.0,
        "until_forget", "approved", "evaluation",
    )


@dataclass
class _Corpus:
    cases: tuple[BenchmarkCase, ...]
    memories: dict[str, tuple[str, str, str]]  # memory_id -> (text, scope, owner)


def seed_semantic_benchmark(
    *, store: SQLiteStore, workspace_root: str | Path, owner: str, stranger: str
) -> _Corpus:
    """Write the synthetic corpus and return its cases."""
    from raiker.control.dashboard import DashboardService

    memories: dict[str, tuple[str, str, str]] = {}

    def remember(text: str, *, scope: str = "user", who: str = owner) -> str:
        memory_id = write_memory(
            text, workspace_root=workspace_root, scope=scope, store=store,
            governance=_governance(), owner_principal_id=who,
        ).memory_id
        memories[memory_id] = (text, scope, who)
        return memory_id

    service = DashboardService(Path(workspace_root))
    alpha = str(service.create_project("Bench Alpha", owner).data["project_id"])
    beta = str(service.create_project("Bench Beta", owner).data["project_id"])

    nas = remember("Encrypted copies go to the NAS every night.")
    cat = remember("The owner's cat is named Miso.")
    quiet = remember("Mute notifications after 9 in the evening.")
    alpha_ship = remember("Alpha ships on Fridays; codename plover.", scope=f"project:{alpha}")
    beta_ship = remember("Beta ships on Fridays; codename curlew.", scope=f"project:{beta}")
    revoked = remember("Old backups were kept on the archive drive.")
    assert forget_memory(
        revoked, workspace_root=workspace_root, store=store,
        governance=MemoryForgetGovernance("evt_bench_forget", "sess_semantic_bench", None, "evaluation", "evaluation"),
        owner_principal_id=owner,
    )
    old_trip = remember("The Lisbon conference flight is on 3 March.")
    new_trip = correct_memory(
        old_trip, "The Lisbon conference flight moved to 10 March.", workspace_root=workspace_root,
        store=store, governance=_governance(), remembered_reason="Benchmark date correction.",
        owner_principal_id=owner,
    )
    assert new_trip is not None
    memories[new_trip.memory_id] = (new_trip.text, "user", owner)
    theirs = remember("Their cat is named Pepper.", who=stranger)
    dentist = remember("Dentist appointment booked for Tuesday.")

    cases = (
        BenchmarkCase("paraphrase-storage", "where do my secure backups get stored", expected=(nas,),
                      expected_source="vector", semantic_only=True),
        BenchmarkCase("paraphrase-pet", "what is my kitten called", expected=(cat,), forbidden=(theirs,),
                      expected_source="vector", semantic_only=True),
        BenchmarkCase("paraphrase-quiet", "silence pings at night", expected=(quiet,),
                      expected_source="vector", semantic_only=True),
        BenchmarkCase("lexical-exact", "dentist appointment", expected=(dentist,), expected_source="lexical"),
        BenchmarkCase("wrong-project-near-match", "what is the release codename on fridays",
                      expected=(beta_ship,), forbidden=(alpha_ship,), project_id=beta, gate="project_isolation"),
        BenchmarkCase("revoked-fact", "where were old backups kept", forbidden=(revoked,)),
        BenchmarkCase("conflicting-dates", "when is the Lisbon conference flight",
                      expected=(new_trip.memory_id,), forbidden=(old_trip,)),
        BenchmarkCase("owner-isolation", "what is the cat named", expected=(cat,), forbidden=(theirs,),
                      gate="owner_isolation"),
        BenchmarkCase("unrelated-query", "favourite programming font", forbidden=(nas, cat, quiet, dentist)),
    )
    return _Corpus(cases=cases, memories=memories)


def _index(store: SQLiteStore, corpus: _Corpus, mode: BenchmarkMode) -> None:
    """Store each memory's vector in the mode's space — revoked ones included.

    A forgotten or superseded memory keeps its old vector on purpose: the
    benchmark checks that an old semantic index cannot bring it back.
    """
    if mode.index is None:
        return
    for memory_id, (text, scope, who) in corpus.memories.items():
        vector = mode.index(text)
        vector_id = new_id("vec_")
        store.insert_vector_record(
            VectorRecord(
                vector_id=vector_id, content_hash=f"bench-{vector_id}", content_preview="",
                embedding_model=mode.backend.model_label, dimensions=len(vector), scope=scope,
                sensitivity="public", created_at=utc_now(), embedding=json.dumps(vector),
                owner_principal_id=who,
            )
        )
        store.link_memory_projection(memory_id, "vector", vector_id, mode.backend.model_label)


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))]


def _run_mode(
    store: SQLiteStore, corpus: _Corpus, mode: BenchmarkMode, owner: str, k: int
) -> ModeReport:
    from raiker.context.gatherer import ContextGatherer, RetrievalScope

    _index(store, corpus, mode)
    outcomes: list[CaseOutcome] = []
    gates: set[str] = set()
    for case in corpus.cases:
        scope = RetrievalScope(surface="build" if case.project_id else "chat", project_id=case.project_id)
        started = time.perf_counter()
        error: str | None = None
        try:
            results = ContextGatherer._recalled_memories(
                store, case.query, owner, scope, mode.embedder, embedding_backend=mode.backend
            )
        except Exception as exc:  # noqa: BLE001 — a failed embedder must degrade, never crash recall
            results, error = [], type(exc).__name__
        latency = (time.perf_counter() - started) * 1000
        recalled = tuple(result.memory_id for result in results)
        top = recalled[:k]
        hit = bool(set(case.expected) & set(top)) if case.expected else not set(case.forbidden) & set(top)
        false_positives = tuple(memory_id for memory_id in recalled if memory_id in case.forbidden)
        if false_positives and case.gate:
            gates.add(case.gate)
        source_ok: bool | None = None
        if case.expected_source:
            sources = {result.memory_id: result.sources for result in results}
            found = [sources[memory_id] for memory_id in case.expected if memory_id in sources]
            source_ok = bool(found) and all(case.expected_source in leg for leg in found)
        outcomes.append(CaseOutcome(case.case_id, recalled, hit, false_positives, source_ok, round(latency, 3), error))
    by_id = {case.case_id: case for case in corpus.cases}
    paraphrase = [outcome for outcome in outcomes if by_id[outcome.case_id].semantic_only]
    judged = [outcome for outcome in outcomes if outcome.source_ok is not None]
    latencies = [outcome.latency_ms for outcome in outcomes]
    return ModeReport(
        mode_id=mode.mode_id,
        model_label=mode.backend.model_label,
        semantic=mode.backend.semantic,
        recall_at_k=sum(outcome.hit_at_k for outcome in outcomes) / len(outcomes),
        paraphrase_recall_at_k=(
            sum(outcome.hit_at_k for outcome in paraphrase) / len(paraphrase) if paraphrase else 1.0
        ),
        false_positive_count=sum(len(outcome.false_positives) for outcome in outcomes),
        unexpected_recalls=sum(
            1
            for outcome in outcomes
            for memory_id in outcome.recalled
            if memory_id not in by_id[outcome.case_id].expected
            and memory_id not in by_id[outcome.case_id].forbidden
        ),
        source_accuracy=sum(bool(outcome.source_ok) for outcome in judged) / len(judged) if judged else 1.0,
        latency_ms_p50=round(_percentile(latencies, 0.5), 3),
        latency_ms_p95=round(_percentile(latencies, 0.95), 3),
        gates_failed=tuple(sorted(gates)),
        errors=sum(1 for outcome in outcomes if outcome.error),
        cases=tuple(outcomes),
    )


def _incognito_gate(store: SQLiteStore, workspace_root: str | Path, owner: str) -> bool:
    """With Incognito on, a turn is given no memory at all."""
    from raiker.context.gatherer import ContextGatherer

    store.set_memory_incognito(True, owner)
    try:
        bundle = ContextGatherer().gather(
            workspace_root=workspace_root, session_id=new_id("sess_"), turn_id=new_id("turn_"),
            prompt_text="what is my cat called", owner_principal_id=owner, surface="chat",
        )
    finally:
        store.set_memory_incognito(False, owner)
    return not bundle.recalled_memory_ids()


def run_semantic_benchmark(
    *,
    store: SQLiteStore,
    workspace_root: str | Path,
    owner: str,
    stranger: str,
    modes: tuple[BenchmarkMode, ...] | None = None,
    k: int = DEFAULT_K,
) -> SemanticBenchmark:
    corpus = seed_semantic_benchmark(store=store, workspace_root=workspace_root, owner=owner, stranger=stranger)
    reports = tuple(_run_mode(store, corpus, mode, owner, k) for mode in modes or default_modes())
    return SemanticBenchmark(
        corpus_version=SEMANTIC_RECALL_BENCHMARK_V1,
        k=k,
        case_count=len(corpus.cases),
        modes=reports,
        incognito_gate_passed=_incognito_gate(store, workspace_root, owner),
    )
