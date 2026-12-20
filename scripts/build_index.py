"""Build (or rebuild) the policy index.  Usage:  python scripts/build_index.py"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rag.chunking import load_corpus  # noqa: E402
from rag.index import build_index  # noqa: E402

if __name__ == "__main__":
    chunks = load_corpus()
    per_doc = Counter(c.doc_id for c in chunks)
    wc = [c.word_count for c in chunks]
    print(f"Parsed {len(per_doc)} documents into {len(chunks)} chunks "
          f"(words per chunk: min {min(wc)}, avg {sum(wc) // len(wc)}, max {max(wc)})")
    for doc_id, n in sorted(per_doc.items()):
        print(f"  {doc_id:15s} {n:3d} chunks")
    print("Embedding and indexing (first run downloads the embedding model)...")
    print(build_index())
    print("Done.")
