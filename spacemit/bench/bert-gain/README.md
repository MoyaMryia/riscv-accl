# BERT 收益预测数据采集

本工具为现有 BERT 编码器增加独立收益头。
[基础协议](../../experiments/2026-11-07-bert-gain.md)定义样本、拆分、时限、质量参考和采用门禁。
正式运行使用 [r3 补充协议](../../experiments/2026-11-07-bert-gain-r3.md)。
[正式结果](../../reports/2026-11-07-bert-gain-results.md)记录 192 次尝试、候选训练与拒绝采用的结论。

## 文件

- `cases.json`：48 条新文本，16 个互相隔离的任务族，固定函数测试输入与预期输出。
- `collect.py`：冻结计划，启动隔离 worker，记录全部尝试，导出完整配对和质量结果。
- `encode.py`：从 PyTorch 生成参考，核对原生向量，合并配对、向量与分类耗时。
- `encode_board.py`：核对原生产运行库与编码器收据，启动原生编码器。
- `run-board.sh`：在 tmux 内持共用锁运行冻结计划，写入软内存观测。
- `test_collect.py`、`test_encode.py`、`test_stream.py`：独立数值参考和故障注入测试，由 `tools/ci-local.sh python` 执行。

## 部署

在板端创建新目录。
把本目录的 Python 文件、题集与启动脚本复制到该目录的 `tools/`。
把下列依赖复制到同一个 `tools/`：

- `spacemit/bench/mtp-r3/diagnostic.py`
- `spacemit/bench/mtp-r3/batch_controller.py`
- `spacemit/bench/final-default/effective.py`
- `spacemit/serve/cached-document-chat.py`，目标名为 `chat.py`
- `spacemit/final-release/rss-watch.py`

把 `spacemit/serve/decode-router/` 的运行模块复制到 `tools/router/`。
复制原生产模型清单与构建收据。
复制原 `bert-router-v1` 编码器、意图头与两者的既有散列。
运行前保存协议、工具与输入配置。

## 采集

先运行 `collect.py prepare --help` 查看所需路径。
用 `prepare --smoke` 在单独目录冻结四次冒烟检查。
用不带 `--smoke` 的 `prepare` 在另一个新目录冻结正式计划。
每个计划固定全部参数、时限与重试次数。
`prepare` 后保持工具与计划不变。

在 tmux 内运行：

```bash
bash tools/run-board.sh PLAN_DIR SHARED_LOCK
```

`PLAN_DIR/batch/report.json` 保留全部计划尝试的最终状态。
`pairs.jsonl` 只保存完整时长配对，包含功能失败的布尔标记。
`pair_metadata.jsonl` 保存两个臂的输出长度和草稿计数。
失败或不完整尝试使批次返回非零。

## 编码与训练

在本机用 `encode.py reference` 为冻结计划生成独立 PyTorch 参考。
在板端用 `encode_board.py` 核对原生分词、CLS 与分类耗时。
该入口要求 tmux 和 FD 9 共用锁。
编码器结束后，再启动解码采集，避免两个推理进程争用计算资源。

采集结束后合并数据：

```bash
python3 tools/encode.py join --pairs PLAN_DIR/batch/pairs.jsonl \
  --native ENCODING_DIR/vectors --output rows.jsonl
```

在有 numpy 的本机环境训练：

```bash
python3 spacemit/serve/decode-router/bert_gain.py --rows rows.jsonl \
  --encoder-head head.json --plan PLAN_DIR/plan.jsonl \
  --collection-report PLAN_DIR/batch/report.json --output NEW_TRAIN_DIR
```

`report.json` 给出样本覆盖、开发集余量、分组测试净收益与质量失败。
采用失败时命令返回 2，只写候选头。
采用通过时额外写入 `gain-head.json`。
没有冻结计划和采集报告的训练只作探索，不能生成采用头。

## 代理

保留原意图头和原编码器。
在代理的 `--bert-head` 模式下，显式增加 `--gain-head gain-head.json --gain-model 2B`。
4B 后端把 `--gain-model` 设为 `4B`。
请求必须明确给出正整数 `max_tokens`。
收益头使用同一次编码得到的 CLS 与意图，不增加编码 HTTP 请求。

候选头要求显式的 `--gain-experimental-candidate`。
代理健康状态标记候选模式。
生产默认保持不变。

## 适用范围

已完成的测量范围与后续任务见[正式结果的适用范围](../../reports/2026-11-07-bert-gain-results.md#适用范围)。
