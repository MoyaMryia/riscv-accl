# Qwen3.5 inference on the SpaceMiT K1

**Performance evidence cutoff: October 16, 2026, Asia/Singapore. Later acceptance update: November 7, 2026**

## Abstract

The final build completes one request 1.24 to 3.59 times faster on 2B and 1.41 to 4.72 times faster on 4B.
The comparison is against the original vendor commit `5ad05d8` with two compatibility changes.
The gain increases with input length.
Server memory stays the same: the two arms differ by less than 3 MiB.

| Model | Input tokens | Pairs | Request time, s | Faster by | TTFT reduction | Decode, tokens/s |
| ---- | -----: | ---: | -------------: | -----: | -----: | ----------: |
| 2B | 512 | 3 | 43.031 / 34.714 | 1.24x | 17.96% | 3.387 / 4.292 |
| 2B | 2048 | 3 | 136.554 / 97.169 | 1.41x | 29.41% | 3.108 / 4.186 |
| 2B | 8192 | 1 | 875.359 / 426.221 | 2.05x | 51.77% | 2.239 / 3.600 |
| 2B | 16384 | 2 | 2868.832 / 1057.226 | 2.71x | 63.43% | 1.659 / 2.914 |
| 2B | 32768 | 1 | 10822.886 / 3014.282 | 3.59x | 72.27% | 1.051 / 2.141 |
| 4B | 512 | 3 | 113.128 / 80.346 | 1.41x | 21.72% | 1.315 / 2.133 |
| 4B | 2048 | 3 | 411.793 / 246.579 | 1.67x | 39.77% | 1.133 / 1.965 |
| 4B | 8192 | 1 | 3323.894 / 1170.324 | 2.84x | 65.17% | 0.724 / 1.485 |
| 4B | 16384 | 2 | 11388.985 / 3033.905 | 3.75x | 73.56% | 0.490 / 1.117 |
| 4B | 32768 | 1 | 42294.220 / 8952.505 | 4.72x | 78.93% | 0.291 / 0.752 |

Each slash separates original and final means.
"Faster by" is the original request time divided by the final request time.
Both arms use identical Q4_0 weights, F16 cache, inputs, and 65 output tokens.
Sections 5 and 5.1 give the complete tables.

Version `k1-final-20261013-r3` is one build for both models.
It sets the selected parameters in the source.
Normal startup requires no performance flags or experiment variables.
The build passes native checks, state checks, natural code answers, and relocation checks.
The default is the balanced choice of a frozen search.
The Scope section at the end lists the sample counts and the open acceptance items.

## 1. Requirements and status

[Requirements.md](../../Requirements.md) is the sole current acceptance reference.
It requires both specified model bases, local inference, the vendor fork, matched improvements, and reproducible deployment materials.
The requirement sets no 8 GB device or 32k/64k context demand.
The [gap report](2026-10-13-requirements-gap.md) retains the complete requirement map.

| Status | Verified scope or limit |
| --- | --- |
| Implemented | One complete source tree, one production build, fixed defaults, dependency checks, and a common launcher |
| Verified | Both current GGUF files run locally on K1 without a cloud API |
| Verified | 28 ordinary-default performance requests, 12 capacity-extension requests, and six complete natural code answers |
| Verified | Exact native dumps, 64 short state records, and two relocated model launches |
| Verified | Conversion, quantization, and packaging of both official checkpoints; new products and historical GGUF files have separate records |
| Verified | Fixed multi-turn v2 with 48 requests and independent review; 15/24 correct for 2B and 19/24 for 4B, and the user accepted the measured quality |
| Verified | Natural long context: all 12 answers correct at short, 16k, and 32k inputs |
| Verified | Repeat stability at 8192, 16384, and 32768 inputs: three final-arm records per model and shape, and all 10 requests pass |
| Verified | Long state correctness: both models recall an early access code at 8192 and 16384 inputs, and the 2B chunked continuation matches the single pass token for token |
| Verified | Per-path contribution: disabling wide RVV raises request time by 2.03x to 2.67x, and disabling route 3, C1, and B1-r2 adds 7.5%-8.3%, 4.4%-5.7%, and 2.6%-2.7% |
| Not implemented in this release | GPU acceleration, KV compression, and memory reduction through page allocation |

No external competition submission is recorded.

## 2. Platform and software identity

The tested board is a MUSE-Pi-Pro with eight K1/X60 CPU cores.
Its nominal RAM is 16 GB; Linux reports approximately 15.528 GiB.
Recorded CPU frequency is 1.6 GHz.
Tests use an ordinary user in tmux under the common board lock.
No device permission or system change forms part of this campaign.

| Item | Identity |
| --- | --- |
| Final version | `k1-final-20261013-r3` |
| Vendor source | `a990751d55a4c54acf2bb77d44282c2093652359` |
| Complete source count | 3271 files |
| Final patch SHA-256 | `b03d193f618d8303ce563c4fcd4e03726a1f6f452dcc10ecedb1a7938550477b` |
| Server SHA-256 | `f254f174919c0a97ef34366f116705f6d22574cab4c2bfc39928c0d315b5bfbd` |
| Policy SHA-256 | `aeef14e2356dc9e33b1fc6ab595545eb67af81894f2c7cbd282948628453bdb0` |
| Compiler | GCC 14.2.0 with vendor IME support |
| Runtime | SPERT 0.6.2 and `libspine_tcm.so.3.0.1`; exact file hashes remain in the build receipt |
| Build | Release, IME1 enabled, OpenMP disabled, Native disabled, ZBA enabled, repack disabled, CPU backend |

The required base models are `Qwen3.5-2B-Instruct` and `Qwen3.5-4B-Instruct`.
The delivered GGUFs were processed from the same-named Unsloth files, and their input hashes match a fixed public revision.
On 2026-10-21 the official checkpoints `Qwen/Qwen3.5-2B` revision `15852e8c16360a2fea060d615a32b45270f8a8fc` and `Qwen/Qwen3.5-4B` revision `851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a` were converted, quantized, and packaged apart, and those artifacts differ byte for byte from the delivered files.
Identity records are in the [official input lock](../models/official-source-lock.json) and the [conversion report](2026-10-21-official-conversion.md).

The two model files use Q4_0 weights and Q4_0 embeddings.
Their names contain MTP tensors, but this release uses direct decode.
Weights and vendor runtime libraries are provided separately.

| Model | GGUF SHA-256 |
| --- | --- |
| `Qwen3.5-2B-MTP-Q4_0-embQ4_0-dv64k.gguf` | `56f0ddd90dfa0e2456af6cb4718ece419678d21a75d65e27353319b5e431a2fa` |
| `Qwen3.5-4B-MTP-Q4_0-embQ4_0-dv64k.gguf` | `0adf6cce5df53921606033c39a13fae2054543b78af0e7ff98860e86f078ac0f` |

The [default-build TCM trace](2026-10-16-final-release-tcm.md) verifies device access during two short requests.
Both servers load the fixed library, but hardware TCM access fails with `EACCES`.
No `/dev/tcm` mapping appears in 13 recorded process maps.
The shared barrier falls back to heap memory because `/dev/tcm_sync_mem` is absent.
The new user API rejects fake TCM; hardware read/write tests remain pending.
These traced requests establish no new performance or answer-quality result.

## 3. Original baseline and compatibility

The original source is `5ad05d8796cb094ee23a3a0152874f8a2b3060f8` from the SpaceMiT fork.
Its K1 build includes an IME2 file and fails.
The first compatibility change removes that single CMake source-list entry.
The resulting build cannot load the current reduced MTP draft head.
The second change loads `d2t` and uses the stored draft head width.
Neither arm enables the draft decoder.

Only the CMake list and the tensor loader in `src/models/qwen35.cpp` change.
The main output head, graph code, and all compute kernels retain their original bytes.
The compatibility patch SHA-256 is `2e8c40a4a056787380e37750bab005777580978d3d9a58d901e911dc12fe01d7`.
Both failures and both compatibility records remain in the evidence.
This is a compatibility baseline, not an unmodified binary.

Both arms use four threads, batch 32, context 12288, one slot, and F16 K/V.
They use the same compiler and runtime libraries.
The measured gain spans the original software state to the final software state.
It excludes historical weight quantization changes.
Section 9 reports the per-path effects measured separately.

## 4. Balanced default selection

The frozen search uses one verified RC1 build and 104 requests.
Four preflight requests check both models on the original and candidate builds.
The mask stage tests eight combinations on two models and two lengths, with two rounds.
The parameter stage tests 2/4 threads and batch sizes 16/32/64/128.
Four natural answers complete the selection checks.
The parameter stage retains four threads and batch 32.
No additional parameter confirmation or fallback is required.

The balanced score gives equal weight to both models, both lengths, TTFT, and decode time.
TTFT means client time to the first output token.
A difference within 3% of the lowest score is unresolved under the frozen rule.
This rule prefers fewer enabled candidates within that interval.
Mask 7 has the lowest observed score, 0.8904876472483813.
Mask 3 scores 0.915536301962804 and lies within that interval.
The rule therefore selects mask 3.
The selection score uses the same-build C0 control, not the original baseline.

| Compiled default | Value |
| --- | --- |
| Threads and batch threads | 4 / 4 |
| Batch and physical batch | 32 / 32 |
| Context and slots | 12288 / 1 |
| Cache and attention | F16 K/V, flash attention enabled |
| GPU layers and decode | 0, direct decode |
| Common paths | Wide RVV attention and IME route 3 enabled |
| Candidate mask | 3: B1-r2 and C1 enabled; C2-r2 disabled |

The launcher clears inherited experiment variables.
The measured final server receives only the model, alias, host, and port.
Runtime logs and server properties confirm the actual defaults.

## 5. Matched performance results

Performance requests use complete fixed input token lists and 65 fixed output tokens.
A single-token bias forces identical decode histories across versions.
This synthetic workload measures performance, not answer quality.
Natural answers use a separate request without this bias.

All requests have zero prompt-cache reuse.
The tests do not clear the operating-system file cache.
Each server starts before one request; server load time is outside request timing.
All 28 requests complete and generate exactly 65 tokens.
Input hashes, output tokens, full text, and finite timings match the protocol.

Short shapes use three pairs with alternating arm order.
Long shapes use one pair per model, with opposite order between models.
Tables show arithmetic means of per-request metrics.
Each slash separates original and final values, in that order.
Time reductions and throughput increases use different formulas.

| Model | Input | Pairs | TTFT, s | Server prefill, s | Prefill, tokens/s |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2B | 512 | 3 | 23.835 / 19.556 | 23.831 / 19.551 | 21.485 / 26.188 |
| 2B | 2048 | 3 | 115.639 / 81.633 | 115.632 / 81.626 | 17.712 / 25.090 |
| 2B | 8192 | 1 | 846.321 / 408.162 | 846.303 / 408.145 | 9.680 / 20.071 |
| 4B | 512 | 3 | 63.697 / 49.865 | 63.692 / 49.860 | 8.039 / 10.269 |
| 4B | 2048 | 3 | 354.441 / 213.497 | 354.434 / 213.490 | 5.778 / 9.593 |
| 4B | 8192 | 1 | 3234.172 / 1126.535 | 3234.155 / 1126.518 | 2.533 / 7.272 |

| Model | Input | Decode, tokens/s | Throughput change | Request, s | Peak RSS, MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2B | 512 | 3.387 / 4.292 | +26.69% | 43.031 / 34.714 | 2471.97 / 2469.73 |
| 2B | 2048 | 3.108 / 4.186 | +34.68% | 136.554 / 97.169 | 2472.29 / 2469.96 |
| 2B | 8192 | 2.239 / 3.600 | +60.82% | 875.359 / 426.221 | 2473.30 / 2471.19 |
| 4B | 512 | 1.315 / 2.133 | +62.17% | 113.128 / 80.346 | 5342.20 / 5340.58 |
| 4B | 2048 | 1.133 / 1.965 | +73.37% | 411.793 / 246.579 | 5342.20 / 5340.88 |
| 4B | 8192 | 0.724 / 1.485 | +104.91% | 3323.894 / 1170.324 | 5342.88 / 5342.11 |

| Model | Input | TTFT reduction | Prefill throughput change | Decode time reduction |
| --- | ---: | ---: | ---: | ---: |
| 2B | 512 | 17.96% | +21.89% | 21.04% |
| 2B | 2048 | 29.41% | +41.66% | 25.72% |
| 2B | 8192 | 51.77% | +107.35% | 37.82% |
| 4B | 512 | 21.72% | +27.74% | 38.34% |
| 4B | 2048 | 39.77% | +66.02% | 42.32% |
| 4B | 8192 | 65.17% | +187.09% | 51.20% |

RSS is resident memory for the server process.
The table reports the mean of sampled request peaks, with a 0.2 s sample interval.
The interval measures server RSS only.
The independent summary retains means, medians, minima, maxima, and each request identity.
No shape has a clear TTFT or decode-time regression under the frozen threshold.
The threshold is the greater of 3% and the full original-arm variation range.

### 5.1. Final-build capacity extension

A separate frozen protocol extends capacity to 20480 or 36864 for actual 16384 or 32768 input tokens.
The final server receives only the capacity flag in addition to model, alias, host, and port.
Its optimization defaults remain unchanged; ordinary context remains 12288.
Both models complete all requests with 65 matched output tokens and zero prompt reuse.
The test uses two pairs per model at 16384 inputs and one pair per model at 32768 inputs.

| Model | Input | Pairs | TTFT, s | Prefill, s | Prefill, tokens/s |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2B | 16384 | 2 | 2829.646 / 1034.907 | 2829.614 / 1034.876 | 5.797 / 15.832 |
| 2B | 32768 | 1 | 10761.012 / 2983.902 | 10760.952 / 2983.845 | 3.045 / 10.982 |
| 4B | 16384 | 2 | 11256.195 / 2975.716 | 11256.164 / 2975.685 | 1.456 / 5.506 |
| 4B | 32768 | 1 | 42070.823 / 8866.022 | 42070.765 / 8865.966 | 0.779 / 3.696 |

| Model | Input | Decode, tokens/s | Request, s | Peak RSS, MiB |
| --- | ---: | ---: | ---: | ---: |
| 2B | 16384 | 1.659 / 2.914 | 2868.832 / 1057.226 | 2571.781 / 2569.617 |
| 2B | 32768 | 1.051 / 2.141 | 10822.886 / 3014.282 | 2767.641 / 2766.426 |
| 4B | 16384 | 0.490 / 1.117 | 11388.985 / 3033.905 | 5600.367 / 5600.611 |
| 4B | 32768 | 0.291 / 0.752 | 42294.220 / 8952.505 | 6117.164 / 6117.809 |

| Model | Input | TTFT reduction | Prefill gain | Decode gain |
| --- | ---: | ---: | ---: | ---: |
| 2B | 16384 | 63.43% | +173.13% | +75.59% |
| 2B | 32768 | 72.27% | +260.64% | +103.72% |
| 4B | 16384 | 73.56% | +278.29% | +128.23% |
| 4B | 32768 | 78.93% | +374.52% | +158.34% |

Each slash separates baseline and final means.
The independent check verifies 12 requests, 221 receipts, and 101704 memory samples.
Total controller time is 28.381 h; no request reaches its frozen time or memory limit.
RSS samples include server load and the request at a nominal 1 s interval.
The minimum sampled system availability is 11396.441 MiB; the maximum sampled server RSS is 6117.809 MiB.
These observations apply to the tested nominal 16 GB board.

The [capacity-extension report](2026-10-16-ultralong-final-comparison.md) retains the complete protocol, sample ranges, archive identity, and repeat command.
The [previous report snapshot](snapshots/2026-10-14-final-r3/SUBMISSION-REPORT.pdf) retains the pre-supplement report and its original claims.

## 6. Correctness and failure records

The final build passes 104 route, 95 attention, 432 SSM, and 158 GDN native cases.
Its dump hashes match the verified RC1 reference.
Two models produce 64 bitwise-equal full-vocabulary state records.
These records cover RS 0/3, reset states, and prefixes 32/33/64/96 at context 4096.
They do not replace long state acceptance.

Six complete natural answers cover original, RC1 C0, and final arms for both models.
Each answer stops naturally and passes the frozen Unicode task's 106 functional checks.
All 2B answers have identical text and 508 output tokens.
The 4B original answer has 595 tokens and different text.
The RC1 and final 4B answers have identical text and 521 tokens.
Both 4B texts pass the functional checks.

The r1 delivery passes numerical checks but fails an argument-parser GPU-default assertion.
The r2 delivery fixes that assertion but starts with four automatic slots.
The r3 source fixes the server default to one slot and receives a fresh complete build.
Both failed versions retain their source, build identities, and logs.
No manual performance flag bypasses these checks.

The previous full-combination regression remains 3.0220477% for 4B/2048/65 against B1 under its original conditions.
The failed gate keeps its own record.
The IME scalar schedule remains excluded after its failed performance screen.
The final search tests eight combinations of B1-r2, C1, and C2-r2; none of them enables MTP.
The earlier MTP pilot passes the relative quality gate on both models.
Its six-task total time decreases by 8.63% on 2B and by 15.22% on 4B.
MTP stays off because that pilot also applies an absolute usefulness gate.
Direct decode fails the same gate on the interval-code task and on 2B arithmetic.
The [next plan](2026-10-16-next-plan.md) tests MTP again on r3 with the relative quality gate and a per-category speed gate.
GPU offload and page-allocation memory benefits remain unqualified.
Predictor errors and wide intervals remain separate from measured model results.

## 7. Deployment and evidence package

The committee directory `final-release` collects runnable code, a one-command deployment entry, official conversion scripts, deployment guides, performance reports, and a design document.
It includes complete production source and binaries, a fixed clean converter tree, model identity metadata, and separate evidence archives.
The same production binaries retain the original verified hashes.
The new entry creates tmux and acquires the fixed common lock before the server starts.
Both model launches pass identity, actual-default, lock, and health checks without an inference request.
The conversion scripts are included; the conversion of both official checkpoints is recorded in the [conversion report](2026-10-21-official-conversion.md).

```sh
bash deploy.sh /absolute/path/to/model.gguf
```

The committee manifest, checklist, and file hashes describe its complete contents and retained acceptance limits.
The [submission plan](../final-release/SUBMISSION-PLAN.md) maps all six requested materials.

The package contains the complete source, production binaries, fixed launcher, policy, dependency guide, and complete evidence.
Both models use the same binary and defaults.
Only the model path changes.
Run this command in tmux from the extracted version directory:

```sh
bash package/with-lock.sh python3 package/start.py --model /path/to/model.gguf
```

Use `--spert` and `--tcm` only when dependency locations differ.
These options select library locations, not performance profiles.
The launcher checks binary, model, and runtime hashes.
The final build passes two model launches after binary relocation.

The archive is `lab/final-default-20261013/release/k1-final-20261013-r3.tar.gz`.
Its external sidecar records the archive SHA-256 without a self-reference.
The evidence appendix records the final archive identity after the archive check.
The Git text view omits large dumps, thread samples, and binaries.
Strict receipt replay requires the retained complete archive.
The local check verifies 338 comparison receipts and 119 final-validation receipts.
The separate search check verifies 951 search receipts and 19 native receipts.

## 8. Historical evidence and remaining acceptance

The [October 12 snapshot](snapshots/2026-10-12/SUBMISSION-REPORT.pdf) retains all previous report claims and caveats.
Its [evidence appendix](snapshots/2026-10-12/SUBMISSION-EVIDENCE.md) and [receipts](snapshots/2026-10-12/receipts.json) preserve the previous record.
Historical percentages use different controls and stay separate.
The [October 7 release](2026-10-07-release-verification.md) and [October 13 RC1](2026-10-13-unified-release-candidate.md) remain comparison records.
The new r3 package supplies the fixed default delivery for this campaign.
The [work ledger](WORK-LEDGER.md) lists all work, the adopted items, and the reason for each stopped item.
The [next plan](2026-10-16-next-plan.md) orders the remaining experiments by expected gain.

## 9. Later acceptance records

These reports record acceptance after October 16, 2026.
Section 5 and section 5.1 keep the frozen performance numbers.

- Official checkpoint conversion: both checkpoints converted, quantized, and packaged; tensors, types, and tokenizer data match the delivered files, and the chat template differs ([report](2026-10-21-official-conversion.md)).
- Fixed multi-turn v2: all 48 requests complete; independent review finds 15/24 correct for 2B and 19/24 for 4B, and the user accepted the measured quality with the retained errors ([report](2026-10-21-fixed-multi-turn-v2-results.md)).
- Fixed multi-turn v1: 32 of 48 planned turns complete with exit status 2; six conversations pass and six fail ([report](2026-10-21-fixed-multi-turn-results.md)).
- Natural long context: all 12 answers correct at short, 16k, and 32k inputs ([report](2026-10-22-long-context-natural-results.md)).
- MTP docstring rule: the prompt-only rule gives a 3.48% net time gain with a 1.30% to 5.10% family-cluster interval ([report](2026-10-21-2b-mtp-docstring-rule-validation.md)).
- Long-input repeat stability: all 10 requests pass with exit status 0, and the largest-to-smallest request time ratio per shape is 1.005 to 1.017 ([report](2026-11-06-repeat-stability-results.md)).
- Long state correctness: both models recall an early access code at 8192 and 16384 inputs, and prefix reuse cuts the 2B 8192 request from 412.3 s to 234.0 s and the 16384 request from 1057.2 s to 648.2 s ([report](2026-11-06-long-state-results.md)).
- Official artifact load: both 2026-10-21 official-checkpoint artifacts load on K1 and answer `Paris`; the 2B request takes 4.1 s and the 4B request 8.4 s ([report](2026-11-06-official-load-results.md)).
- Model source: both Unsloth release pages declare `base_model` as `Qwen/Qwen3.5-2B` and `Qwen/Qwen3.5-4B` in their metadata, and the delivered inputs match a fixed public revision.
- Dependency access: both vendor runtime libraries come from the `spacemit-com/spine-runtime` releases, and the archive and member SHA-256 values are compared ([runtime dependencies](../final-release/DEPENDENCIES.md)).
- Per-path contribution: each adopted path is disabled alone on the same r3 binary. Disabling wide RVV raises request time by 2.03x to 2.67x; disabling route 3, C1, and B1-r2 adds 7.5%-8.3%, 4.4%-5.7%, and 2.6%-2.7%; disabling B1-r2 drops decode throughput to 0.60x-0.70x ([report](2026-11-07-ablation-results.md)).

## 10. 2026-11-28 update

The delivered version is `k1-final-20261128-r1` from 2026-11-28.
This version changes two items. The wide RVV attention threshold changes from `neq1 >= 16` to `neq1 >= 2`. Grouped GQA wide RVV prefill is enabled by default.
Sections 5 and 5.1 keep the frozen October measurements on r3.

The prefill comparison uses the same prompt, `-b 64 -ub 32`, `n_predict 64`, F16 K/V cache, temperature 0, and seed 42.

| Model | Input | r3, s | r1, s | Change |
| --- | ---: | ---: | ---: | ---: |
| 2B | 2048 | 80.46 | 78.90 | -1.9% |
| 4B | 2048 | 208.60 | 201.82 | -3.3% |
| 2B | 8192 | 405.21 | 371.86 | -8.2% |
| 4B | 8192 | 1078.23 | 985.84 | -8.6% |
| 2B | 16384 | 1034.9 | 905.7 | -12.5% |
| 4B | 16384 | 2975.7 | 2335.0 | -21.5% |

The 4B long-state check covers 8192 and 16384 inputs. The single pass and the chunked continuation each produce 256 tokens. The tokens match, and both passes recall access code 739261.
The 8192 request time falls from 1138.5 s to 708.2 s, a reduction of 37.8%. The 16384 request time falls from 2582.9 s to 1616.8 s, a reduction of 37.4%.
The token-157 divergence of the r3 build no longer occurs.

The numeric dumps for route (104), attention (95), ssm (432), and gdn (158) match RC1 byte for byte. The default-state check compares 64 full-vocabulary records and reports a maximum absolute difference of 0.
The [version results](2026-11-28-r1-results.md) give the detailed records.

## Scope

Configuration: MUSE-Pi-Pro, K1/X60, nominal 16 GB RAM, version `k1-final-20261013-r3`, 4 threads, batch 32, F16 K/V, one slot.
Samples: 512 and 2048 inputs have three pairs per shape; 8192, 16384, and 32768 inputs have three final-arm records per model.
The natural-answer check uses one Unicode code task per model and arm.
The default is the balanced choice of the frozen search space.
The overall comparison aggregates the adopted paths; section 9 gives per-path effects.
The tested board has 16 GB of RAM.

- Resolved in `k1-final-20261128-r1`: the 4B 8192 and 16384 chunked continuations match the single passes for all 256 output tokens (section 10).
- Pending: a revision-level mapping from the delivered GGUFs to the official checkpoints. Blocker: the Unsloth release states `base_model: Qwen/Qwen3.5-2B` (4B likewise) in its metadata but gives no official commit id. Release condition: obtain that commit id, or rebuild the delivered path from the official revision with the same scripts and compare tensors.
Peak memory is measured on the 16 GB board: peak RSS is 2471, 2569, and 2767 MiB for 2B at 8192, 16384, and 32768 inputs, and 5342, 5601, and 6118 MiB for 4B; the lowest available memory over all requests is 11.1 GiB.
An 8 GB device is not a contest requirement (`Requirements.md` line 10), and this release reports no result for that capacity.
