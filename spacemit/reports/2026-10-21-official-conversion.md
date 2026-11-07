# 官方检查点全链加工与结构核验

日期：2026-10-21，Asia/Singapore。
要求依据：`Requirements.md` 基础要求 1 与评分项 F3（5 分）。
本文件记录两个官方检查点的转换、量化、打包与结构核验。

## 1 结论

已验证：两个官方检查点在转换主机上完成 BF16 转换、Q4_0 量化与 64k 前缀头打包。
输入身份、源码身份、工具身份与输出身份均有收据。
已验证：新产物与已交付文件张量名称、形状、类型、词元器计数与词元表摘要一致。
已验证：两个模型的对话模板与已交付文件不同。
新产物哈希与交付清单不同，现有启动器会拒绝新文件。

## 2 身份

| 项 | 2B | 4B |
| --- | --- | --- |
| 官方仓库修订 | `15852e8c16360a2fea060d615a32b45270f8a8fc` | `851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a` |
| 输入文件数 | 13 | 14 |
| 输入摘要 | `input-receipt.json` | `input-receipt.json` |

| 产物 | 字节 | SHA-256 |
| --- | ---: | --- |
| 2B BF16 | 3897387840 | `12c27293b05f525c62aed52f7e8a9fed1f2b62df891e9a112db2b74aa51395d7` |
| 2B Q4_0 | 1105627968 | `a6071b6490fd0b07b6ddb2c67a8b6437e3298c72d5a581df9b490ab81cc78df1` |
| 2B Q4_0 dv64k | 1181125536 | `3a155fce6eff680021c4bfe01ebee6399ffa8e1d604cc6439523fc4ef98cd036` |
| 4B BF16 | 8665620192 | `c4d46ee53f0dc874d28a784dd2934fcdee8d91b5e203d34b45a97d2e825a1157` |
| 4B Q4_0 | 2447892192 | `0351f2bf7286c7ad1461aa1a94ee869734c3ec4e386984f4906ddf0ccd999ee9` |
| 4B Q4_0 dv64k | 2542264096 | `96f21e75d9a3879d00906f2f3285cdbd785924500082a4015305ab5c10ea9780` |

| 压缩包 | 字节 | SHA-256 |
| --- | ---: | --- |
| `qwen35-2b-official-r1.tar.gz` | 1106608577 | `293d34f814a0ef89dc1a34b769a727b9fb7c71d3ad9f5f8d7eb7bfd4126fae15` |
| `qwen35-4b-official-r1.tar.gz` | 2401877251 | `1f8658ed1936e38d21279329842a9267d47aa58512222715664741cb83d49030` |

交付文件的 SHA-256 为 2B `56f0ddd9…`、4B `0adf6cce…`。
新产物与交付文件逐字节不同。
已确认对话模板不同，张量名称、形状与类型相同。

## 3 转换条件

| 项 | 值 |
| --- | --- |
| 主机 | x86_64，16 核，30 GB 内存 |
| 转换源码 | `lab/local-reference/source-a990751-clean`，源码收据 SHA-256 `058b9f96…` |
| 编译器 | GCC 11.4.0 |
| CMake | 3.22.1，Release，CURL 关，测试、示例、服务器关 |
| 量化器 | `llama-quantize`，SHA-256 `32018d7a…` |
| Python | 3.10.12，torch 2.11.0+cpu，transformers 4.57.6，gguf 0.19.0 |
| 量化参数 | 词嵌入 Q4_0，输出张量 Q4_0 |
| 打包 | 64k 前缀头，2B 层 24，4B 层 32 |

量化器构建记录见 `quantizer-build-receipt.json`。
处理器为 CPU，无 GPU 后端。

## 4 结构核验

以已交付的 2B 与 4B 64k 文件为参考，逐张量比较。

| 模型 | 张量数 | 检查项 | 不一致项 |
| --- | ---: | ---: | --- |
| 2B | 336 | 680 | 文件摘要、对话模板 |
| 4B | 442 | 892 | 文件摘要、对话模板 |

张量名称集合、形状、类型全部一致。
词元器计数一致，两个模型均为 248320。
词元表摘要与词元器类型一致。
模板不同，文件摘要也不同。

对话模板检查：

| 模型 | 已交付模板字符数 | 官方模板字符数 |
| --- | ---: | ---: |
| 2B | 7991 | 7755 |
| 4B | 7816 | 7756 |

历史交付产物从 Unsloth GGUF 开始加工，并沿用其内置对话模板。
此次官方检查点转换产物使用官方模板。
本报告将此项记录为来源差异。
现有交付产物保持不变，以保持已测文件身份与历史结果的对应关系。

模板兼容性说明：当前客户端显式设置 `enable_thinking=false`。
两个模型的新旧模板在单 system、纯用户、多轮与一次工具调用往返用例中渲染相同的提示文本。
这些用例没有模板导致的输入文本差异，模板差异不单列为 token 速度优化项。

### 4.1 模板复现

服务器默认读取 GGUF 的 `tokenizer.chat_template` 字段。
使用新转换产物可取得官方模板，使用已交付文件可取得交付模板。
模板来源必须与模型规格对应，2B 与 4B 分别提取。

在安装 `gguf` 的转换环境中运行以下命令。
将输入路径替换为所选 GGUF，将输出路径替换为新文件路径。

```bash
python3 - /path/to/Qwen3.5-2B.gguf /tmp/qwen35-2b.jinja <<'PY'
import sys
from pathlib import Path
from gguf import GGUFReader

reader = GGUFReader(sys.argv[1])
template = reader.fields['tokenizer.chat_template'].contents()
with Path(sys.argv[2]).open('x', encoding='utf-8', newline='') as output:
    output.write(template)
print(len(template))
PY
sha256sum /tmp/qwen35-2b.jinja
```

输出字符数必须与上表对应。
模板摘要见 [`identities.json`](raw/template-check-20261021-r1/identities.json)。
提取操作只读 GGUF，输出文件已存在时会失败。

在独立验证服务器的原启动参数中追加以下选项：

```text
--jinja --chat-template-file /tmp/qwen35-2b.jinja --reasoning off
```

客户端继续传入 `"chat_template_kwargs": {"enable_thinking": false}`。
此方法用外置模板覆盖模型内置模板，GGUF 文件与其摘要保持不变。
4B 使用对应的 GGUF 与独立模板路径。
现有生产启动配置保持不变。

## 5 下一步

新产物不能直接替换交付文件。
现有启动器按发布清单校验哈希，会拒绝新文件。
采用前必须完成两项检查：
第一，在 K1 上加载新文件并完成固定题回答。
第二，用相同负载与交付版配对测量请求时长。

传输需求：2B 文件 1.18 GB，4B 文件 2.54 GB。
板端推理检查使用项目共用锁，并在 tmux 中执行。

## 6 记录

证据目录为 `spacemit/reports/raw/official-conversion-20261021-r1/`。

| 文件 | 内容 |
| --- | --- |
| `2b/`、`4b/` | 输入收据、源码收据、工具收据、转换与量化日志、输出收据、结构核验 |
| `packages/` | 两个压缩包的收据与成员清单 |
| `quantizer-build-receipt.json` | 量化器源码、编译器、构建选项、二进制与日志摘要 |

模板检查记录位于 `raw/template-check-20261021-r1/`。
`identities.json` 记录四个模板的字符数与摘要。
`2B-render-precheck.json` 与 `4B-render-precheck.json` 各记录 7 类消息与 3 种思考设置的组合。
三种设置为显式关闭、显式开启和不传该参数。
两个 diff 文件记录模板源码差异。

大文件保留在转换主机 `lab/official-models/`，不进入仓库。

## 适用范围

转换平台：x86_64 转换主机。
2026-11-06 的后续 K1 加载与一次事实短回答见[加载报告](2026-11-06-official-load-results.md)。
配置：GCC 11.4.0，CMake 3.22.1，Q4_0，64k 前缀头，torch 2.11.0+cpu。
输入：固定官方修订，输入收据逐文件核对。
样本：每个模型各一次转换，量化只执行一次。
结构核验比较名称、形状与类型，不比较张量数值。
转换阶段的模板检查使用 Jinja2 的 `ImmutableSandboxedEnvironment`。
每个模型检查 21 个固定组合。
显式关闭思考模式的 7 个组合中，前述四类用例的提示文本一致。
其余 3 个组合检查双 system 或 developer 消息，官方模板均拒绝这些请求。
模板检查未测量 token 速度，现有交付模板保持不变。
待验证：官方产物的完整代码质量。阻塞：后续加载批次只检查事实短回答。解除条件：两个官方产物在板上完成固定题，输出通过 106 项代码检查。
待验证：性能。阻塞：尚无板端配对测量。解除条件：与交付版同负载配对，请求时长不慢于交付版 3%。
