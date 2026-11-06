# 长状态检查与官方产物加载

本目录有两个控制器，共用 `tools/server.py` 与 `tools/harness.py`。

| 控制器 | 协议 | 作用 |
| --- | --- | --- |
| `tools/long_state.py` | [长状态协议](../../experiments/2026-11-06-long-state.md) | 早访问码召回，单次与分块续写对照 |
| `tools/official_load.py` | [官方加载协议](../../experiments/2026-11-06-official-load.md) | 官方加工产物的 K1 加载与短回答 |

## 覆盖

长状态：2B 与 4B 各 1 次参考形状（2048），各 1 次单次与 1 次分块（8192、16384）。
分块形状在同一服务器上发 2 次请求：前一半冷写入，再复用前缀提交完整提示词。
共 13 次请求，重试 0 次。

官方加载：2B 与 4B 各 1 次短请求，共 2 次。

## 本地测试

```sh
cd spacemit/bench/long-state/tools
python3 -m unittest test_long_state -v
```

测试注入召回失败、复用过低与两种跑法答案不同三类错误。
测试核对后续独立请求仍执行，且批次门禁返回非零。

## 板端启动

板端批次目录需要 `PROTOCOL.md`、`PROTOCOL-OFFICIAL.md` 与本目录 `tools/` 的副本。

```sh
d=~/Projects/riscv-accl-bench-2026-09-27/k1-state-20261106-r1
mkdir -p "$d" && cp -a spacemit/bench/long-state/tools "$d"/
cp spacemit/experiments/2026-11-06-long-state.md "$d"/PROTOCOL.md
cp spacemit/experiments/2026-11-06-official-load.md "$d"/PROTOCOL-OFFICIAL.md
```

两个控制器都核对 `tools/` 的每个文件与所读协议的散列，板端副本必须与启动时一致。
每个批次同时把执行时的控制器副本写入批次目录。

## 判定

长状态批次 13 次请求全部通过、单次形状召回访问码、分块与单次词元完全相同时退出码为 0。
官方加载批次 2 次请求都答出 `Paris` 时退出码为 0。
任一失败时退出码为 1，失败目录保留，后续独立请求继续执行。
