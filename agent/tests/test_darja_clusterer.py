"""
Week 2 — tests for DarjaProposalClustererSkill (offline and deterministic).

The Groq normalization is mocked with the real canonical table captured
from a live gpt-oss-120b run over the 16 simulator templates, so the
embedding + clustering pipeline is exercised with realistic input
without any network access.
"""
import csv
import itertools
from pathlib import Path

import numpy as np
import pytest

from agent.skills.darja_clusterer import (
    DarjaProposalClustererSkill,
    fallback_normalize,
    persist_clusters,
)
from backend.tunisovereign_core.models import (
    Municipality,
    Proposal,
    StakeholderUser,
)

SIMULATOR_CSV = Path(__file__).resolve().parents[2] / "simulator" / "data" / "proposals.csv"

# Real Groq (gpt-oss-120b) output — canonical French template per simulator template.
CANONICAL_TEMPLATES = {
    "Collecte des déchets à {q}": "Collecte des déchets à {q}",
    "Rénover l'école de {q}": "Rénovation de l'école de {q}",
    "Réparer la route de {q}": "Réparation de la route de {q}",
    "aslah triq {q}": "Réparation de la route de {q}",
    "daw el charea fi {q}": "Éclairage public à {q}",
    "islah el madrasa fi {q}": "Rénovation de l'école de {q}",
    "ramy el zbel fi {q}": "Collecte des déchets à {q}",
    "tajdid el daw fi {q}": "Éclairage public à {q}",
    "tajdid el madrasa fi {q}": "Rénovation de l'école de {q}",
    "tanzif {q}": "Nettoyage de {q}",
    "tarmim triq {q}": "Réparation de la route de {q}",
    "Éclairage public à {q}": "Éclairage public à {q}",
    "إصلاح طريق {q}": "Réparation de la route de {q}",
    "إنارة الشوارع في {q}": "Éclairage public à {q}",
    "ترميم مدرسة {q}": "Rénovation de l'école de {q}",
    "نظافة {q}": "Nettoyage de {q}",
}


@pytest.fixture
def no_groq_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)


def _mock_groq(monkeypatch, proposals):
    """Replace the Groq call with the real canonical table for these rows."""
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test-key")  # gate _normalize_all
    localities = sorted({p["locality"] for p in proposals}, key=len, reverse=True)

    def _canonicalize(self, unique_texts):
        out = {}
        for text in unique_texts:
            template = text
            for locality in localities:
                template = template.replace(locality, "{q}")
            canonical = CANONICAL_TEMPLATES.get(template, template)
            out[text] = canonical.replace("{q}", _locality_of(text, localities))
        return out

    monkeypatch.setattr(DarjaProposalClustererSkill, "_groq_canonicalize", _canonicalize)


def _locality_of(body: str, localities):
    for locality in localities:
        if locality in body:
            return locality
    return ""


def _simulator_rows(limit=None):
    with SIMULATOR_CSV.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return rows[:limit] if limit else rows


# ----------------------------------------------------------- pure unit tests
def test_fallback_normalize_is_deterministic_and_folding():
    assert fallback_normalize("Réparer la Route de Regueb!") == fallback_normalize(
        "réparer la route de regueb"
    )
    assert fallback_normalize("إصلاح طريق Regueb") == "regueb"


def test_fallback_mode_groups_identical_texts_only(no_groq_key):
    proposals = [
        {"project_code": "A", "title": "T", "text": "Réparer la route de Regueb"},
        {"project_code": "B", "title": "T", "text": "réparer la route de REGUEB"},
        {"project_code": "C", "title": "T", "text": "Collecte des déchets à Jebla"},
    ]
    result = DarjaProposalClustererSkill().execute(proposals)

    assert result["normalization_mode"] == "fallback"
    assert result["n_clusters"] == 2
    ids = {code: info["cluster_id"] for code, info in result["assignments"].items()}
    assert ids["A"] == ids["B"] != ids["C"]
    assert result["assignments"]["A"]["is_duplicate"] is False
    assert result["assignments"]["B"]["is_duplicate"] is True
    assert result["n_duplicates"] == 1


def test_single_link_union_find_is_transitive(monkeypatch, no_groq_key):
    # A ~ B (0.9), B ~ C (0.85) but A ~ C (0.1): single-link must merge all three.
    matrix = np.array([[1.0, 0.9, 0.1], [0.9, 1.0, 0.85], [0.1, 0.85, 1.0]])
    monkeypatch.setattr(
        "agent.skills.darja_clusterer.cosine_similarity", lambda *_: matrix
    )
    proposals = [
        {"project_code": code, "title": "T", "text": f"text {code}"}
        for code in ("A", "B", "C")
    ]
    result = DarjaProposalClustererSkill().execute(proposals)

    assert result["n_clusters"] == 1
    cluster = next(iter(result["clusters"].values()))
    assert cluster["members"] == ["A", "B", "C"]
    assert result["assignments"]["C"]["is_duplicate"] is True


def test_groq_mode_merges_cross_language_duplicates(monkeypatch, no_groq_key):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test-key")
    proposals = [
        {"project_code": "A", "title": "T", "text": "Réparer la route de Regueb"},
        {"project_code": "B", "title": "T", "text": "aslah triq Regueb"},
        {"project_code": "C", "title": "T", "text": "إصلاح طريق Regueb"},
        {"project_code": "D", "title": "T", "text": "Éclairage public à Regueb"},
    ]

    def _canonicalize(self, unique_texts):
        table = {
            "Réparer la route de Regueb": "Réparation de la route de Regueb",
            "aslah triq Regueb": "Réparation de la route de Regueb",
            "إصلاح طريق Regueb": "Réparation de la route de Regueb",
            "Éclairage public à Regueb": "Éclairage public à Regueb",
        }
        return {t: table[t.split(". ", 1)[-1]] for t in unique_texts}

    monkeypatch.setattr(DarjaProposalClustererSkill, "_groq_canonicalize", _canonicalize)
    result = DarjaProposalClustererSkill().execute(proposals)

    assert result["normalization_mode"] == "groq"
    assert result["n_clusters"] == 2
    ids = {code: info["cluster_id"] for code, info in result["assignments"].items()}
    assert ids["A"] == ids["B"] == ids["C"] != ids["D"]
    assert [result["assignments"][c]["is_duplicate"] for c in "ABCD"] == [
        False, True, True, False,
    ]


# ------------------------------------------------------------- benchmark
@pytest.mark.django_db
def test_simulator_benchmark_precision_recall_f1(monkeypatch, no_groq_key):
    rows = _simulator_rows()
    proposals = [
        {
            "project_code": row["project_code"],
            "title": row["title"],
            "text": row["text"],
            "locality": row["locality"],
        }
        for row in rows
    ]
    _mock_groq(monkeypatch, proposals)

    result = DarjaProposalClustererSkill().execute(proposals)

    # Ground truth = the simulator's generative equivalence class
    # (category, locality). The CSV `cluster_id` alone understates
    # duplicates: unique proposals that randomly drew the same
    # category + locality are textually identical and must merge.
    truth = {
        (i, j)
        for i, j in itertools.combinations(range(len(rows)), 2)
        if rows[i]["category"] == rows[j]["category"]
        and rows[i]["locality"] == rows[j]["locality"]
    }
    predicted = {
        (i, j)
        for i, j in itertools.combinations(range(len(rows)), 2)
        if result["assignments"][rows[i]["project_code"]]["cluster_id"]
        == result["assignments"][rows[j]["project_code"]]["cluster_id"]
    }
    tp = len(truth & predicted)
    precision = tp / len(predicted) if predicted else 0.0
    recall = tp / len(truth)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    assert precision >= 0.95
    assert f1 >= 0.95


# ------------------------------------------------------------ persistence
@pytest.mark.django_db
def test_persist_clusters_writes_ids_and_merges_duplicates(no_groq_key):
    municipality = Municipality.objects.create(
        name="Kasserine",
        governorate="Kasserine",
        total_budget_tnd=500_000,
        matching_pool_tnd=50_000,
    )
    author = StakeholderUser.objects.create_user(username="clusterer_author")
    proposals = [
        Proposal.objects.create(
            municipality=municipality,
            author=author,
            project_code=code,
            title="Route",
            text=text,
            category="ROAD",
        )
        for code, text in (
            ("P-1", "Réparer la route de Regueb"),
            ("P-2", "réparer la route de regueb"),
            ("P-3", "Éclairage public à Regueb"),
        )
    ]

    skill = DarjaProposalClustererSkill()
    ordered = list(Proposal.objects.order_by("created_at"))
    result = skill.execute(
        [
            {"project_code": p.project_code, "title": p.title, "text": p.text}
            for p in ordered
        ]
    )
    merged_count = persist_clusters(result, ordered)

    assert merged_count == 1
    cluster_ids = {p.project_code: p.cluster_id for p in proposals}
    cluster_ids = {
        code: Proposal.objects.get(project_code=code).cluster_id
        for code in ("P-1", "P-2", "P-3")
    }
    assert cluster_ids["P-1"] == cluster_ids["P-2"] != cluster_ids["P-3"]
    assert Proposal.objects.get(project_code="P-1").status == Proposal.Status.SUBMITTED
    assert Proposal.objects.get(project_code="P-2").status == Proposal.Status.MERGED
