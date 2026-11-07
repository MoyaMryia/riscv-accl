# 六项交付检查

下表把赛题要求的六项内容对应到本包的路径与验收状态。代码与脚本在 `code-and-scripts.zip`，说明与报告 PDF 在 `technical-docs.zip`，报告正文、原始记录与收据在 `evidence.zip`。

| 项目 | 材料 | 状态 |
| --- | --- | --- |
| 可运行代码 | `runtime/source/`、`runtime/build/`、`runtime/package/` | 已验证：原 r3 生产构建，两个模型共用同一二进制，源码、二进制与构建收据逐项对应。 |
| 一键部署 | `deploy.sh`、`deploy.py` | 已验证：7 项本地入口检查通过，两个模型的板端迁移、默认值、共用锁和 `/health` 检查通过。 |
| 官方转换与量化脚本 | `model-materials/tools/`、`converter-source/` | 已验证：两个官方检查点完成全链转换、Q4_0 量化与打包，张量、类型和分词器数据与交付文件一致。 |
| 转换与部署说明 | `docs/` | 说明包含固定修订、完整命令、依赖身份、日志位置与新产物验收步骤。 |
| baseline 与优化性能报告 | `reports/`、`evidence/` | 已验证：28 次普通默认请求与 12 次容量扩展请求完成；固定多轮 v2 完成 48 轮请求，2B 15/24、4B 19/24 正确；自然长上下文 12 次回答全部正确。 |
| 框架改造设计 | `docs/DESIGN.md` | 说明宽 RVV、IME route 3、B1-r2、C1、固化默认值、回退路径与未采用方案。 |

性能报告的 PDF 是 `reports/SUBMISSION-ZH.pdf` 与 `reports/SUBMISSION-REPORT.pdf`，三个压缩包内都有这两份文件；报告正文、TeX 源码和 21 份测量报告在 `evidence.zip` 的 `reports/` 目录。

报告的配置、样本数与验收状态如下。普通默认对照使用 512、2048 和 8192 三种输入，容量扩展使用 16384 与 32768 输入；固定多轮 v2 覆盖 48 轮请求；长状态与重复稳定性各有独立批次。这些批次的原始记录与收据在 `evidence.zip` 内，文件身份登记在 `evidence/report-receipt.json`。

TCM 补充检查随包提供用户态工具与设备访问证据，`docs/DESIGN.md` 记录其当前边界。权重与词嵌入都采用标准 Q4_0 格式。
