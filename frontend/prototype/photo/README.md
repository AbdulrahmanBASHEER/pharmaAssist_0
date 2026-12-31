# The reader of medicine boxes

`photo.js` reads a photo of a box in the browser with these files. The photo stays on the device.

| File | What it is | Licence |
| --- | --- | --- |
| `det.onnx` | PP-OCRv6 small, finds the lines of print | Apache 2.0, PaddlePaddle authors |
| `rec.onnx`, `chars.json` | PP-OCRv6 small, reads a line. Only its Latin characters were kept | Apache 2.0, PaddlePaddle authors |
| `ort.wasm.min.js`, `ort-wasm-simd-threaded.mjs`, `ort-wasm.wasm.gz` | onnxruntime-web 1.31.1, which runs them | MIT, Microsoft |
| `names.json` | The names a box here can carry, written by `database/palestine/build_demo.py` | This project |

The two networks come from the [rapidocr](https://pypi.org/project/rapidocr/) 3.10.1 package (Apache 2.0). `model/make_browser_reader.py` makes the smaller copies: weights kept as float16, and the reader without the characters no box here uses. That brings the first download from 31 MB of networks to 11 MB, 15 MB with the runtime.
