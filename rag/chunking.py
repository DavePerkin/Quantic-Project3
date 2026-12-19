"""Parse the policy corpus (Markdown, HTML, PDF) and split it into heading-aware chunks.

Design:
- Every policy is organised as numbered sections ("## 4. Requesting PTO") with numbered
  sub-sections ("### 4.2 Notice requirements"). Each sub-section is a natural unit of meaning.
- Chunk = one sub-section, with a context header so the chunk is understandable on its own.
- Very short neighbouring sub-sections are merged so chunks are not too thin.
- Very long sub-sections are split on paragraph boundaries with a small word overlap.
- Everything is deterministic: files are processed in sorted order and no randomness is used.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from rag.config import CORPUS_DIR, MAX_CHUNK_WORDS, MIN_CHUNK_WORDS, OVERLAP_WORDS

MD_HEAD_RE = re.compile(r"^(#{2,3})\s+(\d+(?:\.\d+)?)\.?\s+(.+?)\s*$")
NUM_TITLE_RE = re.compile(r"^(\d+(?:\.\d+)?)\.?\s+(.+?)\s*$")
PDF_L2_RE = re.compile(r"^(\d+)\.\s+(\S.*)$")
PDF_L3_RE = re.compile(r"^(\d+\.\d+)\s+(\S.*)$")


@dataclass
class Section:
    level: int  # 2 = main section, 3 = sub-section
    number: str
    title: str
    parent_number: str
    parent_title: str
    lines: list[str] = field(default_factory=list)

    @property
    def body(self) -> str:
        return "\n".join(self.lines).strip()


@dataclass
class ParsedDoc:
    doc_id: str
    title: str
    source_file: str
    file_type: str
    sections: list[Section]


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    title: str
    section: str  # display label, e.g. "4.2" or "1.1-1.2"
    section_numbers: list[str]
    section_title: str
    heading_path: str
    text: str  # header + body: this is what gets embedded and shown to the LLM
    source_file: str
    file_type: str
    word_count: int

    def to_dict(self) -> dict:
        return asdict(self)


def words(text: str) -> int:
    return len(text.split())


# ---------------------------------------------------------------- parsers


def _split_front_matter(raw: str) -> tuple[dict, str]:
    m = re.match(r"\A---\n(.*?)\n---\n", raw, flags=re.S)
    if not m:
        return {}, raw
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, raw[m.end():]


def _doc_id_from_filename(path: Path) -> str:
    return path.name.split("_", 1)[0]


def parse_markdown(path: Path) -> ParsedDoc:
    raw = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    meta, body = _split_front_matter(raw)
    doc_id = meta.get("doc_id") or _doc_id_from_filename(path)
    title = meta.get("title") or doc_id
    sections: list[Section] = []
    l2_number = l2_title = ""
    cur: Section | None = None
    for line in body.splitlines():
        m = MD_HEAD_RE.match(line)
        if m:
            level = len(m.group(1))
            number, sec_title = m.group(2), m.group(3)
            if level == 2:
                l2_number, l2_title = number, sec_title
                cur = Section(2, number, sec_title, "", "")
            else:
                cur = Section(3, number, sec_title, l2_number, l2_title)
            sections.append(cur)
        elif cur is not None:
            cur.lines.append(line)
    return ParsedDoc(doc_id, title, path.name, "markdown", sections)


def parse_html(path: Path) -> ParsedDoc:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
    meta_id = soup.find("meta", attrs={"name": "doc_id"})
    doc_id = meta_id["content"] if meta_id and meta_id.get("content") else _doc_id_from_filename(path)
    title = soup.title.get_text(strip=True) if soup.title else doc_id
    sections: list[Section] = []
    l2_number = l2_title = ""
    cur: Section | None = None
    for el in soup.body.find_all(["h2", "h3", "p", "li", "tr"]):
        if el.name in ("h2", "h3"):
            m = NUM_TITLE_RE.match(el.get_text(" ", strip=True))
            if not m:
                continue
            number, sec_title = m.group(1), m.group(2)
            if el.name == "h2":
                l2_number, l2_title = number, sec_title
                cur = Section(2, number, sec_title, "", "")
            else:
                cur = Section(3, number, sec_title, l2_number, l2_title)
            sections.append(cur)
        elif cur is not None:
            if el.name == "tr":
                cells = [c.get_text(" ", strip=True) for c in el.find_all(["th", "td"])]
                text = " | ".join(cells)
            else:
                text = el.get_text(" ", strip=True)
            if text:
                cur.lines.append(("- " + text) if el.name == "li" else text)
                cur.lines.append("")
    return ParsedDoc(doc_id, title, path.name, "html", sections)


def parse_pdf(path: Path) -> ParsedDoc:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    raw = "\n".join((page.extract_text() or "") for page in reader.pages)
    lines = []
    for line in raw.splitlines():
        line = re.sub(r"[ \t\u00a0]+", " ", line).strip()  # PDF text often contains tabs/odd spaces
        if line:
            lines.append(line)
    doc_id = _doc_id_from_filename(path)
    title = lines[1] if len(lines) > 1 else doc_id
    sections: list[Section] = []
    l2_number = l2_title = ""
    cur: Section | None = None
    for line in lines[2:]:
        m3, m2 = PDF_L3_RE.match(line), PDF_L2_RE.match(line)
        if m3:
            cur = Section(3, m3.group(1), m3.group(2), l2_number, l2_title)
            sections.append(cur)
        elif m2:
            l2_number, l2_title = m2.group(1), m2.group(2)
            cur = Section(2, l2_number, l2_title, "", "")
            sections.append(cur)
        elif cur is not None:
            cur.lines.append(line)
    return ParsedDoc(doc_id, title, path.name, "pdf", sections)


PARSERS = {".md": parse_markdown, ".html": parse_html, ".htm": parse_html, ".pdf": parse_pdf}


def parse_file(path: Path) -> ParsedDoc:
    return PARSERS[path.suffix.lower()](path)


# ---------------------------------------------------------------- chunking


def _units_for_group(doc: ParsedDoc, l2: Section, subs: list[Section]) -> list[dict]:
    """Chunkable units inside one main section: its own intro text (if any) plus each sub-section."""
    units = []
    if l2.body:
        units.append({"numbers": [l2.number], "titles": [l2.title], "body": l2.body,
                      "parent_number": l2.number, "parent_title": l2.title})
    for s in subs:
        if s.body:
            units.append({"numbers": [s.number], "titles": [s.title], "body": s.body,
                          "parent_number": l2.number, "parent_title": l2.title})
    return units


def _merge(a: dict, b: dict) -> dict:
    sub_heading = f"{b['numbers'][0]} {b['titles'][0]}"
    return {
        "numbers": a["numbers"] + b["numbers"],
        "titles": a["titles"] + b["titles"],
        "body": a["body"] + "\n\n" + sub_heading + "\n" + b["body"],
        "parent_number": a["parent_number"],
        "parent_title": a["parent_title"],
    }


def _merge_small(units: list[dict]) -> list[dict]:
    merged: list[dict] = []
    for u in units:
        if merged and words(merged[-1]["body"]) < MIN_CHUNK_WORDS:
            merged[-1] = _merge(merged[-1], u)
        else:
            merged.append(u)
    if len(merged) > 1 and words(merged[-1]["body"]) < MIN_CHUNK_WORDS:
        last = merged.pop()
        merged[-1] = _merge(merged[-1], last)
    return merged


def _split_long(body: str) -> list[str]:
    """Split on paragraph boundaries into parts of at most MAX_CHUNK_WORDS, with a word overlap."""
    if words(body) <= MAX_CHUNK_WORDS:
        return [body]
    paras = [p for p in re.split(r"\n\s*\n", body) if p.strip()]
    parts, cur = [], []
    for p in paras:
        if cur and words("\n\n".join(cur + [p])) > MAX_CHUNK_WORDS:
            parts.append("\n\n".join(cur))
            tail = " ".join("\n\n".join(cur).split()[-OVERLAP_WORDS:])
            cur = [tail, p]
        else:
            cur.append(p)
    if cur:
        parts.append("\n\n".join(cur))
    return parts


def _label(numbers: list[str]) -> str:
    return numbers[0] if len(numbers) == 1 else f"{numbers[0]}-{numbers[-1]}"


def build_chunks(doc: ParsedDoc) -> list[Chunk]:
    chunks: list[Chunk] = []
    l2_list = [s for s in doc.sections if s.level == 2]
    for l2 in l2_list:
        subs = [s for s in doc.sections if s.level == 3 and s.parent_number == l2.number]
        for u in _merge_small(_units_for_group(doc, l2, subs)):
            label = _label(u["numbers"])
            section_title = "; ".join(u["titles"])
            heading_path = f"{doc.title} > {u['parent_number']}. {u['parent_title']}"
            if u["numbers"][0] != u["parent_number"]:
                heading_path += f" > {label} {section_title}"
            parts = _split_long(u["body"])
            for i, part in enumerate(parts, start=1):
                suffix = f"#{i}" if len(parts) > 1 else ""
                header = f"{heading_path} ({doc.doc_id})"
                if len(parts) > 1:
                    header += f" [part {i} of {len(parts)}]"
                text = f"{header}\n{part}"
                chunks.append(Chunk(
                    chunk_id=f"{doc.doc_id}:{label}{suffix}",
                    doc_id=doc.doc_id, title=doc.title, section=label,
                    section_numbers=list(u["numbers"]), section_title=section_title,
                    heading_path=heading_path, text=text, source_file=doc.source_file,
                    file_type=doc.file_type, word_count=words(text),
                ))
    return chunks


def load_corpus(corpus_dir: Path = CORPUS_DIR) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(Path(corpus_dir).iterdir()):
        if path.suffix.lower() in PARSERS:
            chunks.extend(build_chunks(parse_file(path)))
    return chunks


def save_chunks(chunks: list[Chunk], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c.to_dict(), ensure_ascii=False) + "\n")


def load_chunks(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
