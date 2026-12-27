"""Download only pinned public ONNX weights and tokenizers. No account or user data."""

from pathlib import Path
from hashlib import sha256
import json, urllib.request
from concurrent.futures import ThreadPoolExecutor

REVISIONS = {
    "bge-small-zh-v1.5": "75c43b069aac4d136ba6bc1122f995fedcfd2781",
    "bge-reranker-base": "280bcc27a84e0b898c251e06fddb25171bd9b101",
}


def fetch(model):
    rev = REVISIONS[model]
    directory = Path(__file__).parent / "models" / model
    directory.mkdir(exist_ok=True, parents=True)
    base = "https://huggingface.co"
    with urllib.request.urlopen(
        f"{base}/api/models/Xenova/{model}/revision/{rev}?blobs=true", timeout=40
    ) as response:
        meta = json.load(response)
    for item in meta["siblings"]:
        name = item["rfilename"]
        if name not in ("tokenizer.json", "onnx/model_quantized.onnx"):
            continue
        path = directory / Path(name).name

        def valid(file):
            if not file.exists() or file.stat().st_size != item["size"]:
                return False
            if name.endswith(".json"):
                json.loads(file.read_text("utf8"))
                return True
            return sha256(file.read_bytes()).hexdigest() == item["lfs"]["sha256"]

        if valid(path):
            continue
        temp = path.with_suffix(".partial")
        with (
            urllib.request.urlopen(
                f"{base}/Xenova/{model}/resolve/{rev}/{name}", timeout=100
            ) as req,
            temp.open("wb") as out,
        ):
            while chunk := req.read(1024 * 1024):
                out.write(chunk)
        if not valid(temp):
            raise ValueError("incomplete download " + name)
        temp.replace(path)
        print(model, name, path.stat().st_size, flush=True)


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(fetch, REVISIONS))
