# 赛题提交页上传指南

本页把赛题提交页的五个字段对应到本仓库的实际文件。
其中四个字段是上传槽位，`pack-portal.sh` 生成前三个槽位的压缩包。
赛题：RISC-V 高水平应用方向 > 基于 K1 AI CPU 的 Qwen3.5 本地部署与性能优化。
核对日期：2026-11-06，Asia/Singapore。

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

大小与文件数为 2026-11-06 的一次实测结果。
同一输入重复运行生成相同字节。

| 槽位 | 压缩包 | 内容 | 大小 | 文件数 |
| --- | --- | --- | ---: | ---: |
| 相关证明材料 | `code-and-scripts.zip` | `runtime/`、`converter-source/`、`model-materials/`、`tools/`、部署入口与包内说明 | 84,881,403 字节 | 6602 |
| 技术文档 | `technical-docs.zip` | `docs/`、`reports/`、`Requirements.md` | 557,404 字节 | 23 |
| 其他材料附件 | `evidence.zip` | `manifest.json`、`evidence/` 中的核验收据与补充归档 | 3,083,370 字节 | 261 |
| 项目演示视频 | 待录制 | 无 | 无 | 无 |

三个压缩包都在上限以内。
每个压缩包内含 `SHA256SUMS` 与 `SYMLINKS`。
输出目录中的同名文件 `SHA256SUMS` 记录三个压缩包的身份。

包内 `project/` 保存仓库副本与本机 `lab/` 产物，共 2,741,373,871 字节，不进入上传包。
`evidence/k1-final-20261013-r3.tar.gz` 是原归档的副本，共 1,503,683,264 字节，不进入上传包。
原归档的 SHA-256 为 `d2adc88afcb3996047b6e925d40b0bcc0054a449f9616238f698eee1c092855a`，记录在 `evidence/original-r3-archive-receipt.json` 中。
`runtime/` 已包含同一生产构建的可执行文件与源码。

`evidence.zip` 有 3 个文件不在包级清单中：`evidence/report-refresh-receipt.json`、`evidence/tcm/SHA256SUMS`、`evidence/ultralong/SHA256SUMS`。
包级清单生成器按设计跳过这两个文件名，以免出现自引用。
脚本把这类文件数单独打印。

## 六项交付内容对照

| 提交页要求 | 包内路径 | 所在压缩包 |
| --- | --- | --- |
| 可运行代码 | `runtime/source/`、`runtime/build/`、`runtime/package/` | `code-and-scripts` |
| 一键部署脚本 | `deploy.sh`、`deploy.py`、`docs/DEPLOYMENT.md` | `code-and-scripts` 与 `technical-docs` |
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
bash spacemit/final-release/pack-portal.sh lab/portal-upload-20261031
```

脚本拒绝已存在的输出目录，并保留该目录原内容。
脚本在失败时删除本次的输出目录。
脚本用包级 `final-release/SHA256SUMS` 核对每个槽位的文件内容。
该清单在本脚本运行前已生成，是独立参照。

检查记录：2026-10-31 用 400,000 字节的临时上限触发上限分支，退出码为 1。
同日改动一个槽位文件触发内容核对，退出码为 1。
2026-11-06 重新生成三个压缩包，`sha256sum -c` 三项全部通过。最终目录为 `lab/portal-upload-20261106-r2`。

核对压缩包身份。

```sh
cd lab/portal-upload-20261031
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

建议填写 `K1 Qwen3.5 本地部署优化`。
该名称含 6 个汉字、9 个字母与数字字符，非空白字符共 15 个。
含两个空格共 17 个字符。
字段要求 2～15 汉字，名称中的汉字数为 6。

## 演示视频

任务：在 K1 上录制一次完整演示，并提交单文件压缩包。
`final-release/` 与 `spacemit/reports/` 中没有录像文件。
录制按下列顺序进行。

上传包目录为 `lab/portal-upload-20261106-r2`。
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

大小与文件数来自 2026-10-31 本机 `final-release/` 目录的一次打包。
提交页写 500 M；脚本按 500 MB 判定，该值小于 500 MiB。数值见脚本的 `max_bytes`。
模型权重与厂商运行库的提供方式见[依赖说明](DEPENDENCIES.md)。
