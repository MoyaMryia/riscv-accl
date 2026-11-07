# K1 最终成果

本包面向成果评审与复现，包含可运行代码、一键部署入口、官方模型转换工具、技术文档、性能报告与原始记录。两个模型共用 `k1-final-20261013-r3` 的同一份生产二进制，普通启动使用固化默认参数，不需要手动开启优化配置。完整文件身份见 `manifest.json` 与 `SHA256SUMS`，六项交付内容与检查状态见 `SUBMISSION-CHECKLIST.md`。

最终版完成一次请求的速度为厂商起点的 1.24～3.59 倍（2B）和 1.41～4.72 倍（4B）。输入 512 词元时倍数最小，32768 词元时倍数最大；服务器内存基本不变，两臂之差小于 3 MiB。逐形状数据见技术文档包中的 `02-performance-report.pdf`（中文）和证据包中的 `reports/SUBMISSION-REPORT.pdf`（英文，含证据附录），配置与样本数见两份报告的“适用范围”一节。

## 文件核对

解压上传包后，在对应槽位目录执行下列两条命令。第一条核对每个文件的 SHA-256，第二条核对符号链接记录。

```sh
sha256sum -c SHA256SUMS
find . -type l -printf '%P -> %l\n' | LC_ALL=C sort | diff - SYMLINKS
```

## 内容

三个压缩包的分工固定。`code-and-scripts.zip` 保存运行代码、转换工具、部署入口与本地文档；`technical-docs.zip` 只放三份 PDF，即转换与部署说明、性能测试报告和设计说明；`evidence.zip` 保存 21 份报告、报告引用的历史快照、原始记录和核验收据。

| 路径 | 内容 | 所在压缩包 |
| --- | --- | --- |
| `runtime/source/` | 完整可构建源码与许可证 | `code-and-scripts.zip` |
| `runtime/build/` | K1 可执行文件、项目动态库和构建收据 | `code-and-scripts.zip` |
| `runtime/package/` | 固定默认启动器、重建脚本与完整补丁 | `code-and-scripts.zip` |
| `deploy.sh` | 创建 tmux 会话并受锁启动服务的一键入口 | `code-and-scripts.zip` |
| `converter-source/` | 固定官方转换工具源码 | `code-and-scripts.zip` |
| `model-materials/` | 官方输入身份、转换、量化与打包脚本 | `code-and-scripts.zip` |
| `tools/tcm/` | 真实 TCM 用户态接口 | 三个压缩包 |
| `docs/` | 部署、模型加工、设计和依赖说明 | 三个压缩包 |
| `01-model-conversion-and-deployment.pdf` | 转换与部署说明 | `technical-docs.zip` |
| `02-performance-report.pdf` | 性能测试报告（中文） | `technical-docs.zip` |
| `03-design.pdf` | 框架改造设计说明 | `technical-docs.zip` |
| `reports/*.pdf` | 中英文报告 | `evidence.zip` |
| `reports/*.md`、`reports/*.tex` | 报告正文与 TeX 源码 | `evidence.zip` |
| `project/` | 报告引用的历史快照 | `evidence.zip` |
| `evidence/` | 原始记录、核验收据和归档身份 | `evidence.zip` |

## 启动

先在本槽位的 `docs/DEPENDENCIES.md` 中核对运行库与模型身份，再在 K1 上解压成果包。模型路径必须是本机实际文件，命令在成果包根目录执行。

```sh
bash deploy.sh /absolute/path/to/model.gguf
```

入口创建独立 tmux 会话和日志目录，服务器取得项目共用锁后核对模型、二进制与运行库身份。模型加载结果写入日志，服务就绪必须通过 `/health` 核对。完整步骤、只读预览和源码重建见 [部署说明](DEPLOYMENT.md)。

## TCM 补充检查

[用户态接口](../../tcm/README.md)提供状态查询和受锁保护的块访问，普通用户打开 `/dev/tcm` 返回 `EACCES`。本次两个模型的短推理没有打开或映射真实 TCM，生产源码、二进制与默认参数保持原身份。完整调查记录见 `evidence.zip` 中的 `reports/2026-10-16-final-release-tcm.md`。

## 后续验收记录

2026-10-16 之后的独立验收记录随 `evidence.zip` 放在 `reports/` 目录，正文与 TeX 源码都在该压缩包内。两个官方检查点完成转换、量化和打包，独立复核确认张量、类型与分词器数据一致（`reports/2026-10-21-official-conversion.md`）。固定多轮 v2 完成 48 轮请求，独立复核 2B 15/24、4B 19/24 正确，用户接受测得质量并保留已知错误（`reports/2026-10-21-fixed-multi-turn-v2-results.md`）。

自然长上下文的短、16k、32k 档位共 12 次回答全部正确（`reports/2026-10-22-long-context-natural-results.md`）。长输入重复稳定性的 10 次请求全部通过，最大与最小请求时长之比为 1.005～1.017（`reports/2026-11-06-repeat-stability-results.md`）。长状态测量完成召回与分块续写，正负结果分别记录（`reports/2026-11-06-long-state-results.md`）。逐项路径贡献在同一 r3 二进制上完成 5 个臂、2 个模型的 10 次测量，关闭宽 RVV 后请求时长变为对照的 2.03～2.67 倍（`reports/2026-11-07-ablation-results.md`）。

## 适用范围

[模型转换说明](MODEL-CONVERSION.md)提供从固定官方检查点开始的完整命令，当前实测使用历史加工的两个固定 GGUF。本包不包含模型权重、厂商运行库或凭据，两者的获取方式见 [依赖说明](DEPENDENCIES.md)。16k／32k 补测只扩大上下文容量，普通默认容量仍为 12288，历史独立硬件测试结果属于各自历史配置，不计入本发布收益。

- 待验证：真实 TCM 块读写与推理收益。阻塞：`/dev/tcm` 只允许 root 访问。解除条件：取得合法设备访问权限后执行块读写检查和配对推理测量。
