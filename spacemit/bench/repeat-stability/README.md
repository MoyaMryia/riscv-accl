# 最终臂长输入重复批次

按[冻结协议](../../experiments/2026-11-05-repeat-stability.md)在 K1 板端补足每形状 3 次重复。
控制器只运行最终臂，不启动起点臂。
控制器源码在 `tools/`。其中 `harness.py` 的 `sha`、`digest`、`require`、`environment`、`stream` 与 2026-10-16 容量批次的 `tools/experiment.py` 逐字一致，`lifecycle.py` 为该批次副本。

## 覆盖

| 模型 | 8192 | 16384 | 32768 |
| --- | --- | --- | --- |
| 2B | 重复 1、2 | 重复 2 | 重复 1、2 |
| 4B | 重复 1、2 | 重复 2 | 重复 1、2 |

共 10 次调用，重试 0 次。
重复 0 与 16384 的重复 1 为已有记录，见协议。

## 本地测试

```sh
cd spacemit/bench/repeat-stability/tools
python3 -m unittest test_repeat -v
```

测试注入截断、超时、工作进程崩溃与断言失败四类错误。
测试核对后续独立请求仍执行，且批次门禁返回非零。

## 板端启动

板端批次目录需要下列文件，可由本目录与协议页生成：

```sh
d=~/Projects/riscv-accl-bench-2026-09-27/k1-stability-20261105-r1
mkdir -p "$d" && cp -a spacemit/bench/repeat-stability/tools "$d"/
cp spacemit/experiments/2026-11-05-repeat-stability.md "$d"/PROTOCOL.md
```

`repeat.py` 核对 `tools/` 的每个文件与 `PROTOCOL.md` 的散列，因此板端副本必须与启动时一致。
每个批次把执行时的 `tools/` 副本存入原始记录，报告引用该副本。
启动命令必须在 tmux 内执行，脚本持有项目共用锁。

```sh
tmux new -d -s k1_stability
tmux send-keys -t k1_stability 'cd ~/Projects/riscv-accl-bench-2026-09-27/k1-stability-20261105-r1 && bash with-lock.sh bash run.sh' Enter
```

冒烟预检使用独立目录与 `--smoke`，共 2 次 1024 词元请求。
正式批次不得与冒烟共用输出目录。

## 判定

10 次调用全部通过时批次退出码为 0。
任一请求失败时退出码为 1，失败目录保留，后续独立请求继续执行。
每个请求目录保存请求、启动、日志、属性、有效默认值、结果、内存样本与收据。
