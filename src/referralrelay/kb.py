"""FR-5 knowledge base and dense retrieval (spec §5.5, §8.5).

Splits the four synthetic policy documents in data/kb/ into section chunks
(FR-5.3), embeds them with the local embedding server's 768-dim output
(FR-5.4), and stores vectors in a local ChromaDB collection with cosine
distance. `search_policy` (FR-9.2) returns the top-k `RetrievedChunk`s,
each carrying its `kb:{doc_id}#{section}` citation key (FR-5.6).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import chromadb
from chromadb.errors import NotFoundError
from openai import OpenAI

from referralrelay.llm import ROOT, load_config
from referralrelay.schemas import IntakeRecord, RetrievedChunk

COLLECTION_NAME = "kb_policies"
_EMBED_DIM = 768  # FR-5.4: 768-dimension output


# ---------------------------------------------------------------------------
# Chunking (FR-5.2/FR-5.3)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class KbDoc:
    doc_id: str
    payer: str
    version: str
    front_matter: dict[str, str]
    sections: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    section: str
    text: str

    @property
    def chunk_id(self) -> str:
        return f"{self.doc_id}#{self.section}"


_HEADING_RE = re.compile(r"^## (.+)$")


def parse_kb_docs(kb_dir: Path) -> list[KbDoc]:
    """Parse front matter + `## section` chunks from every KB markdown file."""
    docs = []
    for path in sorted(Path(kb_dir).glob("*.md")):
        front_matter: dict[str, str] = {}
        sections: dict[str, str] = {}
        current: str | None = None
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("# "):
                continue
            if (m := _HEADING_RE.match(line)):
                current = m.group(1).strip()
                sections[current] = ""
                continue
            if current is None:
                if ":" in line and line and not line.startswith(" "):
                    key, value = line.split(":", 1)
                    front_matter[key.strip()] = value.strip()
                continue
            sections[current] += line + "\n"
        for section, text in sections.items():
            sections[section] = text.strip()
        docs.append(
            KbDoc(
                doc_id=front_matter.get("doc_id", path.stem),
                payer=front_matter.get("payer", ""),
                version=front_matter.get("version", ""),
                front_matter=front_matter,
                sections=sections,
            )
        )
    return docs


def chunk_docs(docs: list[KbDoc]) -> list[Chunk]:
    return [Chunk(doc_id=d.doc_id, section=s, text=t) for d in docs for s, t in d.sections.items()]


# ---------------------------------------------------------------------------
# Embeddings (FR-5.4)
# ---------------------------------------------------------------------------


def embed_texts(texts: list[str], *, base_url: str | None = None,
                model: str | None = None, dimensions: int = _EMBED_DIM) -> list[list[float]]:
    """Embed via the local llama-server's OpenAI-compatible endpoint."""
    config = load_config().get("embeddings", {})
    base_url = base_url or config["base_url"]
    model = model or config["model"]
    client = OpenAI(base_url=base_url, api_key="local")
    response = client.embeddings.create(model=model, input=texts)
    vectors = [list(item.embedding) for item in response.data]
    for vector in vectors:
        if len(vector) != dimensions:
            raise ValueError(f"expected {dimensions}-dim embeddings, got {len(vector)}")
    return vectors


# ---------------------------------------------------------------------------
# Index (FR-5.4)
# ---------------------------------------------------------------------------


def make_client(chroma_dir: Path, *, persistent: bool = True):
    """ChromaDB client: persistent at data/chroma (git-ignored) by default."""
    if persistent:
        return chromadb.PersistentClient(path=str(Path(chroma_dir)))
    return chromadb.EphemeralClient()


def build_index(kb_dir: Path, client, dimensions: int = _EMBED_DIM):
    """Delete-and-recreate the KB collection (KB is tiny: 16 chunks)."""
    try:
        client.delete_collection(COLLECTION_NAME)
    except NotFoundError:  # first run: collection does not exist yet
        pass
    collection = client.create_collection(COLLECTION_NAME, metadata={"hnsw:space": "cosine"})
    chunks = chunk_docs(parse_kb_docs(kb_dir))
    collection.add(
        ids=[c.chunk_id for c in chunks],
        embeddings=embed_texts([c.text for c in chunks], dimensions=dimensions),
        metadatas=[{"doc_id": c.doc_id, "section": c.section} for c in chunks],
        documents=[c.text for c in chunks],
    )
    return collection


def _open_collection(collection, chroma_dir: Path | None):
    if collection is not None:
        return collection
    config = load_config()
    chroma_dir = chroma_dir or ROOT / config["paths"]["chroma"]
    client = make_client(chroma_dir)
    return client.get_collection(COLLECTION_NAME)


# ---------------------------------------------------------------------------
# Search (FR-5.5/FR-5.6, FR-9.2)
# ---------------------------------------------------------------------------


def search_policy(query: str, top_k: int = 5, *, collection=None,
                  chroma_dir: Path | None = None) -> list[RetrievedChunk]:
    """Top-k chunks by cosine similarity. Chroma reports cosine *distance*,
    so the returned score is the similarity `1 - distance`."""
    collection = _open_collection(collection, chroma_dir)
    q_embeddings = embed_texts([query])
    result = collection.query(
        query_embeddings=q_embeddings,
        n_results=top_k,
        include=["metadatas", "documents", "distances"],
    )
    chunks = []
    for row in zip(result["ids"][0], result["metadatas"][0], result["documents"][0],
                   result["distances"][0]):
        chunk_id, meta, text, distance = row
        chunks.append(
            RetrievedChunk(
                chunk_id=chunk_id,
                doc_id=meta["doc_id"],
                section=meta["section"],
                text=text,
                score=1.0 - float(distance),
            )
        )
    return chunks


def build_query(record: IntakeRecord) -> str:
    """FR-5.5: compact one-line query from diagnoses, functional mobility,
    and requested setting (embedding model expects a single short input)."""
    parts = [f"{d.icd10} {d.description}".strip() for d in record.clinical.diagnoses]
    if record.clinical.functional_mobility is not None:
        parts.append(f"functional mobility level {record.clinical.functional_mobility}")
    if record.referral.requested_setting:
        parts.append(f"requested setting {record.referral.requested_setting}")
    return ", ".join(p for p in parts if p)
