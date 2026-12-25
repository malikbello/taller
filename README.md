# Taller

Taller is one system for the working parts of applied machine learning: data and features, model
preparation, serving, retrieval, evaluation and governance. The name is Spanish for workshop.

**Status: early.** The workspace, checks and release process exist. The subsystems below are planned
and will arrive one at a time.

## What makes it one system

- **One ledger.** Every dataset, model, index and evaluation report has a content hash and a record of
  what it was made from.
- **One telemetry stream.** Every subsystem reports through OpenTelemetry.
- **One promotion gate.** A model or index is served only after its safety, fairness, adversarial and
  drift checks pass, and the ledger records why.

## The rule for every subsystem

Each package states one measured claim against a named baseline, gives the command that reproduces
it, and lists what it does not claim. `taller-gates` enforces this in CI.

| Item | Package | What it does | Baseline |
|---|---|---|---|
| 1 | `quant` | Sub-4-bit quantisation library | GPTQ and AWQ |
| 2 | `serve` | Serving layer with a tiered KV cache | llama.cpp server and vLLM |
| 3 | `batching` | Continuous batching scheduler | Static batching |
| 4 | `kernels` | Block-sparse CUDA kernels | Dense cuBLAS and FlashInfer |
| 5 | `checkpointfs` | Replicated checkpoint store | Plain local-disk checkpoint |
| 6 | `memory` | Stateful agent with reflective memory | Letta and Mem0 |
| 7 | `index` | Filtered, streaming graph index | hnswlib and DiskANN |
| 8 | `retrieve` | Quote-or-abstain retrieval with bounded retries | Plain retrieval-augmented generation |
| 9 | `evals` | Safety and alignment evaluation, the release gate | Inspect |
| 10 | `tokenconv` | Lossless tokeniser converter | Kitoken and OpenVINO Tokenizers |
| 11 | `features` | Point-in-time-correct feature store | Feast |
| 12 | `synth` | Synthetic evaluation data | NeMo Data Designer and DataDreamer |
| 13 | `drift` | Drift detection for inputs, outputs and source documents | Evidently and Alibi Detect |
| 14 | `ledger` | Artifact ledger with content hashes and lineage | DVC |
| 15 | `defence` | Adversarial defence toolkit | Adversarial Robustness Toolbox |
| 16 | `fairness` | Fairness and bias auditing | Fairlearn and AIF360 |
| 17 | `explain` | Retrieval explainability | Captum and SHAP |
| 18 | `profiler` | Hardware-aware roofline profiler | PyTorch profiler |
| 19 | `gym` | Reinforcement-learning environments for serving and triage | Gymnasium |
| 20 | `formats` | Model format translator with an equivalence check | Not chosen yet |
| 21 | `multimodal` | Text, image and audio vector store | Not chosen yet |

## Run the checks

You need [uv](https://docs.astral.sh/uv/).

```sh
uv sync --all-packages --all-groups
uv run python scripts/check.py
```

## Licence

Code is under [Apache-2.0](LICENSE). Source documents used by a deployment keep their own licences and
are not stored here.
