#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IMAGE="${IMAGE:-omp-passive-demo:latest}"
CPUS="${CPUS:-4}"
STEPS="${STEPS:-200}"
MIRROR="${MIRROR:-cn}"

if [[ -z "${PIP_INDEX_URL:-}" ]]; then
  case "${MIRROR}" in
    cn)       PIP_INDEX_URL="https://mirrors.nju.edu.cn/pytorch/whl/cpu" ;;
    official) PIP_INDEX_URL="https://download.pytorch.org/whl/cpu" ;;
    *)
      echo "Unsupported MIRROR=${MIRROR} (expected: cn or official)" >&2
      exit 1
      ;;
  esac
fi

echo "Building ${IMAGE} (mirror=${MIRROR}, index=${PIP_INDEX_URL})..."
docker build -q --build-arg "PIP_INDEX_URL=${PIP_INDEX_URL}" -t "${IMAGE}" "${SCRIPT_DIR}" >/dev/null

echo "--- Default (OMP_WAIT_POLICY unset, --cpus=${CPUS}) ---"
docker run --rm --cpus="${CPUS}" -e STEPS="${STEPS}" "${IMAGE}"

echo "--- Optimized (OMP_WAIT_POLICY=PASSIVE, --cpus=${CPUS}) ---"
docker run --rm --cpus="${CPUS}" -e STEPS="${STEPS}" -e OMP_WAIT_POLICY=PASSIVE "${IMAGE}"
