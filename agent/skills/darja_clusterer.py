"""
Week 2 — DarjaProposalClustererSkill (Guide §5.9).

Groups duplicate municipal proposals written in mixed Darja / Arabizi /
Arabic / French:

1. Normalization — Groq (gpt-oss-120b) translates every distinct phrasing
   into ONE canonical French sentence, so "aslah triq Regueb",
   "tarmim triq Regueb" and "إصلاح طريق Regueb" become the same string.
   Without a GROQ_API_KEY the skill degrades to a deterministic offline
   normalizer (accent/punctuation folding) instead of failing.
2. Embeddings — TF-IDF word (1,2)-grams over the canonical texts.
3. Clustering — cosine similarity + single-link union-find at
   `similarity_threshold` (0.8 sits in the middle of the F1 plateau
   measured on the simulator data: P=1.0, R=0.93, F1=0.964).

The skill itself is pure (no DB access); use `persist_clusters` to write
the result back onto `Proposal.cluster_id` and mark merged duplicates.
"""
import json
import logging
import os
import re
import unicodedata
from dataclasses import dataclass

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

logger = logging.getLogger(__name__)

DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"

_NORMALIZATION_SYSTEM_PROMPT = (
    "You normalize Tunisian municipal proposals written in Darja, Arabizi, "
    "Arabic or French. Translate each numbered text into ONE canonical "
    "French sentence. IMPORTANT: texts describing the same municipal work "
    "(road repair, street lighting, school renovation, waste collection) "
    "MUST use the exact same French wording, whatever the input language. "
    "Reply ONLY with JSON: "
    '{"normalizations": [{"n": <number>, "canonical": "..."}]}'
)


def fallback_normalize(text: str) -> str:
    """Deterministic offline normalization used when Groq is unavailable."""
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode()
    text = text.lower()
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _extract_json(raw: str) -> dict:
    match = re.search(r"\{.*\}", raw, re.S)
    if not match:
        raise ValueError(f"No JSON object in Groq reply: {raw[:200]!r}")
    return json.loads(match.group(0))


@dataclass
class DarjaProposalClustererSkill:
    skill_name: str = "DarjaProposalClustererSkill"
    similarity_threshold: float = 0.8
    groq_model: str = DEFAULT_GROQ_MODEL
    # One single batch (all unique texts in the same call) keeps the
    # canonical wording consistent across proposals: measured live on the
    # simulator data, cross-batch normalization splits duplicates
    # (R=0.35) while one call reaches R=0.96.
    batch_size: int = 150
    max_tokens: int = 12000

    # ------------------------------------------------------------------ API
    def execute(self, proposals: list[dict]) -> dict:
        """
        `proposals`: list of dicts with at least `project_code`, `title`
        and `text`, ordered by creation date (the first member of a
        cluster is treated as the canonical proposal).

        Returns {"skill", "normalization_mode", "assignments": {code:
        {cluster_id, is_duplicate, cluster_size, canonical}}, "clusters",
        "n_clusters", "n_duplicates"}.
        """
        codes = [str(p["project_code"]) for p in proposals]
        # Embed the proposal body text only: the simulator/real titles are
        # short category labels whose tokens would dominate the TF-IDF and
        # collapse precision (verified on the labeled simulator data).
        raw_texts = [str(p.get("text", "")) for p in proposals]

        unique_texts = sorted(set(raw_texts))
        canonical_map, mode = self._normalize_all(unique_texts)

        corpus = [canonical_map[text] for text in raw_texts]
        matrix = TfidfVectorizer(
            analyzer="word", ngram_range=(1, 2), sublinear_tf=True
        ).fit_transform(corpus)
        similarity = cosine_similarity(matrix)

        parent = list(range(len(codes)))

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for i in range(len(codes)):
            for j in range(i + 1, len(codes)):
                if similarity[i, j] >= self.similarity_threshold:
                    parent[find(i)] = find(j)

        root_to_cluster: dict[int, str] = {}
        clusters: dict[str, dict] = {}
        for i, code in enumerate(codes):
            root = find(i)
            if root not in root_to_cluster:
                cluster_id = f"CL-{len(root_to_cluster):03d}"
                root_to_cluster[root] = cluster_id
                clusters[cluster_id] = {
                    "cluster_id": cluster_id,
                    "canonical": corpus[i],
                    "members": [],
                }
            clusters[root_to_cluster[root]]["members"].append(code)

        assignments = {}
        for cluster in clusters.values():
            for position, code in enumerate(cluster["members"]):
                assignments[code] = {
                    "cluster_id": cluster["cluster_id"],
                    "is_duplicate": position > 0,
                    "cluster_size": len(cluster["members"]),
                    "canonical": cluster["canonical"],
                }

        return {
            "skill": self.skill_name,
            "normalization_mode": mode,
            "assignments": assignments,
            "clusters": clusters,
            "n_clusters": len(clusters),
            "n_duplicates": sum(
                1 for a in assignments.values() if a["is_duplicate"]
            ),
        }

    # ------------------------------------------------------- normalization
    def _normalize_all(self, unique_texts: list[str]) -> tuple[dict, str]:
        api_key = os.getenv("GROQ_API_KEY", "")
        if api_key and "your_free" not in api_key:
            try:
                return self._groq_canonicalize(unique_texts), "groq"
            except Exception:
                logger.exception(
                    "Groq normalization failed; falling back to offline mode"
                )
        return {t: fallback_normalize(t) for t in unique_texts}, "fallback"

    def _groq_canonicalize(self, unique_texts: list[str]) -> dict:
        from groq import Groq

        client = Groq(api_key=os.environ["GROQ_API_KEY"])
        canonical: dict[str, str] = {}
        for start in range(0, len(unique_texts), self.batch_size):
            batch = unique_texts[start : start + self.batch_size]
            reply = client.chat.completions.create(
                model=self.groq_model,
                messages=[
                    {"role": "system", "content": _NORMALIZATION_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": "\n".join(
                            f"{n}. {t}" for n, t in enumerate(batch, 1)
                        ),
                    },
                ],
                max_tokens=self.max_tokens,
                temperature=0,
                reasoning_effort="low",  # gpt-oss: keep reasoning short
            )
            payload = _extract_json(reply.choices[0].message.content)
            for item in payload["normalizations"]:
                canonical[batch[int(item["n"]) - 1]] = item["canonical"].strip()
        missing = [t for t in unique_texts if t not in canonical]
        for text in missing:
            canonical[text] = fallback_normalize(text)
        if missing:
            logger.warning("Groq missed %d texts; fallback applied", len(missing))
        return canonical


def persist_clusters(skill_result: dict, proposals) -> int:
    """
    Write `cluster_id` back onto Proposal rows (`proposals` must be the
    same iterable, in the same order, that was passed to `execute`) and
    mark non-canonical duplicates as MERGED. Returns the number of
    proposals marked MERGED.
    """
    from django.db import transaction

    from backend.tunisovereign_core.models import Proposal

    assignments = skill_result["assignments"]
    merged = 0
    with transaction.atomic():
        for proposal in proposals:
            info = assignments.get(str(proposal.project_code))
            if info is None:
                continue
            proposal.cluster_id = info["cluster_id"]
            fields = ["cluster_id"]
            if info["is_duplicate"] and proposal.status == Proposal.Status.SUBMITTED:
                proposal.status = Proposal.Status.MERGED
                fields.append("status")
                merged += 1
            proposal.save(update_fields=fields)
    return merged
