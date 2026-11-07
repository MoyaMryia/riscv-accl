# 官方模型转换与量化

## 状态与输入

两个官方检查点已完成全链转换、Q4_0 量化、打包与结构核验，张量、类型和分词器数据与交付文件一致。官方产物在 K1 上完成加载和一次事实短回答，记录见证据包的 `reports/2026-11-06-official-load-results.md`；完整代码质量任务登记在 `reports/2026-10-21-official-conversion.md` 的“适用范围”一节。本页的 `converter-source/`、`model-materials/` 与 `runtime/` 路径位于 `code-and-scripts.zip`。

下表列出官方后训练仓库与固定修订，赛题要求的 `Qwen3.5-2B-Instruct` 与 `Qwen3.5-4B-Instruct` 对应到这两个官方后训练仓库，不使用同名 `-Base` 仓库替代。两个仓库的权重合计约 13.87 GB，下载前要为 BF16 GGUF、Q4_0 GGUF 和打包 GGUF 预留额外空间。

| 规格 | 官方后训练仓库 | 固定修订 |
| --- | --- | --- |
| 2B | `Qwen/Qwen3.5-2B` | `15852e8c16360a2fea060d615a32b45270f8a8fc` |
| 4B | `Qwen/Qwen3.5-4B` | `851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a` |

## 下载与转换环境

长任务在转换主机的 tmux 会话内执行，如果转换主机是 K1，先取得部署说明中的固定共用锁。使用独立 Python 环境安装 Hugging Face 客户端与转换器依赖，保存安装日志、版本清单和依赖安装包的哈希。

```sh
hf download Qwen/Qwen3.5-2B \
  --revision 15852e8c16360a2fea060d615a32b45270f8a8fc \
  --local-dir /absolute/path/to/official-2B
hf download Qwen/Qwen3.5-4B \
  --revision 851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a \
  --local-dir /absolute/path/to/official-4B
```

`converter-source/` 是固定厂商提交的干净源码，脚本通过 `model-materials/metadata/converter-source-receipt.json` 核对该源码。转换环境安装 `converter-source/requirements/requirements-convert_hf_to_gguf.txt`；量化器 `llama-quantize` 在转换主机上从同一固定源码构建，随包的 K1 RISC-V 二进制不在 x86 主机执行。量化器的构建参数、编译器、动态依赖与完整文件哈希都要记录。

## 执行两个模型的加工

加工在成果包根目录执行，输出目录必须不存在。下列命令分别处理 2B 与 4B，参数依次为规格、官方输入目录、转换源码、量化器、元数据与输出目录。

```sh
MODEL_PYTHON=/absolute/path/to/venv/bin/python \
bash model-materials/tools/reproduce-official.sh \
  2B /absolute/path/to/official-2B "$PWD/converter-source" \
  /absolute/path/to/llama-quantize "$PWD/model-materials/metadata" \
  /absolute/path/to/new-2B-output

MODEL_PYTHON=/absolute/path/to/venv/bin/python \
bash model-materials/tools/reproduce-official.sh \
  4B /absolute/path/to/official-4B "$PWD/converter-source" \
  /absolute/path/to/llama-quantize "$PWD/model-materials/metadata" \
  /absolute/path/to/new-4B-output
```

脚本先核对官方文件、分片索引、模型配置、词元器与转换源码身份，再生成 `official-BF16.gguf`、`official-Q4_0-embQ4_0.gguf` 与 `official-Q4_0-embQ4_0-dv64k.gguf`。官方 BF16 路径只量化一次，不启用 `--allow-requantize`，词嵌入与输出权重都指定为 Q4_0。转换保留官方 MTP 张量，随后追加 65536 行草稿头；官方默认转换已含 MTP，历史 4B 的 MTP 追加流程不再执行。脚本处理文本模型，不导出视觉投影器。

## 产物验收与部署

验收分两步。第一步保存输入前后收据、源码前后收据、工具收据、环境清单、全部日志、输出收据与退出状态，成功阶段的标志为 `conversion-complete-validation-pending`。第二步检查张量、词元器、模板、数值、自然回答与 K1 匹配性能，新产物在这一步建立独立身份与验收记录。

新产物在建立独立身份与验收记录后可以作为独立发布材料部署，文件哈希不同要在独立记录中说明数据与结构差异。普通交付启动器只接受实测清单中的两个完整文件散列，其他 GGUF 在入口处被拒绝。

## 实测模型的来源

本次实测的两个 GGUF 来自历史第三方 GGUF 加工，原始来源说明和输入身份保存在 `model-materials/REPRODUCIBILITY.md` 与 `official-source-lock.json`，原始说明中的仓库链接保留历史含义。

## 适用范围

配置：x86_64 转换主机；GCC 11.4.0，CMake 3.22.1，Q4_0，64k 前缀头，torch 2.11.0+cpu。输入为固定官方修订，输入收据逐文件核对；每个模型各一次转换，量化只执行一次。

- 待验证：交付 GGUF 到官方检查点的修订级对应。阻塞：Unsloth 发布页只在元数据写明 `base_model: Qwen/Qwen3.5-2B`（4B 相同），不给官方提交号。解除条件：取得该提交号，或用同一脚本从官方修订重做交付路径并逐张量对照。
