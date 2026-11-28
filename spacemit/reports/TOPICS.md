# 报告主题索引

本页把 `reports/` 下的日期报告按主题归类。
按日期查找用[报告索引](README.md)。
版本与结果的分级用[结果索引](RESULTS.md)。
做过什么和停止原因用[项目工作总账](WORK-LEDGER.md)。
历史材料的适用范围用[历史材料说明](HISTORY.md)。

报告文件保持原位置和原文件名。
`raw/` 与 `snapshots/` 中的记录按原路径引用这些文件。
文档核对日期：2026-11-06，Asia/Singapore。

## 验收与交付

| 报告 | 主题 |
| --- | --- |
| [2026-09-27-requirements-audit.md](2026-09-27-requirements-audit.md) | 早期要求证据核对 |
| [2026-10-07-release-verification.md](2026-10-07-release-verification.md) | `a990751` 固定包验证 |
| [2026-10-12-current-requirements-gap.md](2026-10-12-current-requirements-gap.md) | 当日要求差距核对 |
| [2026-10-13-requirements-gap.md](2026-10-13-requirements-gap.md) | 现行要求逐项缺口 |
| [2026-10-13-unified-release-candidate.md](2026-10-13-unified-release-candidate.md) | 统一发布候选整合 |
| [2026-10-13-project-file-organization.md](2026-10-13-project-file-organization.md) | 上一轮文件整理与检查 |
| [2026-10-22-project-file-organization.md](2026-10-22-project-file-organization.md) | 本轮文档整理与归档检查 |
| [2026-10-14-final-default-comparison.md](2026-10-14-final-default-comparison.md) | 单一默认构建与真实起点对照 |
| [2026-10-16-ultralong-final-comparison.md](2026-10-16-ultralong-final-comparison.md) | 16k／32k 容量补测 |
| [2026-10-16-final-release-tcm.md](2026-10-16-final-release-tcm.md) | 最终版 TCM 路径调查 |
| [2026-10-16-next-plan.md](2026-10-16-next-plan.md) | 下一步计划 |
| [2026-10-21-official-conversion.md](2026-10-21-official-conversion.md) | 官方检查点全链加工 |
| [2026-10-21-fixed-multi-turn-results.md](2026-10-21-fixed-multi-turn-results.md) | 固定多轮验收 |
| [2026-10-21-fixed-multi-turn-v2-results.md](2026-10-21-fixed-multi-turn-v2-results.md) | 固定多轮 v2 完整测量 |
| [2026-10-21-local-multi-turn-gate-audit.md](2026-10-21-local-multi-turn-gate-audit.md) | 多轮判定器核对与重放 |
| [2026-10-22-long-context-natural-results.md](2026-10-22-long-context-natural-results.md) | 长上下文自然回答验证 |

## 质量与回答

| 报告 | 主题 |
| --- | --- |
| [2026-09-29-shared-document-cache.md](2026-09-29-shared-document-cache.md) | 共享文档缓存的换题测试 |
| [2026-09-30-chat-quality-benchmark.md](2026-09-30-chat-quality-benchmark.md) | 对话形式的缓存质量矩阵 |
| [2026-10-03-mtp-usefulness-results.md](2026-10-03-mtp-usefulness-results.md) | 检查点 MTP 完整回答 |
| [2026-10-05-adaptive-mtp-results.md](2026-10-05-adaptive-mtp-results.md) | 自适应 MTP 结果 |
| [2026-10-06-local-clean-reference-results.md](2026-10-06-local-clean-reference-results.md) | x86 干净参照质量 |
| [2026-10-06-ssm-complete-answer-results.md](2026-10-06-ssm-complete-answer-results.md) | 混合 SSM 完整回答 |
| [2026-10-06-ssm-useful-answer-example.md](2026-10-06-ssm-useful-answer-example.md) | 通过的完整回答样例 |
| [2026-10-17-2b-mtp-head-investigation.md](2026-10-17-2b-mtp-head-investigation.md) | 2B 草稿词表与回放统计 |
| [2026-10-17-r3-mtp-first-pair.md](2026-10-17-r3-mtp-first-pair.md) | r3 纯 MTP 首对完整回答 |
| [2026-10-20-2b-mtp-code-discovery.md](2026-10-20-2b-mtp-code-discovery.md) | 2B MTP 代码阶段发现 |
| [2026-10-21-2b-mtp-docstring-rule-validation.md](2026-10-21-2b-mtp-docstring-rule-validation.md) | MTP 文档字符串规则验证 |
| [2026-10-21-routing-version-clarification.md](2026-10-21-routing-version-clarification.md) | 路由模型身份与收益规则 |

## 路由与模型选择

| 报告 | 主题 |
| --- | --- |
| [2026-11-07-bert-gain-results.md](2026-11-07-bert-gain-results.md) | BERT 收益头：192 次完成，候选拒绝采用，测试回放节省 0.287% |
| [2026-11-07-bert-gain-preflight.md](2026-11-07-bert-gain-preflight.md) | BERT 收益头：原生编码 48 次通过，冒烟四次功能失败 |
| [2026-10-18-2b-bert-classifier.md](2026-10-18-2b-bert-classifier.md) | 2B 小型 BERT 意图分类器 |
| [2026-10-18-2b-decoder-router.md](2026-10-18-2b-decoder-router.md) | 两路与三路解码路由原型 |
| [2026-10-18-2b-bert-router-results.md](2026-10-18-2b-bert-router-results.md) | BERT 两路路由回归 |
| [2026-10-18-2b-router-e2e.md](2026-10-18-2b-router-e2e.md) | 2B 路由端到端结果 |

## 内核与算子

| 报告 | 主题 |
| --- | --- |
| [2026-09-23-frspec.md](2026-09-23-frspec.md) | 频次排序 32k MTP 草稿头 |
| [2026-09-24-integrated-k1.md](2026-09-24-integrated-k1.md) | 草稿表、IME 内核与回退策略整合 |
| [2026-10-01-fast-method.md](2026-10-01-fast-method.md) | 快速筛选方法的落地 |
| [2026-10-02-ime-scheduling.md](2026-10-02-ime-scheduling.md) | IME M4 调度筛选 |
| [2026-10-02-prefill-profile.md](2026-10-02-prefill-profile.md) | 冷预填充剖析 |
| [2026-10-02-recurrent-prefill.md](2026-10-02-recurrent-prefill.md) | 循环预填充融合 |
| [2026-10-03-infrastructure-research.md](2026-10-03-infrastructure-research.md) | 未用路径调研与 GEMM 路由 |
| [2026-10-06-k1-roofline-results.md](2026-10-06-k1-roofline-results.md) | 实测内存带宽与直接推理参照 |
| [2026-10-31-memory-bandwidth-results.md](2026-10-31-memory-bandwidth-results.md) | 单簇与跨簇读取、STREAM 读写吞吐和单颗内存解释 |
| [2026-10-31-inference-placement-results.md](2026-10-31-inference-placement-results.md) | 推理核心分配、固定工作线程与 DDR 计数核查 |
| [2026-11-06-long-state-results.md](2026-11-06-long-state-results.md) | 长状态召回与分块续写：两模型 8192／16384 |
| [2026-11-28-r1-results.md](2026-11-28-r1-results.md) | r1 预填充、4B 长状态与数值验收：2048／8192／16384 |
| [2026-11-27-wide-fa-tail-prefix-reuse-results.md](2026-11-27-wide-fa-tail-prefix-reuse-results.md) | 4B 8192 前缀复用分叉修复：宽 RVV 尾块门限调整与 256 词元一致复测 |
| [2026-11-07-ablation-results.md](2026-11-07-ablation-results.md) | 逐项关闭已采用路径：宽 RVV、route 3、B1-r2、C1 |
| [2026-11-07-long-prefill-profile-results.md](2026-11-07-long-prefill-profile-results.md) | 8k／16k 预填充热点：注意力、IME 与同步份额 |
| [2026-11-06-official-load-results.md](2026-11-06-official-load-results.md) | 官方检查点产物在 K1 上加载与短回答 |
| [2026-11-06-repeat-stability-results.md](2026-11-06-repeat-stability-results.md) | 长输入重复稳定性：每形状 3 次最终臂记录 |
| [2026-10-06-ssm-conv-rvv-results.md](2026-10-06-ssm-conv-rvv-results.md) | 通道主序 SSM 卷积正确性 |
| [2026-10-06-ssm-history-diagnosis.md](2026-10-06-ssm-history-diagnosis.md) | SSM 历史拷贝诊断与修复 |
| [2026-10-06-ssm-conv-repaired-results.md](2026-10-06-ssm-conv-repaired-results.md) | 修复后的 SSM 卷积筛选 |
| [2026-10-06-next-infrastructure-methods.md](2026-10-06-next-infrastructure-methods.md) | 后续基础设施方法 |
| [2026-10-07-decode-clock-repair.md](2026-10-07-decode-clock-repair.md) | 解码诊断时钟修复 |
| [2026-10-07-decode-packing-results.md](2026-10-07-decode-packing-results.md) | 持续解码与 FFN 打包 |
| [2026-10-07-ime-m1-k32-results.md](2026-10-07-ime-m1-k32-results.md) | 固定 K32 M1 特化 |
| [2026-10-13-k1-live-inspect-and-scalar-schedule.md](2026-10-13-k1-live-inspect-and-scalar-schedule.md) | 实机诊断与标量调度试验 |
| [2026-10-13-k1-tcm-access.md](2026-10-13-k1-tcm-access.md) | TCM 访问权限检查 |

## 候选与组合

| 报告 | 主题 |
| --- | --- |
| [2026-10-08-local-opportunity-audit.md](2026-10-08-local-opportunity-audit.md) | 本地仓库机会复查 |
| [2026-10-08-local-candidate-code.md](2026-10-08-local-candidate-code.md) | 四个候选的本地代码准备 |
| [2026-10-08-local-candidate-board-run.md](2026-10-08-local-candidate-board-run.md) | 四候选板端实验 |
| [2026-10-09-local-candidate-result-rejudgment.md](2026-10-09-local-candidate-result-rejudgment.md) | 候选结果重新判定 |
| [2026-10-10-combined-candidates-run.md](2026-10-10-combined-candidates-run.md) | 三项组合运行记录 |
| [2026-10-12-combined-stop-audit.md](2026-10-12-combined-stop-audit.md) | 组合停止复核 |

## 性能模型与筛选

| 报告 | 主题 |
| --- | --- |
| [2026-10-11-k1-predictor-v1.md](2026-10-11-k1-predictor-v1.md) | 性能评估基建第一版 |
| [2026-10-11-k1-model-v2.md](2026-10-11-k1-model-v2.md) | 性能建模第二版 |
| [2026-10-11-k1-simulation-methods.md](2026-10-11-k1-simulation-methods.md) | 性能仿真方法调查 |
| [2026-10-11-qemu-screen-framework.md](2026-10-11-qemu-screen-framework.md) | 自动筛选框架原型 |
| [2026-10-11-quick-screen-preparation.md](2026-10-11-quick-screen-preparation.md) | 短筛选原型准备 |
| [2026-10-11-host-screen-speed.md](2026-10-11-host-screen-speed.md) | 两台主机的筛选速度对照 |
| [2026-10-11-cross-compile-calibration-inventory.md](2026-10-11-cross-compile-calibration-inventory.md) | 交叉编译与指令标定清单 |
| [2026-10-11-server-test-workspace.md](2026-10-11-server-test-workspace.md) | 服务器测试工作区部署 |
| [2026-10-11-server-mca-trial.md](2026-10-11-server-mca-trial.md) | 服务器 X60 调度试跑 |
| [2026-10-12-k1-model-v3.md](2026-10-12-k1-model-v3.md) | 性能模型 V3 |
| [2026-10-12-k1-model-v4.md](2026-10-12-k1-model-v4.md) | 模型诊断与加载消费 V4 |
| [2026-10-12-k1-model-v5.md](2026-10-12-k1-model-v5.md) | 混合指令范围模型 V5 |
| [2026-10-12-k1-model-v6.md](2026-10-12-k1-model-v6.md) | 对齐循环模型与便携基建 V6 |
| [2026-10-12-k1-model-v7.md](2026-10-12-k1-model-v7.md) | 混合 IME 误差检查 V7 |
| [2026-10-12-k1-cpu-state-model-r1.md](2026-10-12-k1-cpu-state-model-r1.md) | CPU 状态模型 R1 |
| [2026-10-12-k1-cpu-state-model-r2.md](2026-10-12-k1-cpu-state-model-r2.md) | CPU 状态模型 R2 |
| [2026-10-12-k1-cpu-state-model-r3.md](2026-10-12-k1-cpu-state-model-r3.md) | CPU 状态模型 R3 |
| [2026-10-12-k1-cpu-mechanism-probes-r4.md](2026-10-12-k1-cpu-mechanism-probes-r4.md) | CPU 机制探针 R4 |
| [2026-10-12-k1-cpu-write-model-r5.md](2026-10-12-k1-cpu-write-model-r5.md) | CPU 重复写入模型 R5 |
| [2026-10-12-k1-cpu-queue-model-r6.md](2026-10-12-k1-cpu-queue-model-r6.md) | CPU 等待队列模型 R6 |
| [2026-10-12-k1-cpu-model-research-r7.md](2026-10-12-k1-cpu-model-research-r7.md) | CPU 建模方法与现成模型 R7 |
| [2026-10-12-k1-cpu-completion-model-r8.md](2026-10-12-k1-cpu-completion-model-r8.md) | CPU 结果完成顺序 R8 |
| [2026-10-12-k1-fragment-evaluator-r1.md](2026-10-12-k1-fragment-evaluator-r1.md) | 优化片段比较入口 R1 |
| [2026-10-12-k1-fragment-source-r2.md](2026-10-12-k1-fragment-source-r2.md) | 真实优化片段接入 R2 |
| [2026-10-12-k1-fragment-call-r3.md](2026-10-12-k1-fragment-call-r3.md) | 优化片段完整调用 R3 |
| [2026-10-13-k1-fragment-timing-r4.md](2026-10-13-k1-fragment-timing-r4.md) | 完整调用有限时序 R4 |
| [2026-10-13-k1-fragment-hardening.md](2026-10-13-k1-fragment-hardening.md) | 片段工具核验问题修复 |
| [2026-10-13-k1-fragment-review.md](2026-10-13-k1-fragment-review.md) | 片段评估工具检查 |
| [2026-10-12-k1-operator-data.md](2026-10-12-k1-operator-data.md) | 首批真实算子训练数据 |
| [2026-10-12-k1-operator-data-r2.md](2026-10-12-k1-operator-data-r2.md) | 第二轮算子训练数据 |
| [2026-10-12-k1-operator-model-v1.md](2026-10-12-k1-operator-model-v1.md) | 固定算子的形状模型 V1 |
| [2026-10-12-k1-connection-interruption.md](2026-10-12-k1-connection-interruption.md) | K1 连接中断与恢复 |

## 推测解码与 MTP

| 报告 | 主题 |
| --- | --- |
| [2026-09-24-spec-sweep.md](2026-09-24-spec-sweep.md) | 推测参数扫描 |
| [2026-09-24-cpu-sampling.md](2026-09-24-cpu-sampling.md) | CPU 侧 MTP 草稿采样 |
| [2026-09-24-mapped-cpu-sampling.md](2026-09-24-mapped-cpu-sampling.md) | 映射 32k 草稿头与 CPU 采样 |
| [2026-09-24-lowacc.md](2026-09-24-lowacc.md) | 低接受率按请求回退 |
| [2026-09-24-ngram.md](2026-09-24-ngram.md) | n-gram 优先与 MTP 回退 |

## 过程、审计与调研

| 报告 | 主题 |
| --- | --- |
| [2026-09-21-final.md](2026-09-21-final.md) | 早期短输入基线 |
| [2026-09-24-research-next.md](2026-09-24-research-next.md) | 研究与后续测量扫描 |
| [2026-09-25-lifecycle.md](2026-09-25-lifecycle.md) | 2B／4B 推理生命周期 |
| [2026-09-27-completed-gates.md](2026-09-27-completed-gates.md) | 已完成的 2B／4B 门槛 |
| [2026-09-27-next-steps-and-measures.md](2026-09-27-next-steps-and-measures.md) | 原始要求与工作计划 |
| [2026-09-27-resumed-measures.md](2026-09-27-resumed-measures.md) | 恢复的板端测量矩阵 |
| [2026-09-28-local-verification.md](2026-09-28-local-verification.md) | 历史矩阵复算与区间修正 |
| [2026-09-28-long-prefill-research.md](2026-09-28-long-prefill-research.md) | 长上下文预填充调研 |
| [2026-09-30-code-optimization-audit.md](2026-09-30-code-optimization-audit.md) | 剩余优化机会审计 |
| [2026-09-30-pr1-review.md](2026-09-30-pr1-review.md) | GitHub PR #1 复查 |
| [2026-10-03-validation-practice.md](2026-10-03-validation-practice.md) | 长上下文与 MTP 验证优先级 |
| [2026-10-03-staged-validation-results.md](2026-10-03-staged-validation-results.md) | 分阶段验证结果 |
| [2026-10-09-prior-task-judgment-audit.md](2026-10-09-prior-task-judgment-audit.md) | 先前任务判定复查 |
| [2026-10-09-python-monitor-segfault-investigation.md](2026-10-09-python-monitor-segfault-investigation.md) | Python 监控段错误调查 |
| [2026-10-09-python-monitor-debug-capture.md](2026-10-09-python-monitor-debug-capture.md) | Python 监控增强调试 |
| [2026-10-11-project-progress.md](2026-10-11-project-progress.md) | 立项至 10 月 11 日进展 |
| [2026-10-11-original-current-comparison.md](2026-10-11-original-current-comparison.md) | 原版与当前版数据对照 |

## 报告包与索引

| 文件 | 用途 |
| --- | --- |
| [README.md](README.md) | 按日期的报告索引 |
| [HISTORY.md](HISTORY.md) | 历史材料的适用范围 |
| [RESULTS.md](RESULTS.md) | 基线、优化版与候选结果索引 |
| [RESULTS-LEDGER.md](RESULTS-LEDGER.md) | 结果账本 |
| [WORK-LEDGER.md](WORK-LEDGER.md) | 项目工作总账 |
| [SUBMISSION-ZH.md](SUBMISSION-ZH.md) | 中文技术报告 |
| [SUBMISSION-REPORT.md](SUBMISSION-REPORT.md) | 英文技术报告 |
| [SUBMISSION-EVIDENCE.md](SUBMISSION-EVIDENCE.md) | 证据附录 |
| [REPORT-BUILD.md](REPORT-BUILD.md) | 报告导出说明 |

## 适用范围

本页是 `reports/` 的索引，报告文件的位置和名称与本次核对时一致。
本次索引覆盖 `reports/` 下全部日期报告，配置为 112 份日期报告按主题归类，样本为逐文件对照。
新增报告必须同时加入本页主题和[按日期索引](README.md)。
