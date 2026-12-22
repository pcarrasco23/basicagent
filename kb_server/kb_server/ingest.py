"""Load .md / .txt files and MedQuAD-style .xml files into the knowledge base.

Usage: python -m kb_server.ingest [--reset] <file-or-folder> [...]

--reset empties the knowledge base first. Each document is stored under its path
relative to the folder given, so files with the same name in different
subfolders don't replace each other.
"""
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from . import vectorstore

SUFFIXES = {".md", ".txt", ".xml"}


def _clean(text: str) -> str:
    """Collapse the XML's indentation: one space within lines, single newlines between."""
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\s*\n\s*", "\n", text).strip()


def medquad_chunks(path: Path) -> list[str]:
    """One chunk per question/answer pair (long answers are split, each piece keeping
    the question). Pairs with an empty answer are skipped: MedQuAD removed the answers
    from its ADAM, Drugs and Herbs collections for copyright reasons."""
    chunks = []
    for pair in ET.parse(path).iter("QAPair"):
        question = _clean(pair.findtext("Question") or "")
        answer = _clean(pair.findtext("Answer") or "")
        if not answer:
            continue
        # ~800 chars keeps question + piece inside the embedding model's 256-token window.
        for piece in vectorstore.chunk_text(answer, size=800, overlap=100):
            chunks.append(f"Question: {question}\nAnswer: {piece}")
    return chunks


def ingest_file(path: Path, source: str) -> int:
    if path.suffix == ".xml":
        return vectorstore.add_chunks(medquad_chunks(path), source)
    return vectorstore.add_document(path.read_text(encoding="utf-8"), source)


def main(paths: list[str], reset: bool = False) -> None:
    files: list[tuple[Path, str]] = []
    for p in map(Path, paths):
        if p.is_dir():
            files += [(f, f.relative_to(p).as_posix()) for f in sorted(p.rglob("*"))
                      if f.suffix in SUFFIXES and f.is_file()
                      and not any(part.startswith(".") for part in f.relative_to(p).parts)]
        else:
            files.append((p, p.name))

    if reset:
        vectorstore.reset()
        print("Knowledge base cleared")

    verbose = len(files) <= 50
    total = 0
    for i, (f, source) in enumerate(files, 1):
        n = ingest_file(f, source)
        total += n
        if verbose:
            print(f"{source}: {n} chunks")
        elif i % 250 == 0 or i == len(files):
            print(f"{i}/{len(files)} files, {total} chunks", flush=True)
    print(f"Done: {len(files)} files, {total} chunks")


if __name__ == "__main__":
    args = sys.argv[1:]
    reset = "--reset" in args
    paths = [a for a in args if a != "--reset"]
    if not paths:
        sys.exit("Usage: python -m kb_server.ingest [--reset] <file-or-folder> [...]")
    main(paths, reset=reset)
