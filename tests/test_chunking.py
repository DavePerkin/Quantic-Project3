"""Chunking tests. They need no network, no embedding model and no API key."""
from rag.chunking import load_corpus
from rag.config import MAX_CHUNK_WORDS

EXPECTED_DOCS = {
    "HR-PTO-001", "HR-HOL-001", "HR-REMOTE-001", "HR-SEC-001", "HR-TAX-001", "HR-EXP-001",
    "HR-BEN-001", "HR-ONB-001", "HR-LEAVE-001", "HR-COC-001", "HR-GEN-001",
    "HR-PERF-001", "HR-SAFE-001", "HR-SEP-001",
}


def test_all_documents_are_parsed():
    chunks = load_corpus()
    assert {c.doc_id for c in chunks} == EXPECTED_DOCS


def test_three_source_formats_are_used():
    assert {c.file_type for c in load_corpus()} == {"markdown", "html", "pdf"}


def test_every_chunk_has_citation_metadata():
    for c in load_corpus():
        assert c.doc_id and c.title and c.section and c.section_title
        assert c.text.strip() and c.source_file


def test_chunk_ids_are_unique():
    ids = [c.chunk_id for c in load_corpus()]
    assert len(ids) == len(set(ids))


def test_chunk_sizes_are_bounded():
    for c in load_corpus():
        assert c.word_count <= MAX_CHUNK_WORDS * 1.4, c.chunk_id


def test_chunking_is_deterministic():
    a = [c.to_dict() for c in load_corpus()]
    b = [c.to_dict() for c in load_corpus()]
    assert a == b


def test_pdf_and_html_sections_found():
    chunks = load_corpus()
    assert sum(c.file_type == "pdf" for c in chunks) >= 8
    assert sum(c.file_type == "html" for c in chunks) >= 8


def test_known_section_exists():
    ids = {c.chunk_id for c in load_corpus()}
    assert any(i.startswith("HR-PTO-001:4.") for i in ids)
