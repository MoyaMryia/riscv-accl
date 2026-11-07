# 一键部署与重建

## 前提

目标设备为 SpaceMiT K1，系统为 Linux RISC-V 64 位用户空间。本节命令用到的 `runtime/`、`model-materials/` 与 `converter-source/` 路径位于 `code-and-scripts.zip`。部署前准备 Python 3、Bash、tmux、flock 与 `curl`，并准备 [依赖说明](DEPENDENCIES.md)中匹配的模型和运行库。生产构建的默认上下文为 12288、槽位为 1，两个模型共用四线程、批大小 32、微批大小 32、F16 缓存和直接解码，切换模型只需更改模型路径。

## 一键启动

在成果包根目录执行下列命令，模型路径必须为本机实际文件。

```sh
bash deploy.sh /absolute/path/to/model.gguf
```

入口自动建立独立 tmux 会话和日志目录，默认日志目录为 `$HOME/Projects/k1-final-release-runs/`，其中包含 `deployment.json`、`server.log`、`launch.json` 与会话退出后生成的 `exit-status`。入口拒绝覆盖已有日志目录或同名会话。依赖目录不同时使用下列命令，路径参数只定位依赖，不改变优化参数。

```sh
bash deploy.sh /absolute/path/to/model.gguf \
  --spert /absolute/path/to/spine-runtime.riscv64.0.6.2 \
  --tcm /absolute/path/to/spine-tcm \
  --session k1_committee_2b --port 8080
```

入口调用原 `runtime/package/start.py`，该启动器核对模型、二进制和运行库的 SHA-256，并清除继承的实验环境变量。入口不接收线程数、批大小、候选掩码或优化开关，模型身份以收据中的完整散列为准。

## 共用锁与服务检查

板端部署与测试都在 tmux 中持有项目共用锁，一键入口自动满足这一条件，锁文件为 `$HOME/Projects/riscv-accl-bench-2026-09-27/document-quality-suite.lock`。已有任务持锁时，新会话等待锁释放；补测任务运行期间不要重复启动本成果包。服务启动后查看入口输出的会话与日志路径，确认 `server.log` 中没有身份或加载错误，再执行本地健康检查。

```sh
curl --fail --silent --show-error http://127.0.0.1:8080/health
```

健康检查返回后即可发送请求，查看会话时使用入口输出的实际会话名称。

```sh
tmux attach -t k1_committee_2b
```

结束测试时只关闭本次创建的会话与服务器，避免同时运行两个模型服务；服务器退出后，持锁命令退出并释放锁。

## 只读命令预览

下列命令输出部署命令，不创建会话或启动模型，供上传前核对路径。

```sh
bash deploy.sh /absolute/path/to/model.gguf --describe
```

## 从源码重建

重建需要收据记录的 GCC 14、CMake、Ninja、SPERT 与 TCM 用户态库，编译器必须支持厂商 IME 内建函数。在 tmux 内执行下列命令，新构建目录必须不存在。

```sh
bash runtime/package/with-lock.sh \
  bash runtime/package/build.sh runtime/source rebuilt
```

`runtime/package/build.sh` 保持原 r3 的源码检查、编译选项与四任务构建上限，新构建单独保存收据与结果，默认一键部署始终使用随包的原生产构建。

## 内存峰值与记录

启动会话同时运行 `rss-watch.py`，每 5 秒记录 `llama-server` 的驻留内存与系统可用内存，运行目录内生成 `rss.jsonl` 与 `rss-summary.json`；没有采样时汇总记录 `samples=0`。该记录只观察运行状态，不改变启动流程与退出码。

16 GB 板的实测峰值驻留内存如下，输入为实际处理词元数，数据来自 2026-10-16 的容量扩展批次。2026-10-22 自然长上下文批次的整批峰值为 6175.301 MiB，全部请求的最低可用内存为 11.1 GiB。

| 模型 | 8192 | 16384 | 32768 |
| --- | ---: | ---: | ---: |
| 2B | 2471 MiB | 2569 MiB | 2767 MiB |
| 4B | 5342 MiB | 5601 MiB | 6118 MiB |

通用默认容量 12288 低于上表的两档长输入，启动前应保证可用内存高于对应峰值再加 2 GiB。测试控制器在驻留内存超过 12 GiB 或可用内存低于 1 GiB 时终止本次服务器，并保留失败记录。

## 容量扩展

普通入口只使用编译默认上下文 12288。16k／32k 性能报告使用同一二进制，并显式把上下文设为 20480 或 36864；该补测只扩大容量，默认值仍为 12288。复现容量扩展使用证据包中冻结的控制器与协议。
