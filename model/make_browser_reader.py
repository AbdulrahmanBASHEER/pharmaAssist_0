"""Make the browser copies of the PP-OCRv6 small networks (Apache 2.0): the reader keeps only Latin characters, and
both keep their weights as float16, which halves the download without changing the arithmetic.

    pip install rapidocr onnx
    python model/make_browser_reader.py <folder of rapidocr>/models frontend/prototype/photo

Afterwards write the new file sizes into `FILES` in `frontend/prototype/photo.js`, and raise `STORE` there so that
browsers fetch the new files."""

import json
import os
import sys

import numpy as np
import onnx
from onnx import helper
from onnx import numpy_helper as h

SOURCE, OUT = sys.argv[1], sys.argv[2]
KEEP = set(map(chr, range(33, 127))) | set("®™°µ×–’éèêëáàâäãåíìîïóòôöõøúùûüçñßæœ")


def save(model, name):
    """Large weights as float16, turned back into float32 when the network starts."""
    graph, casts = model.graph, []
    for weight in list(graph.initializer):
        if weight.data_type == 1 and np.prod(weight.dims) >= 256:
            graph.initializer.remove(weight)
            graph.initializer.append(h.from_array(h.to_array(weight).astype(np.float16), weight.name + "_16"))
            casts.append(helper.make_node("Cast", [weight.name + "_16"], [weight.name], to=1))
    for place, cast in enumerate(casts):
        graph.node.insert(place, cast)
    del graph.value_info[:]
    onnx.checker.check_model(model)
    onnx.save(model, os.path.join(OUT, name))
    print(name, os.path.getsize(os.path.join(OUT, name)), "bytes")


def main():
    save(onnx.load(os.path.join(SOURCE, "PP-OCRv6_det_small.onnx")), "det.onnx")
    model = onnx.load(os.path.join(SOURCE, "PP-OCRv6_rec_small.onnx"))
    listed = next(p for p in model.metadata_props if p.key == "character")
    characters = listed.value.split("\n")
    weights, bias = (next(i for i in model.graph.initializer if i.name == name) for name in ("linear_8.w_0", "linear_8.b_0"))
    w, b = h.to_array(weights), h.to_array(bias)
    keep = [0, *(i + 1 for i, c in enumerate(characters) if c in KEEP), w.shape[1] - 1]          # blank first, space last
    kept = [characters[i - 1] for i in keep[1:-1]]
    weights.CopyFrom(h.from_array(w[:, keep].copy(), weights.name))
    bias.CopyFrom(h.from_array(b[..., keep].copy(), bias.name))
    model.graph.output[0].type.tensor_type.shape.dim[2].dim_value = len(keep)
    listed.value = "\n".join(kept)
    save(model, "rec.onnx")
    with open(os.path.join(OUT, "chars.json"), "w", encoding="utf-8") as handle:
        json.dump(kept, handle, ensure_ascii=False)


if __name__ == "__main__":
    main()
