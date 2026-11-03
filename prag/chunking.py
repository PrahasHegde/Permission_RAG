"""Paragraph-aware chunking. Every chunk inherits its document's ACL unchanged."""
from __future__ import annotations

import re


def chunk_text(text: str, max_chars: int = 800, overlap: int = 120) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    pieces: list[str] = []
    for p in paragraphs:
        if len(p) <= max_chars:
            pieces.append(p)
        else:  # hard-split oversized paragraphs with overlap
            step = max_chars - overlap
            pieces.extend(p[i : i + max_chars] for i in range(0, len(p), step))

    chunks: list[str] = []
    buf = ""
    for piece in pieces:
        if buf and len(buf) + len(piece) + 2 > max_chars:
            chunks.append(buf)
            buf = piece
        else:
            buf = f"{buf}\n\n{piece}" if buf else piece
    if buf:
        chunks.append(buf)
    return chunks
