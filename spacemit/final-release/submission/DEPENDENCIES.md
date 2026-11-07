# 运行依赖与模型身份

目标设备为 SpaceMiT K1，系统为 Linux RISC-V 64 位用户空间。运行需要 Python 3、Bash、tmux、flock 与系统 C／C++ 动态库，服务检查另需 `curl`；从源码重建还需要 CMake、Ninja 及支持厂商 IME 内建函数的 GCC 14。模型加工的 Python 依赖由 `converter-source/requirements/requirements-convert_hf_to_gguf.txt` 固定。本页列出的 `runtime/`、`converter-source/` 与 `model-materials/` 路径位于 `code-and-scripts.zip`。

## 运行库

| 运行库 | 已测版本 | SHA-256 |
| --- | --- | --- |
| `libspert.so.0.6.2` | SPERT 0.6.2 | `0db8febc30aa49d6915c174a8f65b076dbbc7f61a4a3a6e18319eb0aa289b7fe` |
| `libspine_tcm.so.3.0.1` | TCM 用户态库 3.0.1 | `cafb7ae99e0490e3df2f5b29c44c41e87dc07413a85bf19e7f4e68c0e99c4e2b` |

完整依赖及别名身份见 `runtime/build/build-receipt.json`，启动器按该收据逐项核对文件。厂商编译器、SPERT 与 TCM 用户态库由使用方另行准备，部署入口和环境变量都可以指定它们的目录，这些设置只定位依赖，不选择优化配置。

| 设置 | 默认目录 |
| --- | --- |
| `K1_SPERT_DIR` | `$HOME/Projects/spacemit-llama/spert/spine-runtime.riscv64.0.6.2` |
| `K1_TCM_DIR` | `$HOME/Projects/llm-bench/.toolchain/spine-tcm` |
| `K1_CC` | `$HOME/Projects/llm-bench/.toolchain/gcc14/usr/bin/gcc-14` |
| `K1_CXX` | `$HOME/Projects/llm-bench/.toolchain/gcc14/usr/bin/g++-14` |

## 公开获取

两个运行库可以从厂商发布页取得，下表记录已测归档的身份。TCM 用户态库随 0.6.0 的发布包提供，SPERT 使用 0.6.2 的发布包，解包后得到的文件散列与上表一致。

| 发布包 | 版本 | 字节 | 归档 SHA-256 | 包含已测文件 |
| --- | --- | ---: | --- | --- |
| `spine-runtime.riscv64.0.6.2.tar.gz` | 0.6.2 | 77,580 | `fc062cc83a49c98011976fa9620739841c74a619379785172d0f8959df65be47` | `lib/libspert.so.0.6.2` |
| `spacemit-tcm_3.0.1_riscv64.deb` | 3.0.1 | 29,794 | `9c6a9c0e0daf3aee501fd791cb3ce0e1f7c00a66a1f84b9843aeb9bfea97cfd2` | `usr/lib/libspine_tcm.so.3.0.1` |

```text
https://github.com/spacemit-com/spine-runtime/releases/download/0.6.2/spine-runtime.riscv64.0.6.2.tar.gz
https://github.com/spacemit-com/spine-runtime/releases/download/0.6.0/spacemit-tcm_3.0.1_riscv64.deb
```

依赖核对脚本随证据包提供，路径为 `reports/raw/dependency-check-20261106-r1/`。在下载目录执行 `python3 verify-dependencies.py --check <下载目录>` 完成比对，再用 `--record runtime/build/build-receipt.json` 写入运行收据，两次运行都以同目录的 `expected.json` 为唯一定义。

## 实测模型

| 模型文件 | SHA-256 |
| --- | --- |
| `Qwen3.5-2B-MTP-Q4_0-embQ4_0-dv64k.gguf` | `56f0ddd90dfa0e2456af6cb4718ece419678d21a75d65e27353319b5e431a2fa` |
| `Qwen3.5-4B-MTP-Q4_0-embQ4_0-dv64k.gguf` | `0adf6cce5df53921606033c39a13fae2054543b78af0e7ff98860e86f078ac0f` |

模型权重由使用方另行取得，两个文件来自历史 Unsloth 发布的 GGUF 加工，权重与词嵌入都采用标准 Q4_0。文件名含 MTP 标识，交付默认关闭草稿解码；起点和优化版使用同一文件，因此性能对照不包含量化变化。部署启动器只接受上表中的两个完整散列。

官方检查点的转换、量化与打包已完成，两个官方产物在 K1 上完成加载和一次事实短回答，记录见证据包的 `reports/2026-10-21-official-conversion.md` 与 `reports/2026-11-06-official-load-results.md`。新产物的完整代码质量任务登记在转换报告的“适用范围”一节。

## 设备能力边界

本次测量使用普通用户和项目共用锁，模型缓冲区的 TCM 映射核验记录在证据包的 `reports/2026-10-16-final-release-tcm.md`。两个模型的短推理没有打开或映射真实 TCM，生产源码、二进制与默认参数保持原身份。
