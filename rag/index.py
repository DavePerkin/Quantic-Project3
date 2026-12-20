"""Build and query the vector index (Chroma), and look up policy sections by number."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from rag.chunking import Chunk, load_chunks, load_corpus, save_chunks
from rag.config import CHROMA_DIR, COLLECTION, CORPUS_DIR, TOP_K
from rag.embeddings import embed_documents, embed_query

CHUNKS_FILE = CHROMA_DIR / "chunks.jsonl"


def _client():
    import chromadb  # imported lazily: the web process never needs it, only the index builder and the MCP server do

    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(CHROMA_DIR))


def _metadata(c: Chunk) -> dict:
    return {
        "doc_id": c.doc_id, "title": c.title, "section": c.section,
        "section_numbers": "|".join(c.section_numbers), "section_title": c.section_title,
        "heading_path": c.heading_path, "source_file": c.source_file,
        "file_type": c.file_type, "word_count": c.word_count,
    }


def build_index(corpus_dir: Path = CORPUS_DIR) -> dict:
    """Parse, chunk, embed and store the whole corpus. Safe to re-run: it rebuilds from scratch."""
    chunks = load_corpus(corpus_dir)
    if not chunks:
        raise RuntimeError(f"No chunks produced from {corpus_dir}")
    save_chunks(chunks, CHUNKS_FILE)

    client = _client()
    try:
        client.delete_collection(COLLECTION)
    except Exception:
        pass
    col = client.get_or_create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})

    batch = 64
    for i in range(0, len(chunks), batch):
        part = chunks[i:i + batch]
        col.add(
            ids=[c.chunk_id for c in part],
            documents=[c.text for c in part],
            embeddings=embed_documents([c.text for c in part]),
            metadatas=[_metadata(c) for c in part],
        )
    _chunk_rows.cache_clear()
    return {"documents": len({c.doc_id for c in chunks}), "chunks": len(chunks)}


def index_ready() -> bool:
    try:
        return _client().get_collection(COLLECTION).count() > 0 and CHUNKS_FILE.exists()
    except Exception:
        return False


def index_files_present() -> bool:
    """Cheap check (no Chroma import) used by the web process and /health."""
    return CHUNKS_FILE.exists() and (CHROMA_DIR / "chroma.sqlite3").exists()


def ensure_index() -> None:
    """Build the index if it does not exist yet (used on first start, e.g. after a deploy)."""
    if not index_files_present() or not index_ready():
        build_index()


def _snippet(text: str, n: int = 240) -> str:
    body = text.split("\n", 1)[1] if "\n" in text else text
    body = " ".join(body.split())
    return body if len(body) <= n else body[:n].rstrip() + "..."


def search(query: str, k: int = TOP_K, doc_ids: list[str] | None = None) -> list[dict]:
    """Top-k semantic search. Returns chunks with a cosine-similarity score (higher is better)."""
    ensure_index()
    col = _client().get_collection(COLLECTION)
    where = None
    if doc_ids:
        where = {"doc_id": doc_ids[0]} if len(doc_ids) == 1 else {"doc_id": {"$in": doc_ids}}
    res = col.query(query_embeddings=[embed_query(query)], n_results=k, where=where,
                    include=["documents", "metadatas", "distances"])
    out = []
    for i, cid in enumerate(res["ids"][0]):
        md, text = res["metadatas"][0][i], res["documents"][0][i]
        out.append({
            "chunk_id": cid, "doc_id": md["doc_id"], "title": md["title"],
            "section": md["section"], "section_numbers": md["section_numbers"].split("|"),
            "section_title": md["section_title"], "heading_path": md["heading_path"], "score": round(1 - res["distances"][0][i], 4),
            "text": text, "snippet": _snippet(text),
        })
    return out


@lru_cache(maxsize=1)
def _chunk_rows() -> list[dict]:
    ensure_index()
    return load_chunks(CHUNKS_FILE)


def get_section(doc_id: str, section: str) -> list[dict]:
    """Return the chunk(s) that contain a section number such as '4.2' (or all of main section '4')."""
    section = section.strip().lstrip("§").rstrip(".")
    rows = []
    for r in _chunk_rows():
        if r["doc_id"] != doc_id:
            continue
        nums = r["section_numbers"]
        if section in nums or any(n.startswith(section + ".") for n in nums):
            rows.append({"chunk_id": r["chunk_id"], "doc_id": r["doc_id"], "title": r["title"],
                         "section": r["section"], "section_numbers": r["section_numbers"],
                         "section_title": r["section_title"], "text": r["text"],
                         "snippet": _snippet(r["text"])})
    return rows


def list_documents() -> list[dict]:
    seen: dict[str, dict] = {}
    for r in _chunk_rows():
        d = seen.setdefault(r["doc_id"], {"doc_id": r["doc_id"], "title": r["title"],
                                          "source_file": r["source_file"], "chunks": 0})
        d["chunks"] += 1
    return sorted(seen.values(), key=lambda d: d["doc_id"])
