"""The embedding model bge-small-en-v1.5 in plain NumPy.

It is an ordinary BERT encoder: 12 layers, 384 numbers per token. Running it here needs no
inference library; the usual ones are too large for a Vercel function. `scripts/pack_bge.py`
creates the weight file and compares the result with the original model.
"""
from __future__ import annotations

import math
import unicodedata
from pathlib import Path

import numpy as np

MAX_TOKENS = 512
_LAYERS, _HEADS, _EPS = 12, 12, 1e-12


class Tokenizer:
    """BERT's uncased WordPiece: lower-case words, split into the longest pieces the vocabulary knows."""

    def __init__(self, vocab_file: Path):
        self.vocab = {piece: i for i, piece in enumerate(vocab_file.read_text(encoding="utf-8").split("\n")) if piece}
        self.unknown, self.start, self.end = (self.vocab[t] for t in ("[UNK]", "[CLS]", "[SEP]"))

    def encode(self, text: str) -> list[int]:
        ids = [i for word in _words(text) for i in self._pieces(word)]
        return [self.start, *ids[: MAX_TOKENS - 2], self.end]

    def _pieces(self, word: str) -> list[int]:
        if len(word) > 100:
            return [self.unknown]
        out, at = [], 0
        while at < len(word):
            for end in range(len(word), at, -1):
                if (i := self.vocab.get(("##" if at else "") + word[at:end])) is not None:
                    break
            else:
                return [self.unknown]
            out.append(i)
            at = end
        return out


def _words(text: str) -> list[str]:
    out = []
    for c in text:
        if c in "\t\n\r":
            out.append(" ")
        elif c in "\x00\ufffd" or unicodedata.category(c)[0] == "C":
            continue
        else:
            out.append(f" {c} " if _is_cjk(ord(c)) else c)
    decomposed = unicodedata.normalize("NFD", "".join(out))
    plain = "".join(c for c in decomposed if unicodedata.category(c) != "Mn").lower()
    return "".join(f" {c} " if _is_punctuation(c) else c for c in plain).split()


def _is_punctuation(c: str) -> bool:
    return 33 <= ord(c) <= 47 or 58 <= ord(c) <= 64 or 91 <= ord(c) <= 96 or 123 <= ord(c) <= 126 or unicodedata.category(c)[0] == "P"


def _is_cjk(n: int) -> bool:
    return (0x4E00 <= n <= 0x9FFF or 0x3400 <= n <= 0x4DBF or 0x20000 <= n <= 0x2A6DF or 0x2A700 <= n <= 0x2CEAF
            or 0xF900 <= n <= 0xFAFF or 0x2F800 <= n <= 0x2FA1F)


class BGE:
    def __init__(self, folder: Path):
        self.tokenizer = Tokenizer(folder / "vocab.txt")
        with np.load(folder / "weights.npz") as f:  # matrices are stored as 8-bit numbers with one scale per row
            self.w = {k: f[k].astype(np.float32) * f[k + ":scale"] if k + ":scale" in f else f[k]
                      for k in f.files if not k.endswith(":scale")}

    def embed(self, text: str) -> np.ndarray:
        """One text at a time, so there is no padding to mask out."""
        w, ids = self.w, self.tokenizer.encode(text)
        x = w["embeddings.word_embeddings.weight"][ids] + w["embeddings.position_embeddings.weight"][: len(ids)] \
            + w["embeddings.token_type_embeddings.weight"][0]
        x = self._norm(x, "embeddings.LayerNorm")
        for n in range(_LAYERS):
            layer = f"encoder.layer.{n}."
            q, k, v = (self._heads(self._linear(x, f"{layer}attention.self.{part}")) for part in ("query", "key", "value"))
            scores = q @ k.transpose(0, 2, 1) / math.sqrt(q.shape[-1])
            scores = np.exp(scores - scores.max(-1, keepdims=True))
            attended = (scores / scores.sum(-1, keepdims=True) @ v).transpose(1, 0, 2).reshape(x.shape)
            x = self._norm(x + self._linear(attended, layer + "attention.output.dense"), layer + "attention.output.LayerNorm")
            wide = _gelu(self._linear(x, layer + "intermediate.dense"))
            x = self._norm(x + self._linear(wide, layer + "output.dense"), layer + "output.LayerNorm")
        meaning = x[0]  # this model puts the meaning of the whole text in its first token
        return meaning / np.linalg.norm(meaning)

    def _linear(self, x: np.ndarray, name: str) -> np.ndarray:
        return x @ self.w[name + ".weight"].T + self.w[name + ".bias"]

    def _norm(self, x: np.ndarray, name: str) -> np.ndarray:
        x = x - x.mean(-1, keepdims=True)
        return x / np.sqrt((x * x).mean(-1, keepdims=True) + _EPS) * self.w[name + ".weight"] + self.w[name + ".bias"]

    @staticmethod
    def _heads(x: np.ndarray) -> np.ndarray:
        return x.reshape(len(x), _HEADS, -1).transpose(1, 0, 2)


def _gelu(x: np.ndarray) -> np.ndarray:
    """x * Φ(x), with the error function approximated to within 1.5e-7 (Abramowitz and Stegun 7.1.26)."""
    z = np.abs(x) / math.sqrt(2)
    t = 1 / (1 + 0.3275911 * z)
    tail = t * (0.254829592 + t * (-0.284496736 + t * (1.421413741 + t * (-1.453152027 + t * 1.061405429)))) * np.exp(-z * z)
    return x * np.where(x > 0, 1 - tail / 2, tail / 2)
