#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IMAGE="${IMAGE:-opencv-threads-demo:latest}"
CPUS="${CPUS:-4}"
MIRROR="${MIRROR:-cn}"

if [[ -z "${PIP_INDEX_URL:-}" ]]; then
  case "${MIRROR}" in
    cn)       PIP_INDEX_URL="https://pypi.tuna.tsinghua.edu.cn/simple" ;;
    official) PIP_INDEX_URL="https://pypi.org/simple" ;;
    *) echo "Unsupported MIRROR=${MIRROR} (expected: cn or official)" >&2; exit 1 ;;
  esac
fi

docker build --build-arg "PIP_INDEX_URL=${PIP_INDEX_URL}" -t "${IMAGE}" "${SCRIPT_DIR}" >&2
RUN_ARGS=(run --rm --memory=1g)
if [[ "${CPUS}" != "none" ]]; then
  RUN_ARGS+=(--cpus="${CPUS}")
fi
# --cpus sets a quota, not a cpuset: OpenCV may still see the host's CPU count.
docker "${RUN_ARGS[@]}" \
  -e REQUESTS="${REQUESTS:-512}" -e APP_THREADS="${APP_THREADS:-8}" "${IMAGE}" "$@"
