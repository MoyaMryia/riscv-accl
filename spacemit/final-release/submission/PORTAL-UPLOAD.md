# 赛题提交页上传指南

本页把赛题提交页的五个字段对应到本仓库的实际文件。其中四个字段是上传槽位，`pack-portal.sh` 生成前三个槽位的压缩包。赛题：RISC-V 高水平应用方向 > 基于 K1 AI CPU 的 Qwen3.5 本地部署与性能优化。核对日期：2026-11-28，Asia/Singapore。

## 提交页字段

| 字段 | 提交页限制 | 要求 |
| --- | --- | --- |
| 项目名称 | 2～15 汉字 | 必填 |
| 相关证明材料 | 压缩包，500 M，单文件 | 必填 |
| 项目演示视频 | 压缩包，500 M，单文件 | 必填 |
| 技术文档 | 压缩包，500 M，单文件 | 必填 |
| 其他材料附件 | 压缩包，500 M，单文件 | 可选 |

每支队伍每天最多提交 5 次。每个赛段以最后一次提交的作品为准。

## 上传槽位与本地材料

大小与校验文件数为 2026-11-28 的一次实测结果。生成过程固定条目顺序与时间戳。

| 槽位 | 压缩包 | 内容 | 大小 | 校验文件数 |
| --- | --- | --- | ---: | ---: |
| 相关证明材料 | `code-and-scripts.zip` | 运行代码、转换工具、部署入口与本地文档 | 107,549,290 字节 | 6979 |
| 技术文档 | `technical-docs.zip` | 转换与部署说明、性能测试报告、设计说明 | 495,973 字节 | 3 |
| 其他材料附件 | `evidence.zip` | 报告正文与 TeX、历史快照、原始记录与收据 | 20,732,753 字节 | 1562 |
| 项目演示视频 | `demo-video-r1.zip` | K1 演示录像 | 15,722,238 字节 | 无 |

四个压缩包都在上限以内。校验文件数为每个压缩包根目录中 `SHA256SUMS` 的行数，演示视频包不含 `SHA256SUMS`，它的身份记录在 `final-release/SHA256SUMS`。每个材料压缩包内含 `SHA256SUMS` 与 `SYMLINKS`，输出目录中的同名文件记录三个压缩包的身份。

技术文档槽位只放三份 PDF，其余技术材料随证据包提供。三份文件如下。

| 文件 | 内容 | 来源 |
| --- | --- | --- |
| `01-model-conversion-and-deployment.pdf` | 依赖准备、官方权重转换与量化、K1 一键部署 | `technical-docs/` 的 LaTeX 源码 |
| `02-performance-report.pdf` | 中文综合报告，含起点与优化版性能对照 | `spacemit/reports/SUBMISSION-ZH.pdf` |
| `03-design.pdf` | 框架改造设计、回退路径与未采用方案 | `technical-docs/` 的 LaTeX 源码 |

本机完整成果包的 `project/` 目录共 3,612,795,481 字节。该目录保存历史快照，其中包含 974 MB 原始记录与旧归档索引。证据包只复制文档链接可达的文件，共 1282 个，约 33.8 MB；未被引用的原始记录留在仓库中。引用目录的复制上限为 4,000,000 字节和 50 个文件，该上限只在 `portal_context.py` 的 `DIRECTORY_LIMIT` 中定义。本次超过上限的引用目录有 37 个，全部位于 `project/spacemit/reports/`，其中被直接引用的文件仍按路径复制。

历史 `k1-unified-20261013-rc1.tar.gz` 共 2,680,764,089 字节，上传包用其既有散列收据代替归档链接。`evidence/k1-final-20261013-r3.tar.gz` 是原归档的副本，共 1,503,683,264 字节，不进入上传包，其 SHA-256 记录在 `evidence/original-r3-archive-receipt.json` 中。`runtime/` 已包含同一生产构建的可执行文件与源码。

`evidence/report-refresh-receipt.json` 记录本次全包清单的生成结果，包外的完整成果包清单跳过该文件和自身的 `SHA256SUMS`。`evidence/report-receipt.json` 记录 21 份报告的身份，PDF 为英文 11 页、中文 9 页。打包门禁从实际压缩包中核对这 21 个文件、PDF 页数、PDF 与 TeX 的报告源一致性，以及模型权重。

## 六项交付内容对照

| 提交页要求 | 包内路径 | 所在压缩包 |
| --- | --- | --- |
| 可运行代码 | `runtime/source/`、`runtime/build/`、`runtime/package/` | `code-and-scripts` |
| 一键部署脚本 | `deploy.sh`、`deploy.py`、`rss-watch.py`、`docs/DEPLOYMENT.md` | `code-and-scripts` |
| 转换与量化脚本 | `model-materials/tools/`、`converter-source/` | `code-and-scripts` |
| 转换与部署说明 | `01-model-conversion-and-deployment.pdf` | `technical-docs` |
| baseline 与优化版测试报告 | `02-performance-report.pdf` | `technical-docs` |
| 框架改造与压缩设计说明 | `03-design.pdf` | `technical-docs` |

每项的实测范围与配置见[六项交付检查](SUBMISSION-CHECKLIST.md)。

## 生成上传包

在新目录中生成三个压缩包。输出目录必须在仓库内，且不得已存在。

```sh
cd ~/Projects/riscv-accl
bash spacemit/final-release/pack-portal.sh final-release/portal-upload
```

脚本拒绝已存在的输出目录，并保留该目录原内容。脚本在失败时删除本次的输出目录。脚本按文档链接补齐上下文，再核对每个槽位的文件内容：代码与证据槽位对包级 `final-release/SHA256SUMS`，技术文档槽位与技术文档源逐字节比较。最终材料清单见 `final-release/提交清单.md`。

核对压缩包身份。

```sh
cd final-release/portal-upload
sha256sum -c SHA256SUMS
```

运行打包门禁，并写出核对收据。

```sh
cd ~/Projects/riscv-accl
python3 spacemit/final-release/check-portal-package.py \
  --package final-release --archives final-release/portal-upload \
  --reference spacemit/reports \
  --docs final-release/technical-docs \
  --video final-release/demo-video.zip \
  --json final-release/portal-upload/preflight.json
```

该脚本检查大小上限、单一槽位根目录、槽位入口文件、包内文件身份、符号链接、文档链接、部署入口、报告身份、PDF 页数、报告源一致性与模型权重。演示视频包检查大小、单一根目录和其中的视频文件。本次四个文件全部就位，退出状态为 0。

检查记录：2026-10-31 用 400,000 字节的临时上限触发上限分支，退出码为 1。同日改动一个槽位文件触发内容核对，退出码为 1。2026-11-07 按引用闭包重新生成三个压缩包，`sha256sum -c` 三项全部通过，打包门禁退出码为 0。

解压后核对包内文件与符号链接。

```sh
unzip -q code-and-scripts.zip
cd code-and-scripts
sha256sum -c SHA256SUMS
find . -type l -printf '%P -> %l\n' | LC_ALL=C sort | diff - SYMLINKS
```

## 项目名称

建议填写 `端侧大模型部署优化`。该名称含 9 个汉字，符合 2～15 个汉字的字段要求。

## 演示视频

视频由用户手动录制，材料准备过程不生成视频，不运行录像程序。录像已压缩为 `final-release/demo-video-r1.zip`，共 15,722,238 字节，使用 H.264 与 AAC，分辨率 1724×1080，帧率 60，时长 172.6 s。录像包含下列内容。

1. 执行 `bash deploy.sh /absolute/path/to/model.gguf` 启动服务。
2. 读取 `/health` 的输出。
3. 用 2B 模型发送一次请求，显示首词元时延和每秒词元数。
4. 用 4B 模型重复一次请求。
5. 显示一份 `02-performance-report.pdf` 中的对比数据页。

命令见[部署说明](DEPLOYMENT.md)。重跑打包门禁，退出状态必须为 0。

## 适用范围

配置：2026-11-07 本机成果包，三个上传压缩包各生成一次。上下文按文档链接补齐，未被引用的历史记录不进入压缩包。提交页写 500 M，脚本按 500 MB 判定，该值小于 500 MiB；上限只在 `portal_context.py` 的 `MAX_UPLOAD_BYTES` 定义，打包脚本与门禁脚本读取该值。

模型权重与厂商运行库的提供方式见[依赖说明](DEPENDENCIES.md)。链接检查从入口页、`docs/` 与模型加工说明开始，沿本地 Markdown 链接遍历。原始记录与第三方源码保持原文。
