# 赛题提交页上传指南

本页把赛题提交页的五个字段对应到本仓库的实际文件。
其中四个字段是上传槽位，`pack-portal.sh` 生成前三个槽位的压缩包。
赛题：RISC-V 高水平应用方向 > 基于 K1 AI CPU 的 Qwen3.5 本地部署与性能优化。
核对日期：2026-11-07，Asia/Singapore。

## 提交页字段

| 字段 | 提交页限制 | 要求 |
| --- | --- | --- |
| 项目名称 | 2～15 汉字 | 必填 |
| 相关证明材料 | 压缩包，500 M，单文件 | 必填 |
| 项目演示视频 | 压缩包，500 M，单文件 | 必填 |
| 技术文档 | 压缩包，500 M，单文件 | 必填 |
| 其他材料附件 | 压缩包，500 M，单文件 | 可选 |

每支队伍每天最多提交 5 次。
每个赛段以最后一次提交的作品为准。

## 上传槽位与本地材料

大小与校验文件数为 2026-11-07 的一次实测结果。
生成过程固定条目顺序与时间戳。

| 槽位 | 压缩包 | 内容 | 大小 | 校验文件数 |
| --- | --- | --- | ---: | ---: |
| 相关证明材料 | `code-and-scripts.zip` | 运行代码、转换工具、部署入口与文档上下文 | 224,479,560 字节 | 39374 |
| 技术文档 | `technical-docs.zip` | `docs/`、`reports/`、`Requirements.md` 与文档上下文 | 139,313,036 字节 | 32777 |
| 其他材料附件 | `evidence.zip` | 清单、核验收据、补充归档与文档上下文 | 141,966,884 字节 | 33038 |
| 项目演示视频 | 待录制 | 无 | 无 | 无 |

三个压缩包都在上限以内。
校验文件数为每个包根目录中 `SHA256SUMS` 的行数。
符号链接单独记录在 `SYMLINKS` 中。
每个压缩包内含 `SHA256SUMS` 与 `SYMLINKS`。
输出目录中的同名文件 `SHA256SUMS` 记录三个压缩包的身份。

r7 组装时，本机完整成果包的 `project/` 目录共 3,609,796,252 字节。
每个上传包附带文档、报告与 `project/` 上下文。
历史 `k1-unified-20261013-rc1.tar.gz` 共 2,680,764,089 字节，上传包用其既有散列收据代替归档链接。
`evidence/k1-final-20261013-r3.tar.gz` 是原归档的副本，共 1,503,683,264 字节，不进入上传包。
原归档的 SHA-256 为 `d2adc88afcb3996047b6e925d40b0bcc0054a449f9616238f698eee1c092855a`，记录在 `evidence/original-r3-archive-receipt.json` 中。
`runtime/` 已包含同一生产构建的可执行文件与源码。

`evidence/report-refresh-receipt.json` 记录本次全包清单的生成结果。
包外的完整成果包清单跳过该文件和自身的 `SHA256SUMS`，避免自引用。
历史目录中的同名收据仍进入包外清单。
每个压缩包内部的 `SHA256SUMS` 独立记录实际上传文件，包含刷新收据。
`evidence/report-receipt.json` 记录实际包内 `reports/` 的 21 个文件身份，PDF 为英文 11 页、中文 9 页。
旧组装收据保留在 `evidence/stage-20261016-report-receipt.json`。
本次从三个实际 ZIP 中分别核对这 21 个文件与 PDF 页数。
脚本单独打印清单外文件数。

## 六项交付内容对照

| 提交页要求 | 包内路径 | 所在压缩包 |
| --- | --- | --- |
| 可运行代码 | `runtime/source/`、`runtime/build/`、`runtime/package/` | `code-and-scripts` |
| 一键部署脚本 | `deploy.sh`、`deploy.py`、`rss-watch.py`、`docs/DEPLOYMENT.md` | `code-and-scripts` 与 `technical-docs` |
| 转换与量化脚本 | `model-materials/tools/`、`converter-source/` | `code-and-scripts` |
| 转换与部署说明 | `docs/MODEL-CONVERSION.md`、`docs/DEPLOYMENT.md` | `technical-docs` |
| baseline 与优化版测试报告 | `reports/SUBMISSION-ZH.pdf`、`reports/SUBMISSION-REPORT.pdf` | `technical-docs` |
| 框架改造或压缩设计说明 | `docs/DESIGN.md` | `technical-docs` |

每项的实测范围与配置见[六项交付检查](SUBMISSION-CHECKLIST.md)。

## 生成上传包

在新目录中生成三个压缩包。
输出目录必须在仓库内，且不得已存在。

```sh
cd ~/Projects/riscv-accl
bash spacemit/final-release/pack-portal.sh lab/portal-upload-20261107-r9
```

脚本拒绝已存在的输出目录，并保留该目录原内容。
脚本在失败时删除本次的输出目录。
脚本用包级 `final-release/SHA256SUMS` 核对每个槽位的文件内容。
该清单在本脚本运行前已生成，是独立参照。

检查记录：2026-10-31 用 400,000 字节的临时上限触发上限分支，退出码为 1。
同日改动一个槽位文件触发内容核对，退出码为 1。
2026-11-07 重新生成三个压缩包，`sha256sum -c` 三项全部通过。最终目录为 `lab/portal-upload-20261107-r9`。

核对压缩包身份。

```sh
cd lab/portal-upload-20261107-r9
sha256sum -c SHA256SUMS
```

解压后核对包内文件与符号链接。

```sh
unzip -q code-and-scripts.zip
cd code-and-scripts
sha256sum -c SHA256SUMS
find . -type l -printf '%P -> %l\n' | LC_ALL=C sort | diff - SYMLINKS
```

## 项目名称

建议填写 `端侧大模型部署优化`。
该名称含 9 个汉字，符合 2～15 汉字的字段要求。

## 演示视频

视频由用户手动录制。
材料准备过程不生成视频，不运行录像程序。
任务：在 K1 上录制一次完整演示，并提交单文件压缩包。
`final-release/` 与 `spacemit/reports/` 中没有录像文件。
录制按下列顺序进行。

上传包目录为 `lab/portal-upload-20261107-r9`。
任务：按下列顺序录制演示视频。

1. 执行 `bash deploy.sh /absolute/path/to/model.gguf` 启动服务。
2. 读取 `/health` 的输出。
3. 用 2B 模型发送一次请求，显示首词元时延和每秒词元数。
4. 用 4B 模型重复一次请求。
5. 显示一份 `reports/SUBMISSION-ZH.pdf` 中的对比数据页。

命令见[部署说明](DEPLOYMENT.md)。
阻塞：当前没有 K1 演示录像文件可用。
解除条件：录像文件上传成功，且字段状态为已提交。

## 适用范围

配置：2026-11-07 本机成果包，三个上传压缩包各生成一次。
提交页写 500 M；脚本按 500 MB 判定，该值小于 500 MiB。数值见脚本的 `max_bytes`。
模型权重与厂商运行库的提供方式见[依赖说明](DEPENDENCIES.md)。
链接检查从入口页、`docs/`、`reports/` 与模型加工说明开始。
检查沿本地 Markdown 链接遍历，目录检查覆盖被引用的目录。
原始记录与第三方源码保持原文。
