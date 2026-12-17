"""RAG knowledge base loader and section-level retriever for IT & Cloud FinOps policies."""

from __future__ import annotations

import re
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from cloudsaver.config import get_settings
from cloudsaver.models import Finding, PolicyChunk


def _split_markdown_sections(file_path: Path) -> list[PolicyChunk]:
    """Parse a Markdown policy file into section chunks preserving headings."""
    text = file_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    doc_title = file_path.stem.replace("_", " ").title()
    current_section = "Overview"
    buffer: list[str] = []
    chunks: list[PolicyChunk] = []
    idx = 1

    def _flush() -> None:
        nonlocal idx
        body = "\n".join(buffer).strip()
        if body:
            chunks.append(
                PolicyChunk(
                    chunk_id=f"{file_path.stem}#{idx}",
                    source_file=file_path.name,
                    section_title=current_section,
                    content=f"[{doc_title} — {current_section}]\n{body}",
                    score=0.0,
                )
            )
            idx += 1

    for line in lines:
        heading_match = re.match(r"^(#{1,3})\s+(.*)$", line.strip())
        if heading_match:
            level = len(heading_match.group(1))
            title = heading_match.group(2).strip()
            if level == 1:
                doc_title = title
                continue
            _flush()
            current_section = title
            buffer = []
        else:
            buffer.append(line)
    _flush()
    return chunks


class PolicyRetriever:
    """In-memory TF-IDF + keyword retriever over ``knowledge_base/*.md`` policies."""

    def __init__(self, knowledge_base_dir: Path | None = None) -> None:
        self.kb_dir = knowledge_base_dir or get_settings().knowledge_base_dir
        self.chunks: list[PolicyChunk] = []
        self._vectorizer: TfidfVectorizer | None = None
        self._matrix = None
        self._load_and_index()

    def _load_and_index(self) -> None:
        if not self.kb_dir.exists():
            return
        all_chunks: list[PolicyChunk] = []
        for md_path in sorted(self.kb_dir.glob("*.md")):
            all_chunks.extend(_split_markdown_sections(md_path))
        self.chunks = all_chunks
        if self.chunks:
            self._vectorizer = TfidfVectorizer(
                ngram_range=(1, 2),
                stop_words="english",
                lowercase=True,
            )
            corpus = [f"{c.section_title} {c.content}" for c in self.chunks]
            self._matrix = self._vectorizer.fit_transform(corpus)

    def retrieve(self, query: str, top_k: int = 3) -> list[PolicyChunk]:
        """Return top-k policy chunks ranked by TF-IDF cosine similarity + exact term bonus."""
        if not self.chunks or self._vectorizer is None or self._matrix is None:
            return []
        q_vec = self._vectorizer.transform([query])
        sims = cosine_similarity(q_vec, self._matrix).flatten()
        q_tokens = set(re.findall(r"[a-z0-9]+", query.lower()))

        scored: list[tuple[float, PolicyChunk]] = []
        for i, chunk in enumerate(self.chunks):
            chunk_tokens = set(re.findall(r"[a-z0-9]+", chunk.content.lower()))
            overlap = len(q_tokens & chunk_tokens) / max(1, len(q_tokens))
            combined = float(sims[i]) + 0.15 * overlap
            scored.append((combined, chunk.model_copy(update={"score": round(combined, 4)})))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [chunk for _, chunk in scored[:top_k]]

    def retrieve_for_finding(self, finding: Finding, top_k: int = 3) -> list[PolicyChunk]:
        """Build a domain-targeted query from a deterministic Finding and retrieve policies."""
        evidence = finding.evidence
        query_parts = [
            finding.category.replace("_", " "),
            finding.rule_name,
            finding.environment_or_dept,
            finding.current_sku_or_type,
            str(evidence.get("job_title", "")),
            str(evidence.get("tags", "")),
        ]
        if evidence.get("vip_flag"):
            query_parts.append("executive VIP CEO assistant approval")
        if evidence.get("legal_hold"):
            query_parts.append("legal hold compliance departed")
        if finding.entity_type == "cloud_resource":
            query_parts.append("virtual machine CPU production dev disk snapshot")
        else:
            query_parts.append("licence inactive sign-in downgrade email departed")
        query_parts.append("approval escalation wave SLA")

        return self.retrieve(" ".join(p for p in query_parts if p), top_k=top_k)
