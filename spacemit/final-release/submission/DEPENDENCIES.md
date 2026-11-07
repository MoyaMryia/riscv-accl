# 运行依赖与模型身份

## 运行库

本页的 `runtime/`、`converter-source/` 与 `model-materials/` 路径位于 `code-and-scripts.zip`。
目标为 K1、Linux 和 RISC-V 64 位用户空间。
运行必须提供 Python 3、Bash、tmux、flock 和系统 C／C++ 动态库。
服务检查还需要 `curl`。
重建另需 CMake、Ninja 及支持厂商 IME 内建函数的 GCC 14。
模型加工的 Python 依赖由固定转换源码中的 requirements 文件指定。

| 运行库 | 已测版本 | SHA-256 |
| --- | --- | --- |
| `libspert.so.0.6.2` | SPERT 0.6.2 | `0db8febc30aa49d6915c174a8f65b076dbbc7f61a4a3a6e18319eb0aa289b7fe` |
| `libspine_tcm.so.3.0.1` | TCM 用户态库 3.0.1 | `cafb7ae99e0490e3df2f5b29c44c41e87dc07413a85bf19e7f4e68c0e99c4e2b` |

完整依赖及别名身份见 `runtime/build/build-receipt.json`。
启动器按该收据核对文件，不只核对版本号。
厂商编译器、SPERT 与 TCM 用户态库不随包分发。

不同依赖字节必须独立验证。

| 设置 | 默认目录 |
| --- | --- |
| `K1_SPERT_DIR` | `$HOME/Projects/spacemit-llama/spert/spine-runtime.riscv64.0.6.2` |
| `K1_TCM_DIR` | `$HOME/Projects/llm-bench/.toolchain/spine-tcm` |
| `K1_CC` | `$HOME/Projects/llm-bench/.toolchain/gcc14/usr/bin/gcc-14` |
| `K1_CXX` | `$HOME/Projects/llm-bench/.toolchain/gcc14/usr/bin/g++-14` |

路径不同可以通过部署入口的 `--spert`、`--tcm` 或重建脚本环境变量指定。
这些设置只定位依赖，不选择优化配置。
本包保留项目生成的动态库，不包含厂商运行库。
迁移后必须重新核对动态库解析和文件身份。

## 公开获取

下列发布包与已测运行库逐字节一致（2026-11-06 核对）。

| 发布包 | 版本 | 字节 | 归档 SHA-256 | 包含已测文件 |
| --- | --- | ---: | --- | --- |
| `spine-runtime.riscv64.0.6.2.tar.gz` | 0.6.2 | 77,580 | `fc062cc83a49c98011976fa9620739841c74a619379785172d0f8959df65be47` | `lib/libspert.so.0.6.2` |
| `spacemit-tcm_3.0.1_riscv64.deb` | 3.0.1 | 29,794 | `9c6a9c0e0daf3aee501fd791cb3ce0e1f7c00a66a1f84b9843aeb9bfea97cfd2` | `usr/lib/libspine_tcm.so.3.0.1` |

下载地址：

- `https://github.com/spacemit-com/spine-runtime/releases/download/0.6.2/spine-runtime.riscv64.0.6.2.tar.gz`
- `https://github.com/spacemit-com/spine-runtime/releases/download/0.6.0/spacemit-tcm_3.0.1_riscv64.deb`

TCM 用户态库随 0.6.0 的发布包提供，SPERT 使用 0.6.2 发布包。
解包得到的运行库散列与上表“运行库”一节相同。
核对脚本见[依赖核对记录](../../reports/raw/dependency-check-20261106-r1/verify-dependencies.py)。
先运行 `python3 verify-dependencies.py --check <下载目录>`，再运行
`--record runtime/build/build-receipt.json`。
两者都以 [expected.json](../../reports/raw/dependency-check-20261106-r1/expected.json) 为唯一定义。

## 实测模型

| 模型文件 | SHA-256 |
| --- | --- |
| `Qwen3.5-2B-MTP-Q4_0-embQ4_0-dv64k.gguf` | `56f0ddd90dfa0e2456af6cb4718ece419678d21a75d65e27353319b5e431a2fa` |
| `Qwen3.5-4B-MTP-Q4_0-embQ4_0-dv64k.gguf` | `0adf6cce5df53921606033c39a13fae2054543b78af0e7ff98860e86f078ac0f` |

模型权重另行取得，不随本包分发。
当前没有一个公开归档直接提供这两个确切最终产物。
现用模型来自历史 Unsloth GGUF 加工。
官方检查点的转换、量化、打包与结构核验已验证（[2026-10-21 报告](../../reports/2026-10-21-official-conversion.md)）。
官方产物的加载与一次事实短回答见[2026-11-06 报告](../../reports/2026-11-06-official-load-results.md)。
完整代码质量任务见[转换报告适用范围](../../reports/2026-10-21-official-conversion.md#适用范围)。
文件名含 MTP 标识，但交付默认关闭草稿解码。
起点和优化版使用相同文件，性能收益不包含量化变化。
新模型产物必须重新检查结构、词元器、模板、自然回答和匹配性能。

## 设备能力边界

本次测量使用普通用户和固定共用锁。
实际设备权限、堆内存回退与相关限制保留在报告中。
模型缓冲区的 TCM 映射核验见[TCM 调查报告](../../reports/2026-10-16-final-release-tcm.md)。
旧独立硬件测试结果的范围见[交付说明](../README.md)适用范围。
