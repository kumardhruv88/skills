---
name: lora-qlora-finetuning
description: Fine-tune an LLM with LoRA or QLoRA (supervised fine-tuning) on a free 16 GB T4 using Hugging Face TRL, PEFT and bitsandbytes, or Unsloth as a faster alternative - 4-bit NF4 loading, LoraConfig (rank, alpha, all-linear), current SFTConfig arguments (max_length, packing, assistant-only and completion-only loss), fp16 on T4, gradient checkpointing, paged 8-bit optimizers, eval during training, saving adapters, merging correctly and exporting to GGUF for Ollama or llama.cpp. Includes a runnable training script with a dry-run mode, pinned requirements, and a standard-library planner that counts trainable LoRA parameters per module from a config.json, estimates steps and time, and flags common mistakes. Use when fine-tuning Llama, Qwen, Mistral, Gemma or Phi models on Colab or Kaggle, choosing rank, alpha, target modules or learning rate, fixing "unexpected keyword max_seq_length", or merging and exporting an adapter.
license: MIT
compatibility: scripts/lora_plan.py needs Python 3.10+ only (standard library). assets/train_sft_lora.py needs a CUDA GPU and assets/requirements.txt (trl>=1.0, transformers>=4.56.2, peft, bitsandbytes); its --dry-run needs only Python. Checked against TRL 1.20 / Transformers 5.27 / PEFT 0.22 docs on 2026-12-18.
metadata:
  domain: 05-llm-post-training
  type: playbook
  tier: bronze
  hardware: free-gpu
  tags: fine-tuning,lora,qlora,peft,trl,bitsandbytes,unsloth,sft,t4,gguf,ollama,llm
  verified: "2026-12-18"
  version: "0.1.0"
  requires: sft-dataset-curation,vram-estimation
---

# LoRA / QLoRA Fine-Tuning

LoRA freezes the base model and trains two small matrices next to chosen linear layers. QLoRA does the
same on a base model loaded in 4-bit, so a 7-8B model fits on a free 16 GB T4. The recipe is short, but
small settings decide whether it works: the precision on a T4, which tokens the loss sees, the learning
rate, and how you merge at the end.

## When to use
- Supervised fine-tuning (SFT) of a 0.5-8B model on Colab, Kaggle or one consumer GPU.
- Choosing rank, alpha, target modules, learning rate, batch size and sequence length.
- TRL errors after an upgrade (`unexpected keyword argument 'max_seq_length'`), or bf16 errors on a T4.
- Merging an adapter, or exporting the result to GGUF for Ollama or llama.cpp.

## When not to use
- Deciding whether to fine-tune at all, or preparing the data: see `finetune-or-not` and
  `sft-dataset-curation`.
- Will it fit? Run `vram-estimation` first. Out-of-memory crashes: `gpu-oom-triage`.
- Preference tuning (DPO) or RL (GRPO): different trainers and data.
- Full fine-tuning across several GPUs (FSDP/ZeRO): see `vram-estimation` for the memory side.

## Procedure

### 1. Choose LoRA or QLoRA

| Situation | Choice |
|---|---|
| Base model in 16-bit + activations fits (about 1-3B on a T4) | LoRA on a 16-bit base (`--no-4bit`): faster, no quantisation error |
| 7-8B model on a 16 GB T4 | QLoRA (4-bit NF4 base). Llama-3-8B at 2048 tokens needs about 10-11 GiB with checkpointing |
| You need maximum speed on one GPU | Unsloth (step 8), same ideas |

Check with `vram-estimation` (`--mode qlora` or `--mode lora`) before you spend GPU time.

### 2. Prepare data and a held-out eval set
Use one format per file: `messages` (chat), `prompt`/`completion`, or `text`. Audit it with
`sft-dataset-curation` (`sft_audit.py`). Keep 5-10% (at least about 100 examples) as an eval set.
Do not put chat-template tokens in the data: the trainer applies the model's chat template itself.

### 3. Plan the run

```bash
python scripts/lora_plan.py --config config.json --rank 16 --targets all-linear \
    --examples 5000 --batch-size 2 --grad-accum 8 --epochs 2 --lr 2e-4 --seconds-per-step 9 --session-hours 12
```

It prints:
- trainable parameters per module, the total, and the % of the base model (both as % of base and as PEFT's
  `print_trainable_parameters` shows it, which divides by base + adapter);
- adapter file size, optimizer steps (counted the way the Hugging Face Trainer counts), hours and sessions.

Reference: a Llama-3-8B config with r=16 on all linear layers gives 41,943,040 trainable parameters
(0.52%); attention only gives 13,631,488.

Exit 1 means it found likely mistakes:
- an odd alpha/r ratio;
- a high rank for little data;
- an effective batch under 8, or fewer than 50 optimizer steps;
- more than 3 epochs;
- a learning rate outside the usual LoRA range.

Measure `--seconds-per-step` from a 20-50 step test run. If the job is longer than one session, plan
checkpoints with `free-gpu-platforms`.

### 4. Know the settings that matter

**Loading in 4-bit** (`transformers.BitsAndBytesConfig`):
- `load_in_4bit=True`, `bnb_4bit_quant_type="nf4"`, `bnb_4bit_use_double_quant=True`.
- `bnb_4bit_compute_dtype=torch.float16` on a T4. Use `torch.bfloat16` only on compute capability 8.0+
  (A100, L4, RTX 30xx and newer). The T4 is 7.5.
- Load with `dtype=` (the current name for `torch_dtype`) and `device_map={"": torch.cuda.current_device()}`.

**LoRA** (`peft.LoraConfig`):
- `r=16`, with `lora_alpha` = r or 2r (scaling alpha/r = 1-2).
- `lora_dropout=0.05`, `bias="none"`, `task_type="CAUSAL_LM"`.
- `target_modules="all-linear"`: every linear layer in the blocks, not the LM head. The QLoRA paper needed
  all linear layers to match full fine-tuning. Attention-only adapters are smaller but usually learn less.
- Rank 8-64 covers most SFT. Raising the rank does not fix bad data.

**SFTConfig** (TRL 1.x; it extends `TrainingArguments`):

| Argument | Value | Note |
|---|---|---|
| `max_length` | p95 of your token lengths, e.g. 1024-2048 | Default 1024. Older tutorials say `max_seq_length`, which current TRL rejects |
| `fp16` / `bf16` | `fp16=True, bf16=False` on a T4 | TRL defaults to `bf16=True` unless `fp16` is set. Set both |
| `packing` | `True` for many short examples | Uses `max_length` as the block size |
| loss masking | prompt-completion data: completion-only by default (`completion_only_loss`) | Chat data: `assistant_only_loss=True` needs a chat template with generation markers; TRL patches known families (e.g. Qwen3) |
| `learning_rate` | 1e-4 to 2e-4 | TRL's docs suggest about 1e-4 for adapters; 2e-4 is common for QLoRA. TRL's default 2e-5 is for full fine-tuning |
| `optim` | `"paged_adamw_8bit"` | Pages optimizer state to CPU on memory spikes |
| batch | `per_device_train_batch_size` 1-4, `gradient_accumulation_steps` for an effective 16-64 | |
| gradient checkpointing | on (TRL's default) | Transformers 5.23+ calls it `activation_checkpointing`; the old name is a deprecated alias |
| warmup | 3% of steps | `warmup_ratio` before Transformers 5; from 5.x, `warmup_steps` accepts a float < 1 as a ratio |
| eval | `eval_strategy="steps"`, `eval_steps` | Watch eval loss for overfitting |
| checkpoints | `save_steps`, `save_total_limit=2` | Saves the adapter and optimizer, not the base model |

### 5. Run the recipe

```bash
pip install -r assets/requirements.txt          # Colab/Kaggle: keep the preinstalled torch
python assets/train_sft_lora.py --model Qwen/Qwen2.5-1.5B-Instruct \
    --train-file train.jsonl --eval-file eval.jsonl --dry-run     # validates args + data, no GPU needed
python assets/train_sft_lora.py --model Qwen/Qwen2.5-1.5B-Instruct \
    --train-file train.jsonl --eval-file eval.jsonl --output-dir out/run1 --max-minutes 680 --resume
```

What the script does:
- picks fp16 or bf16 from the GPU's compute capability (not from `torch.cuda.is_bf16_supported()`, which
  says True on a T4 because it counts emulation);
- loads the model in 4-bit (unless `--no-4bit`) and trains with `SFTTrainer` and a `LoraConfig`;
- evaluates during training and saves checkpoints;
- stops and saves before `--max-minutes`, and resumes from the last checkpoint with `--resume`;
- saves the final adapter to `out/run1/final` and prints peak GPU memory.

`--dry-run` checks the data:
- one format per file, valid roles, and a final assistant turn;
- `--assistant-only-loss` only with chat data.

### 6. Watch the run
- The first 50 steps: the loss falls. A loss that does not move means the wrong tokens are masked or the
  learning rate is far too low. Before long runs, run `training-sanity-checks` (overfit a few batches).
- Loss spikes or NaN, common in fp16: lower the learning rate and keep `max_grad_norm=1.0`. Some models
  trained in bf16 overflow in fp16; see `loss-divergence-triage`.
- Eval loss rises while train loss falls: overfitting. Stop earlier, use fewer epochs, or a lower rank.
- Compare peak memory with the `vram-estimation` estimate.

### 7. Save, merge, export
- **Keep the adapter** (`adapter_config.json` + `adapter_model.safetensors`, a few MB to a few hundred MB).
  Load it with `PeftModel.from_pretrained(base, adapter_dir)`, or serve it as an adapter in vLLM.
- **Merge into a fresh 16-bit base, never into the 4-bit training model.** PEFT's merge on a quantised
  model dequantises, adds and re-quantises, so the result carries rounding error and is still 4-bit. Use
  `--merge-dir`, or `--merge-only --adapter DIR --merge-dir OUT`. The script reloads the base in its own
  dtype on the CPU, calls `merge_and_unload()` and saves. It needs about 2 bytes per parameter of RAM
  (16 GB+ for 8B). Free Colab RAM is often too small for 7-8B; merge small models there, or on a machine
  with more RAM.
- **GGUF for Ollama / llama.cpp** (from the merged folder):

  ```bash
  python llama.cpp/convert_hf_to_gguf.py out/merged --outfile model-f16.gguf --outtype f16
  llama.cpp/build/bin/llama-quantize model-f16.gguf model-Q4_K_M.gguf Q4_K_M
  printf 'FROM ./model-Q4_K_M.gguf\n' > Modelfile && ollama create my-model -f Modelfile
  ```

  Ollama does not quantise GGUF files on import, so quantise first. Check the chat template with
  `ollama show my-model --modelfile`: a template that differs from the one used in training is the
  usual cause of rambling or never-ending answers. `convert_lora_to_gguf.py` turns an adapter alone into
  GGUF for llama.cpp's `--lora`.

### 8. Unsloth (faster on one GPU)
Unsloth wraps the same steps with faster kernels, and runs on the free T4. Import it before
`transformers`/`trl`. The settings carry over: rank 16-32, alpha = r or 2r, learning rate 2e-4, 1-3 epochs.

```python
from unsloth import FastLanguageModel
model, tokenizer = FastLanguageModel.from_pretrained(
    model_name="Qwen/Qwen2.5-1.5B-Instruct", max_seq_length=2048, dtype=None, load_in_4bit=True)
model = FastLanguageModel.get_peft_model(
    model, r=16, lora_alpha=16, lora_dropout=0, bias="none",
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    use_gradient_checkpointing="unsloth", random_state=3407)
# ... train with trl.SFTTrainer as above, then:
model.save_pretrained_gguf("gguf_out", tokenizer, quantization_method="q4_k_m")
```

### 9. Check it got better, and nothing else got worse
Run `finetune-regression-check`: the target task, general ability and safety, base vs fine-tuned, on the
held-out set.

## Verification
- `lora_plan.py` prints the expected trainable count, and PEFT's `print_trainable_parameters()` at the start
  of training shows the same total. A different number means `target_modules` matched other layers than
  you planned (check `model.named_modules()`).
- `train_sft_lora.py --dry-run` exits 0 on your data.
- The eval loss after training is lower than at step 0, and the eval curve did not turn up.
- Reloading the saved adapter (or the merged model) reproduces the eval loss, and the GGUF model in
  Ollama answers held-out prompts the same way as the Transformers model.
- `finetune-regression-check` shows the gain on the target task and no meaningful drop elsewhere.

## Common mistakes
- `bf16=True` (or TRL's default) on a T4, or trusting `torch.cuda.is_bf16_supported()` there.
- Copying `max_seq_length` or `DataCollatorForCompletionOnlyLM` (removed in TRL 0.20) from old tutorials.
  Current TRL uses `max_length`, and the `completion_only_loss` / `assistant_only_loss` settings.
- Training on the prompt tokens of chat data, so the model learns to imitate users. Use prompt-completion
  data or `assistant_only_loss=True` with a template that supports it.
- Using the full fine-tuning learning rate (2e-5) for LoRA, so almost nothing is learned. Or 1e-3, which
  diverges.
- Merging into the 4-bit model and calling the result "full precision". Merge into a freshly loaded 16-bit
  base.
- An effective batch of 1-2 with no gradient accumulation, giving noisy, unrepeatable results.
- Evaluating only by train loss, or on examples that leaked from training.
- A chat template at inference (Ollama, vLLM) that differs from the one used in training.

## Security notes
- `--trust-remote-code` runs Python from the model repository on your machine. Leave it off unless you
  have read that code. Prefer safetensors weights, and see `model-file-scanning` for files from unknown
  sources.
- Read `HF_TOKEN` from the environment or the notebook's secrets feature. Never hard-code it, print it, or
  save it in a notebook you share. The script never prints it.
- Fine-tuned models can repeat their training data word for word. Remove PII and secrets before training
  (`sft-dataset-curation`), and treat adapters trained on private data as private.
- Training data can be poisoned to plant a trigger phrase. Know your sources.
- Check the base model's licence: it decides whether you may fine-tune, merge and publish the result.

## References
- Hugging Face TRL docs, SFT Trainer (v1.20): `SFTConfig` (`max_length`, `packing`, `completion_only_loss`,
  `assistant_only_loss`), PEFT integration, ≈1e-4 learning rate for adapters:
  https://huggingface.co/docs/trl/sft_trainer. Source: `trl/trainer/sft_config.py` and `base_config.py`
  (bf16 and checkpointing defaults).
- Transformers docs (v5.27): `TrainingArguments` (`warmup_steps` as a ratio, `activation_checkpointing`,
  `optim` incl. `paged_adamw_8bit`), `BitsAndBytesConfig`: https://huggingface.co/docs/transformers.
- PEFT docs (v0.22): quantization guide (QLoRA-style `all-linear`, merging into quantised weights),
  `LoraConfig`: https://huggingface.co/docs/peft/developer_guides/quantization.
- bitsandbytes installation docs (NF4 on compute capability 6.0+, T4 supported):
  https://huggingface.co/docs/bitsandbytes/main/en/installation.
- llama.cpp: `convert_hf_to_gguf.py`, `convert_lora_to_gguf.py`, `tools/quantize` (`llama-quantize`):
  https://github.com/ggml-org/llama.cpp. Ollama import docs (GGUF `FROM`, no quantisation on import).
- Unsloth docs: fine-tuning guide, LoRA hyperparameters guide, saving to GGUF: https://unsloth.ai/docs.
- Hu et al. (2021), *LoRA*, arXiv:2106.09685. Dettmers et al. (2023), *QLoRA*, NeurIPS (NF4, double
  quantisation, paged optimizers, all-linear adapters). Kalajdzievski (2023), *rsLoRA*, arXiv:2312.03732.
