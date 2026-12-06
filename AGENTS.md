# Repository Guidelines (`ai-infra-demos`)

本文件定义本仓库新增与维护案例的工程规范。仓库面向读者的原则与目录索引见 [README.md](./README.md#设计原则)（同一事实不在此重复展开）。

## 目录结构约定

每篇文章对应一个两位编号的子目录（如 `01-omp-wait-policy-passive/`），常规包含：

- `benchmark.py`（或对应主脚本）：尽量精简可读、固定随机种子、包含预热与结果一致性校验（如 `sha256`）。
- `requirements.txt`：锁定精确依赖版本，供 Docker 构建与本机复现共用。
- `Dockerfile`：极简、无业务依赖。
- `run.sh`：一键复现并输出清晰对照结果。
- `README.md`：原理解释、一键命令、实测数据、生产配置片段与适用边界。

## 默认运行环境与依赖管理

- **基础镜像**：Python 案例默认使用 `python:3.12-slim`。
- **PyTorch CPU 版本**：锁定近 1 年内发布、成熟稳定的版本（当前基线为 `torch==2.14.1`），避免不锁版本导致未来复现漂移。
- **依赖文件与安装器**：
  - 依赖统一写入 `requirements.txt`，在 `Dockerfile` 中先 `COPY requirements.txt` 再安装，以复用 Docker 层缓存并保持本机与容器依赖一致。
  - `Dockerfile` 直接使用基础镜像内置的 `pip install --no-cache-dir -r requirements.txt`；**不要** `COPY --from=ghcr.io/astral-sh/uv`，避免国内读者拉取 `ghcr.io` 超时失败。

## 镜像源约定（兼顾国内与海外）

- **`Dockerfile` 默认官方源**：通过 `ARG PIP_INDEX_URL` 暴露构建参数，默认值保持官方源（普通 PyPI 用 `https://pypi.org/simple`，PyTorch CPU wheel 用 `https://download.pytorch.org/whl/cpu`），保证海外用户直接 `docker build` 与 CI 稳定。
- **`run.sh` 默认国内源**：`MIRROR` 默认为 `cn`，支持 `MIRROR=official` 切回官方源或通过 `PIP_INDEX_URL` 自定义覆盖。
- **区分普通 PyPI 与 PyTorch CPU 源**：
  - 普通 Python 依赖使用清华源：`https://pypi.tuna.tsinghua.edu.cn/simple`。
  - PyTorch CPU-only wheel 必须使用同步了 `pytorch/whl/cpu` 的镜像（当前默认南京大学镜像 `https://mirrors.nju.edu.cn/pytorch/whl/cpu`），不要将 CPU 版 `torch` 指向清华标准 `/simple`（否则会下载体积庞大的 CUDA 版本或解析失败）。
  - 若同一案例同时依赖 PyTorch CPU 与其它普通 PyPI 包，须在 `Dockerfile` 中分开安装或显式避免 `pip` 从标准 PyPI 误拉 CUDA 版 `torch`。

## 验证与脱敏底线

- 新增或修改 case 后，须在真实目标环境（尤其是 Linux Docker `--cpus=...`）至少连续验证可重复性，并确认优化前后输出校验一致。
- 严格遵守脱敏要求：严禁出现公司名、内部镜像仓库/Git 地址、内部服务名或真实业务样本。
- 文章/脚本草稿统一放在仓库根 `local/` 目录（已加入 `.gitignore`，不进入公开 Git 提交）。
