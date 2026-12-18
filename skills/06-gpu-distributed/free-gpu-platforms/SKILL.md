---
name: free-gpu-platforms
description: Run training, fine-tuning and batch inference on free GPUs - Google Colab free tier, Kaggle Notebooks (GPU T4 x2, weekly quota), Hugging Face ZeroGPU Spaces for demos and Lightning AI's free credits - and survive their limits. Covers picking a platform, session and idle limits, the T4's missing bf16, persistent storage (Drive, Kaggle outputs and datasets), checkpointing before the session ends, resuming in the next session, and the rules that get accounts banned. Includes a standard-library planner that turns a job's compute time and the session limit into a checkpoint interval and session count, and an atomic JSON work ledger so restarted sessions continue where they stopped. Use when a job is longer than one free session, a Colab or Kaggle session keeps disconnecting, you need to choose between Colab and Kaggle, or a run crashes on a T4 with bf16 errors.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/checkpoint_guard.py; runs anywhere, including inside Colab and Kaggle notebooks. Platform limits checked 2026-12-18 and change without notice.
metadata:
  domain: 06-gpu-distributed
  type: playbook
  tier: bronze
  hardware: cpu
  tags: gpu,colab,kaggle,free-tier,checkpointing,resume,t4,zerogpu,training
  verified: "2026-12-18"
  version: "0.1.0"
---

# Free GPU Platforms

Free GPUs are real, but they come with limits: sessions end after some hours, idle tabs are cut off, quotas
run out, and the files on the machine disappear with it. Plan the job around the limits before you start.
Save often to storage that survives the session, and make every run able to continue from the last save.

## When to use
- A training or batch job needs more GPU time than one free session gives.
- "My Colab keeps disconnecting", "Kaggle stopped after 12 hours", "I lost my checkpoints".
- Choosing between Colab, Kaggle and other free options for a fine-tune or an eval run.
- `bf16` errors or very slow bf16 on a T4.

## When not to use
- Will the model fit in the GPU's memory? See `vram-estimation` first.
- Out-of-memory crashes: see `gpu-oom-triage`.
- The fine-tuning recipe itself (LoRA/QLoRA on a T4): see `lora-qlora-finetuning`.
- Paid cloud GPUs: out of scope for this library.

## Procedure

### 1. Pick a platform
Limits checked 2026-12-18. They change often, so check what the platform shows you before you plan.

| Platform | GPU | Limits | Storage that survives | Good for |
|---|---|---|---|---|
| **Kaggle Notebooks** | "GPU T4 x2" (two 16 GB T4s). The P100 was retired on 2026-09-15 | Weekly GPU quota (about 30 h; `kaggle quota` shows yours). About 12 h per session | `/kaggle/working` is saved as the notebook's output when you save a version (about 20 GB). Outputs can become inputs or Datasets | Long, unattended runs: "Save Version" runs the whole notebook in the background |
| **Colab free tier** | Varies; often a T4. Check with `nvidia-smi` | At most 12 h per session, often less. Idle sessions are disconnected. Limits are dynamic and not published | Google Drive (mount it); the VM disk is wiped at the end | Interactive work, short experiments |
| **Hugging Face ZeroGPU Spaces** | A slice of a large GPU, per function call | Daily quota per account (free account: 5 min). Functions default to 60 s | The Space repo | Gradio demos and inference, **not training** |
| **Lightning AI free plan** | GPUs paid from monthly promotional credits | One free 4-CPU Studio; the first 10 GB of storage is free; credit amounts changed several times in 2026 | Studio drive | Small jobs if your credits cover them |

Rules of thumb:
- A job over about 2 hours: use Kaggle's "Save Version" (Save & Run All). It runs without an open browser tab.
- Interactive debugging: Colab or a Kaggle interactive session. Stop the session when you are done; an
  open GPU session uses quota even while idle.
- Kaggle's two T4s are two separate 16 GB GPUs, not one 32 GB GPU. One Python process uses one GPU unless
  you launch data-parallel training (`accelerate`'s `notebook_launcher`, or `torchrun` from a script).
  `device_map="auto"` splits a large model across both, but runs the layers one GPU after the other.

### 2. Know the T4 (compute capability 7.5)
- **No usable bf16.** bf16 needs Ampere (compute capability 8.0) or newer. Use fp16 mixed precision
  (`fp16=True, bf16=False`) and fp16 compute for 4-bit models.
- `torch.cuda.is_bf16_supported()` can return **True** on a T4, because by default it also counts emulation.
  Check `torch.cuda.get_device_capability()[0] >= 8`, or call
  `torch.cuda.is_bf16_supported(including_emulation=False)`.
- Hugging Face TRL's configs default to `bf16=True` unless you set `fp16=True`. Set both explicitly.
- fp16 can overflow: keep gradient clipping on and the loss scaler enabled (the Trainer does this with
  `fp16=True`). If the loss turns NaN, see `loss-divergence-triage`.
- 16 GB per GPU, about 15 GiB usable. Plan memory with `vram-estimation`.

### 3. Plan the job around the limits

```bash
python scripts/checkpoint_guard.py plan --work-hours 20 --platform kaggle --seconds-per-step 4.5
```

It prints:
- the checkpoint interval, and the same in steps (`save_steps`);
- when to stop and save in each session (the limit minus a safety margin);
- how many sessions the job takes, the GPU hours it uses, and the weeks of quota.

How it decides:
- The interval is the most work you accept losing (`--max-loss-minutes`, default 30).
- If you know how often sessions die, `--mtbf-hours` uses Young's formula sqrt(2 x checkpoint time x MTBF).
- It warns when saving takes over 10% of the time, or when the job needs more than one week of quota.
- Exit 1 means the session is too short to do useful work after setup and the safety margin.

Measure `--seconds-per-step` from 20-50 real steps. Do not guess it.

### 4. Save to storage that survives
- **Kaggle:** write to `/kaggle/working`. To resume in a new version, add the previous version's output as an
  input ("Add Input" -> your notebook). Then copy the checkpoint from `/kaggle/input/...` (read-only) to
  `/kaggle/working` before training.
- **Colab:** mount Drive (`from google.colab import drive; drive.mount("/content/drive")`). Train on the
  local disk, then copy each finished checkpoint to Drive. Writing many small files straight to Drive is
  slow. Keep fewer than about 10,000 items in Drive's root folder: more can make mounting fail.
- Save only what you need to resume. For LoRA, that is the adapter, optimizer, scheduler and RNG state, not
  the base model. Keep the last 2 checkpoints (`save_total_limit=2`). Free Drive storage is the Google
  account's 15 GB.
- Write order matters. Write the checkpoint first, then the ledger entry that points to it. The ledger is
  the commit record: if a session dies between the two, the next session redoes one unit instead of
  trusting a half-written checkpoint.

### 5. Make every run resumable
For a loop over units of work (data shards, eval batches, files), use the ledger:

```python
import sys; sys.path.insert(0, "/kaggle/working")          # where you copied checkpoint_guard.py
from checkpoint_guard import Ledger, Deadline

shards = [f"shard-{i:04d}" for i in range(200)]
ledger = Ledger.open("/kaggle/working/ledger.json", run_id="embed-v1", units=shards,
                     config={"model": "my-model", "batch_size": 64})
deadline = Deadline(limit_minutes=720, margin_minutes=20, every_minutes=30, elapsed_minutes=10)
for shard in ledger.pending():
    if deadline.should_stop(next_unit_seconds=120):
        break                                   # stop cleanly; the next session continues here
    write_output(shard)                         # write the shard's output file first...
    ledger.mark_done(shard, {"rows": 1000})     # ...then record it (atomic: temp file + os.replace)
```

`Ledger.open` refuses to resume if the run id, the config or the unit list changed. That stops two
configurations being mixed in one output. Check progress from a shell:
`python scripts/checkpoint_guard.py status ledger.json` (exit 0 when complete, 1 while work remains).

For Hugging Face `Trainer`/`SFTTrainer`, resume from the last checkpoint and stop before the limit:

```python
from transformers import TrainerCallback
from transformers.trainer_utils import get_last_checkpoint

class StopBeforeLimit(TrainerCallback):
    def __init__(self, deadline):
        self.deadline = deadline
    def on_step_end(self, args, state, control, **kwargs):
        if self.deadline.should_stop():
            control.should_save = True            # save a checkpoint now
            control.should_training_stop = True   # then end training cleanly
        return control

trainer.add_callback(StopBeforeLimit(deadline))
trainer.train(resume_from_checkpoint=get_last_checkpoint(output_dir))  # None on the first run
```

Set `save_steps` from the plan. Use `get_last_checkpoint` instead of `resume_from_checkpoint=True`, which
raises an error when no checkpoint exists yet.

### 6. Session hygiene
- Print `nvidia-smi` at the start, and stop with a clear message if the GPU is missing or not the one you
  planned for.
- Pin library versions in the first cell, so a resumed session runs the same code.
- Read secrets such as `HF_TOKEN` from Colab's or Kaggle's secrets feature or an environment variable. Never
  put them in the notebook, which is easy to share or publish by mistake.
- Kaggle internet is off by default for notebooks pushed with the CLI (`enable_internet: false`). Turn it on
  only if you need to download, and download models and data before the long job starts.

## Verification
- `checkpoint_guard.py plan` exits 0. The job's sessions and quota fit your deadline.
- Kill test: interrupt a short run (stop the session) after the first checkpoint, start a new session, and
  confirm that `status` shows the right next unit and that the Trainer's first logged step after resuming
  is the checkpoint's step, not 0.
- After the final session, `status` exits 0, every expected output exists, and the output count matches
  the ledger's done count.

## Common mistakes
- Checkpointing only at the end of training: one disconnect loses everything.
- Saving checkpoints to the VM's local disk on Colab: it disappears with the session. Copy to Drive.
- Writing the "done" record before the output it describes: after a crash, the ledger claims work that
  is missing.
- Resuming with a changed config (learning rate, data order, model) into the same output folder: the
  result is a mix of two runs. Start a new run id.
- Trusting `torch.cuda.is_bf16_supported()` on a T4, or leaving TRL's default `bf16=True`.
- Leaving an idle GPU session open on Kaggle: it uses weekly quota.
- Using `device_map="auto"` on Kaggle's two T4s and expecting a 2x speed-up.

## Security notes
- Follow each platform's rules. Colab forbids, among other things: crypto mining, file hosting and media
  serving, torrents and peer-to-peer sharing, remote proxies, password cracking, denial-of-service attacks,
  deepfakes, and using several accounts to get around limits. On the free tier it also forbids SSH or remote
  desktop. Kaggle allows only one account per person. Breaking these rules can get the account banned.
- Do not use scripts that fake activity to beat idle timeouts. For long jobs, use Kaggle's background run.
- Notebooks and outputs can be public. Before you share or publish, check them for tokens, private data
  and model files you have no right to share. Use the platform's secrets feature for keys.
- Checkpoints from other people's notebooks or datasets can contain pickled code. Load safetensors where
  possible, and see `model-file-scanning`.

## References
- Google Colab FAQ (session lifetime, dynamic limits, disallowed activities):
  https://research.google.com/colaboratory/faq.html (checked 2026-12-18).
- Kaggle CLI docs: kernels (`--accelerator`, "GPU T4 x2"), kernel metadata (`enable_internet`) and
  `kaggle quota`: https://github.com/Kaggle/kaggle-cli/tree/main/docs. Kaggle announcement "Sunsetting the
  NVIDIA Tesla P100 GPU on September 15, 2026". The session length and the 30 h / 20 GB figures come from
  Kaggle's docs as quoted by third-party guides; check them in the editor.
- Hugging Face ZeroGPU docs (quotas, Gradio only, `@spaces.GPU`): https://huggingface.co/docs/hub/spaces-zerogpu.
- Lightning AI billing FAQ: https://lightning.ai/docs/platform/overview/faq/billing.
- NVIDIA CUDA GPUs (T4 = compute capability 7.5): https://developer.nvidia.com/cuda-gpus. PyTorch source of
  `torch.cuda.is_bf16_supported(including_emulation=True)`.
- Young, J. W. (1974), *A first order approximation to the optimum checkpoint interval*, Communications of
  the ACM 17(9).
