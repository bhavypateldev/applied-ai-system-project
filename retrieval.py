"""Local retrieval layer for the PawPal+ Care Advisor.

This is the "R" in RAG, done with **zero API cost**. Instead of paying for an
embedding model, it builds a tiny TF-IDF index over the markdown files in
``knowledge/`` and ranks them against a question with cosine similarity. There
is no network call here at all — retrieval is free and offline, so the only
tokens the AI feature ever spends are on the final answer (see ``advisor.py``).

TF-IDF in one breath:
* **TF** (term frequency) — how often a word appears in a document.
* **IDF** (inverse document frequency) — how rare that word is across all
  documents, so common words like "the" count for little and distinctive words
  like "heartworm" count for a lot.
* Each document (and the query) becomes a weighted, unit-length vector; the
  cosine (dot product of the unit vectors) is the similarity score in ``[0, 1]``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

# Split text into lowercase alphanumeric word tokens.
_TOKEN_RE = re.compile(r"[a-z0-9]+")

# A small stopword list so ranking keys on meaningful words, not filler.
_STOPWORDS: set[str] = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "can", "do", "does",
    "for", "from", "how", "i", "if", "in", "is", "it", "its", "my", "of", "on",
    "or", "so", "the", "to", "up", "was", "what", "when", "which", "who", "why",
    "with", "you", "your", "should", "would", "could", "will", "they", "them",
    "this", "that", "these", "those", "there", "their",
}


def _stem(word: str) -> str:
    """Crudely fold common English suffixes so 'puppy'/'puppies' and
    'feed'/'feeding' match. Not linguistically perfect, but it noticeably
    improves recall for a keyword index without any external library."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"  # puppies -> puppy
    if len(word) > 6 and word.endswith("ing"):
        return word[:-3]  # feeding -> feed (but keep 'caring', avoiding 'car')
    if len(word) > 4 and word.endswith("ed"):
        return word[:-2]  # brushed -> brush
    if len(word) > 4 and word.endswith("es"):
        return word[:-2]  # boxes -> box
    if len(word) > 3 and word.endswith("s"):
        return word[:-1]  # dogs -> dog, meals -> meal
    return word


def tokenize(text: str) -> list[str]:
    """Lowercase, split into word tokens, drop stopwords, and light-stem."""
    return [
        _stem(tok)
        for tok in _TOKEN_RE.findall(text.lower())
        if tok not in _STOPWORDS
    ]


@dataclass
class Document:
    """One knowledge-base entry: an id, a human title, its raw text, and the
    source it came from (which lets the retriever mix multiple data sources)."""

    doc_id: str
    title: str
    text: str
    source: str = "knowledge base"
    tokens: list[str] = field(default_factory=list)


class Retriever:
    """A tiny TF-IDF search index over a set of :class:`Document` objects."""

    def __init__(self, documents: list[Document]) -> None:
        """Index the documents: compute IDF weights and unit-length TF-IDF vectors."""
        self.documents = documents
        self._idf: dict[str, float] = self._compute_idf(documents)
        # Pre-compute one normalized TF-IDF vector per document for fast scoring.
        self._vectors: list[dict[str, float]] = [
            self._vectorize(doc.tokens) for doc in documents
        ]

    @staticmethod
    def _load_documents(
        path: str | Path, source_label: str | None = None
    ) -> list[Document]:
        """Load every ``*.md`` file in a directory into :class:`Document` objects.

        The first ``# heading`` line (if present) becomes the title; the file body
        is indexed and later shown as a source. A missing directory yields no
        documents (so an optional custom-docs folder is safe to reference).
        """
        directory = Path(path)
        label = source_label or directory.name
        documents: list[Document] = []
        for md_file in sorted(directory.glob("*.md")):
            raw = md_file.read_text(encoding="utf-8").strip()
            title = md_file.stem.replace("-", " ").title()
            if raw.startswith("#"):
                first_line, _, rest = raw.partition("\n")
                title = first_line.lstrip("# ").strip() or title
                raw = rest.strip() or raw
            documents.append(
                Document(
                    doc_id=md_file.stem,
                    title=title,
                    text=raw,
                    source=label,
                    tokens=tokenize(f"{title} {raw}"),
                )
            )
        return documents

    @classmethod
    def from_directory(
        cls, path: str | Path = "knowledge", source_label: str | None = None
    ) -> "Retriever":
        """Build a retriever from a single directory of ``*.md`` files."""
        return cls(cls._load_documents(path, source_label))

    @classmethod
    def from_directories(cls, sources) -> "Retriever":
        """Build a retriever from **multiple** data sources (RAG enhancement).

        ``sources`` is an iterable of directory paths, or ``(path, label)`` pairs
        to give each source a friendly name shown in citations. Documents from all
        sources are indexed into one TF-IDF space, so a question can be answered
        from whichever source is most relevant.
        """
        documents: list[Document] = []
        for entry in sources:
            if isinstance(entry, (tuple, list)):
                path, label = entry
            else:
                path, label = entry, None
            documents.extend(cls._load_documents(path, label))
        return cls(documents)

    @classmethod
    def from_default_sources(cls) -> "Retriever":
        """The app's default: the curated core KB plus optional custom docs."""
        return cls.from_directories(
            [("knowledge", "core KB"), ("custom_knowledge", "custom docs")]
        )

    @staticmethod
    def _compute_idf(documents: list[Document]) -> dict[str, float]:
        """Smoothed inverse document frequency for every term in the corpus."""
        total = len(documents) or 1
        doc_freq: dict[str, int] = {}
        for doc in documents:
            for term in set(doc.tokens):
                doc_freq[term] = doc_freq.get(term, 0) + 1
        # +1 smoothing avoids division by zero and dampens very rare terms.
        return {
            term: math.log((total + 1) / (freq + 1)) + 1.0
            for term, freq in doc_freq.items()
        }

    def _vectorize(self, tokens: list[str]) -> dict[str, float]:
        """Turn a token list into a unit-length TF-IDF vector (dict term->weight)."""
        if not tokens:
            return {}
        counts: dict[str, int] = {}
        for term in tokens:
            counts[term] = counts.get(term, 0) + 1
        length = len(tokens)
        vector = {
            term: (count / length) * self._idf.get(term, 0.0)
            for term, count in counts.items()
        }
        norm = math.sqrt(sum(weight * weight for weight in vector.values()))
        if norm == 0:
            return {}
        return {term: weight / norm for term, weight in vector.items()}

    def retrieve(self, query: str, top_k: int = 3) -> list[tuple[Document, float]]:
        """Return the ``top_k`` documents most similar to ``query``.

        Each result is ``(document, score)`` with ``score`` a cosine similarity
        in ``[0, 1]``; the list is sorted best-first. An empty or all-stopword
        query yields an empty list (which the advisor treats as "no match").
        """
        query_vec = self._vectorize(tokenize(query))
        if not query_vec:
            return []
        scored: list[tuple[Document, float]] = []
        for doc, doc_vec in zip(self.documents, self._vectors):
            # Both vectors are unit length, so the dot product IS the cosine.
            score = sum(weight * doc_vec.get(term, 0.0) for term, weight in query_vec.items())
            if score > 0:
                scored.append((doc, score))
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:top_k]
