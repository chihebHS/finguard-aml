"""Retrieval over the curated AML knowledge base (``knowledge/*.md``).

Each ``## Title [id]`` section is a chunk. Retrieval is TF-IDF + cosine similarity:
offline, deterministic and dependency-free (scikit-learn is already installed). The
interface (query -> ranked chunks with ids) is what an embedding index such as
Azure AI Search would expose, so the backend can be swapped without touching the graph.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

KNOWLEDGE_DIR = Path(__file__).resolve().parents[3] / "knowledge"
_SECTION = re.compile(r"^## (?P<title>.+?) \[(?P<id>[a-z0-9-]+)\]\s*$", re.MULTILINE)


@dataclass(frozen=True)
class Chunk:
    id: str
    title: str
    text: str


def load_chunks(directory: Path = KNOWLEDGE_DIR) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(directory.glob("*.md")):
        content = path.read_text(encoding="utf-8")
        matches = list(_SECTION.finditer(content))
        for i, m in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(content)
            body = " ".join(content[m.end() : end].split())
            chunks.append(Chunk(id=m["id"], title=m["title"], text=body))
    return chunks


class KnowledgeBase:
    def __init__(self, chunks: list[Chunk]) -> None:
        self.chunks = chunks
        self.vectorizer = TfidfVectorizer(
            ngram_range=(1, 2), sublinear_tf=True, stop_words="english"
        )
        self.matrix = self.vectorizer.fit_transform([f"{c.title} {c.text}" for c in chunks])
        self.by_id = {c.id: c for c in chunks}

    def search(self, query: str, k: int = 4) -> list[tuple[Chunk, float]]:
        scores = (self.matrix @ self.vectorizer.transform([query]).T).toarray().ravel()
        order = np.argsort(-scores)[:k]
        return [(self.chunks[i], float(scores[i])) for i in order if scores[i] > 0]


@lru_cache(maxsize=1)
def default_knowledge_base() -> KnowledgeBase:
    return KnowledgeBase(load_chunks())
