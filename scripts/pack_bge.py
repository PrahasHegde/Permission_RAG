"""Creates data/models/bge-small-en-v1.5/weights.npz. Only needed to rebuild that file.

    python scripts/pack_bge.py model.safetensors [model.onnx tokenizer.json]

model.safetensors: https://huggingface.co/BAAI/bge-small-en-v1.5. With the other two files (from Xenova/bge-small-en-v1.5)
it also compares prag/bge.py with the original; that needs `pip install onnxruntime "tokenizers>=1.0"`.
"""
import json
import random
import struct
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FOLDER = ROOT / "data" / "models" / "bge-small-en-v1.5"


def read_safetensors(path):
    raw = Path(path).read_bytes()
    size = struct.unpack("<Q", raw[:8])[0]
    types = {"F32": np.float32, "F16": np.float16}
    return {k: np.frombuffer(raw[8 + size + v["data_offsets"][0] : 8 + size + v["data_offsets"][1]], types[v["dtype"]]).reshape(v["shape"])
            for k, v in json.loads(raw[8 : 8 + size]).items() if k != "__metadata__" and v["dtype"] in types}


def pack(source):
    out = {}
    for name, a in read_safetensors(source).items():
        a = a.astype(np.float32)
        if name.startswith("pooler."):
            continue  # not used by this model
        if a.ndim == 2:
            scale = np.maximum(np.abs(a).max(1, keepdims=True), 1e-9) / 127
            out[name], out[name + ":scale"] = np.round(a / scale).astype(np.int8), scale
        else:
            out[name] = a
    np.savez_compressed(FOLDER / "weights.npz", **out)


def compare(onnx, tokenizer_file):
    import onnxruntime
    from tokenizers import Tokenizer

    from prag.bge import BGE, MAX_TOKENS

    ours = BGE(FOLDER)
    theirs, session = Tokenizer.from_file(tokenizer_file).compile(), onnxruntime.InferenceSession(onnx)
    texts = [p.read_text(encoding="utf-8") for p in (ROOT / "data" / "docs").rglob("*.md")]
    texts += ["", "Héllo naïve Ünïcode ŒUVRE", "$185,000–$215,000 (Q3)", "日本語 mixed 漢字", "a" * 150, "tab\tnew\nline\x00\u200b\ufeff", "🎉 emoji e\u0301", "İstanbul ß ﬁ Σς"]
    rng = random.Random(1)
    alphabet = "abcdefgh ABC 0123 .,;:!?-_()[]{}'\"€£ñçÅ漢\u00a0\u2014\u2019\u0301"
    fuzz = ["".join(rng.choice(alphabet) for _ in range(rng.randint(1, 80))) for _ in range(5000)]
    different = [t for t in texts + fuzz if ours.tokenizer.encode(t) != _cut(list(theirs.encode(t, padding=None, truncation=None).ids), MAX_TOKENS)]
    print(f"tokenizer: {len(different)} of {len(texts) + len(fuzz)} texts differ", [ascii(t) for t in different[:5]])
    worst = 1.0
    for t in texts + fuzz[:50]:
        ids = np.array([ours.tokenizer.encode(t)])
        v = session.run(None, {"input_ids": ids, "attention_mask": np.ones_like(ids), "token_type_ids": np.zeros_like(ids)})[0][0, 0]
        worst = min(worst, float(ours.embed(t) @ v / np.linalg.norm(v)))
    print(f"vectors: lowest cosine similarity to the original {worst:.5f}")


def _cut(ids, limit):
    return ids if len(ids) <= limit else [*ids[: limit - 1], ids[-1]]


if __name__ == "__main__":
    pack(sys.argv[1])
    print(f"weights.npz: {(FOLDER / 'weights.npz').stat().st_size / 1e6:.1f} MB")
    if len(sys.argv) > 2:
        compare(sys.argv[2], sys.argv[3])
