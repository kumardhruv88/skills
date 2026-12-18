# Model formats and loading risk

| Format / call | Can run code on load? | Safer alternative |
|---|---|---|
| `.safetensors` | No (JSON header + raw tensors) | Already safe; still verify hashes |
| GGUF | No code; parser bugs possible | Keep llama.cpp updated |
| ONNX | No Python code; custom operators load native libraries | Disallow custom op libraries from untrusted sources |
| PyTorch `.pt`/`.pth`/`.bin` (zip or legacy) | **Yes** (pickle) | safetensors; `weights_only=True` |
| `.ckpt` (Lightning etc.) | **Yes** (pickle) | Export weights to safetensors in a sandbox |
| `.pkl`, `.pickle`, `.joblib`, `.dill` | **Yes** | skops (scikit-learn, with trusted-types), ONNX export |
| `np.load(..., allow_pickle=True)` | **Yes** for object arrays | `allow_pickle=False` |
| Keras `.keras` (v3 format) with Lambda layers | **Yes** (serialised Python) | `safe_mode=True` (default) on Keras 3.9+, avoid Lambda |
| Keras legacy `.h5` with Lambda layers | **Yes**; `safe_mode` does not apply to `.h5` | Reject untrusted `.h5`; convert trusted models to `.keras` |
| TensorFlow SavedModel | Graph ops can read/write files | Load only trusted models; sandbox |
| `trust_remote_code=True` | **Yes** (downloads and runs Python) | Read the code; pin revision; avoid |

## Safe loading snippets
```python
import torch
from safetensors.torch import load_file

state = load_file("model.safetensors")                                   # preferred
state = torch.load("model.pt", map_location="cpu", weights_only=True)   # if you must take a .pt

from huggingface_hub import snapshot_download
path = snapshot_download("org/model", revision="<commit-sha>",
                         allow_patterns=["*.safetensors", "*.json", "tokenizer*"])
```

## Free scanners
| Tool | Licence | Notes |
|---|---|---|
| `scripts/scan_pickle.py` (this skill) | MIT | Stdlib only, offline, opcode-level, zip-aware |
| modelscan (ProtectAI) | Apache-2.0 | Pickle, H5, SavedModel; CI-friendly |
| picklescan | MIT | Used by Hugging Face Hub |
| fickling (Trail of Bits) | LGPL-3.0 | Decompiles pickles to Python for review |
