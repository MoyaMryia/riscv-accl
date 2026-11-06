# 已采用路径逐项贡献

按[冻结协议](../../experiments/2026-11-06-ablation.md)在同一 r3 二进制上每次只关闭一条路径。

## 覆盖

| 臂 | 环境变量 | 模型 | 输入 |
| --- | --- | --- | ---: |
| `default` | 无 | 2B、4B | 8192 |
| `no-wide-rvv` | `SPINE_FA_WIDE_TILE=0` | 2B、4B | 8192 |
| `route-0` | `SPINE_K1_GEMM_ROUTE=0` | 2B、4B | 8192 |
| `no-b1r2` | `SPINE_K1_FA_GQA=0` | 2B、4B | 8192 |
| `no-c1` | `SPINE_K1_SSM_CONV=0` | 2B、4B | 8192 |

共 10 次请求，重试 0 次，输出固定 65 个词元。

## 本地测试

```sh
cd spacemit/bench/ablation/tools
python3 -m unittest test_ablation -v
```

## 板端启动

```sh
d=~/Projects/riscv-accl-bench-2026-09-27/k1-ablation-20261106-r1
mkdir -p "$d" && cp -a spacemit/bench/ablation/tools "$d"/
cp spacemit/experiments/2026-11-06-ablation.md "$d"/PROTOCOL.md
```

控制器核对 `tools/` 每个文件与 `PROTOCOL.md` 的散列，并把执行时的副本写入批次目录。
批次在 tmux 内取项目共用锁后运行。
