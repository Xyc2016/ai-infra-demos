# 01 - K8s 推理服务：加一个环境变量，CPU 立降

> 在 K8s 里跑 PyTorch / OpenMP 推理服务，加上 `OMP_WAIT_POLICY=PASSIVE`，即可消除 OpenMP 线程池的忙等空转——**直接砍掉大量“假 CPU 占用”**；如果 Pod 原本因为 `limits.cpu` 触发了严重 CFS 限流，还会顺带解除限流、让吞吐成倍回升。

## 为什么会这样？

1. **宿主机核多、容器限额小**：K8s 节点常见 32/40/64 核，PyTorch/OpenMP 默认按宿主机核数开几十个线程，而 Pod 的 `limits.cpu` 通常只有 2~10 核。
2. **OpenMP 默认忙等（spin-wait）**：每次 PyTorch CPU 预处理/算子结束后，工作线程不休眠而是原地自旋等待下一段并行任务。
3. **空转抢光配额 → 触发 CFS 限流**：当主线程在执行单线程逻辑（JSON 序列化、图片解码、Tokenizer 或等待 GPU 返回）时，空转线程瞬间烧光容器 CFS 配额，连真正干活的主线程一起被冻住。

## 一键复现（仅依赖 `torch==2.14.1`，无需 GPU / 模型下载）

[benchmark.py](./benchmark.py)（75 行，零 `time.sleep`）模拟推理 API 最常见的真实热路径：
`PyTorch CPU 归一化与矩阵投影（OpenMP）→ JSON 序列化响应（单线程 Python）→ SHA256 逐位校验`。

```bash
cd 01-omp-wait-policy-passive
./run.sh
```

`run.sh` 默认使用国内 PyTorch CPU 镜像源加速构建（`MIRROR=cn`，南京大学镜像）；如在海外或希望直连官方源：

```bash
MIRROR=official ./run.sh
```

也可按需调整容器限额或步数：

```bash
CPUS=2 STEPS=200 ./run.sh
```

> 本机无 Docker 快速体验：`OMP_WAIT_POLICY=ACTIVE uv run --with-requirements requirements.txt python benchmark.py` 对比 `OMP_WAIT_POLICY=PASSIVE uv run --with-requirements requirements.txt python benchmark.py`（Linux 下 PyTorch 未设置该变量即默认忙等；macOS ARM64 wheel 默认已为 PASSIVE，故需显式指定 `ACTIVE` 对照）。

## 实测结果（Linux x86_64 40 核宿主机，Docker `--cpus=4`，`torch==2.14.1+cpu`）

```text
--- Default (OMP_WAIT_POLICY unset, --cpus=4) ---
OMP_WAIT_POLICY=<unset> | threads=20 | wall=5.903s | cpu=23.665s (118.3 ms/req) | qps=33.9 | sha256=d0e5398e40ea
  -> CFS throttled: 59/59 periods (100.0%), 51530 ms
--- Optimized (OMP_WAIT_POLICY=PASSIVE, --cpus=4) ---
OMP_WAIT_POLICY=PASSIVE | threads=20 | wall=1.295s | cpu=4.620s (23.1 ms/req) | qps=154.4 | sha256=d0e5398e40ea
  -> CFS throttled: 0/13 periods (0.0%), 0 ms
```

| 指标 | 默认（未设置） | `OMP_WAIT_POLICY=PASSIVE` | 变化 |
|---|---:|---:|---:|
| 单请求 CPU 消耗 | 118.3 ms | 23.1 ms | **-80.5%** |
| CFS 限流周期 / 时长 | 100.0% / 51,530 ms | **0.0% / 0 ms** | **限流归零** |
| 总耗时 / 吞吐 | 5.903 s / 33.9 QPS | **1.295 s / 154.4 QPS** | **快 4.6×** |
| 输出 SHA256 | `d0e5398e40ea` | `d0e5398e40ea` | **逐位一致** |

## K8s 怎么加？

在 Deployment / StatefulSet 的容器环境变量里加一行即可（必须在进程导入 PyTorch / OpenMP 之前生效）：

```yaml
env:
  - name: OMP_WAIT_POLICY
    value: "PASSIVE"
```

## 适用边界

- **只管 OpenMP 线程**：管不到 OpenCV 内部线程池（`OPENCV_FOR_THREADS_NUM`）或框架自定义线程数（`OMP_NUM_THREADS` / `torch.set_num_threads`）。
- **不是“万能加速开关”**：最确定的收益是**省 CPU、解限流**；如果服务没触发限流，吞吐不会暴涨，但照样能省下大量 CPU 用来下调 request；独占物理核、极短微秒级纯 CPU 密集计算需上线前压测对照。
