"""Local embedding model (ONNX, multilingual). Downloaded when the image is built: python -m assistant.memory.embedmodel

Pinned: the build fails if the revision or a file of the model changes on Hugging Face (SHA-256 digests).
Changing the model = update REVISION and FILES, then reindex the whole memory (vectors do not mix).
"""
import hashlib
import os

REPO = "Xenova/multilingual-e5-base"   # intfloat/multilingual-e5-base, int8 quantized
REVISION = "1ec9243030a27d1a115d5c340572074c125b58b2"
FILES = {
    "onnx/model_quantized.onnx": "df7a9a29309e3ad491e1783adf8baee710262cc06079c7cbab63c630277fac94",
    "config.json": "4c27930e59106027abab56f7531c1fa6b14bbf31e8229ec36d68affa4e869bcd",
    "special_tokens_map.json": "06e405a36dfe4b9604f484f6a1e619af1a7f7d09e34a8555eb0b77b66318067f",
    "tokenizer.json": "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626",
    "tokenizer_config.json": "efb5c0d09722e5fe59a462cd2a9976ee216d55b037597d997cd3fe833216da15",
}
DIM = 768
CACHE = os.environ.get("EMBED_CACHE", "/srv/models")


def load(threads: int | None = None):
    from fastembed import TextEmbedding
    from fastembed.common.model_description import ModelSource, PoolingType
    if REPO not in {m["model"] for m in TextEmbedding.list_supported_models()}:
        TextEmbedding.add_custom_model(model=REPO, pooling=PoolingType.MEAN, normalization=True,
                                       sources=ModelSource(hf=REPO), dim=DIM, model_file="onnx/model_quantized.onnx")
    return TextEmbedding(REPO, cache_dir=CACHE, threads=threads)


def verify():
    snap = os.path.join(CACHE, f"models--{REPO.replace('/', '--')}", "snapshots", REVISION)
    if not os.path.isdir(snap):
        raise SystemExit(f"Unexpected revision of the model {REPO} (expected {REVISION}): "
                         f"{os.listdir(os.path.dirname(snap)) if os.path.isdir(os.path.dirname(snap)) else '-'}")
    for name, want in FILES.items():
        h = hashlib.sha256()
        with open(os.path.join(snap, name), "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        if h.hexdigest() != want:
            raise SystemExit(f"Unexpected digest for {name}: {h.hexdigest()}")


if __name__ == "__main__":
    m = load()
    verify()
    print("model ready and verified:", REPO, REVISION[:12], len(next(iter(m.embed(["query: test"])))))
