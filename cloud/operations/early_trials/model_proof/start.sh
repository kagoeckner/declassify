#!/usr/bin/env bash
# Run on the Ubuntu EC2 host with Docker installed. Bootstrap is the only
# operation permitted to fetch images/models; start uses pinned local artifacts.
set -euo pipefail
umask 077
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
STATE=/var/lib/cloud-final-model-proof
CONTAINER=cloud-final-model-proof
NETWORK=cloud-final-model-proof-internal
IMAGE_TAG=vllm/vllm-openai-cpu:latest-x86_64

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ ${EUID} == 0 ]] || die 'Use sudo; runtime state and the API key must be root-readable only.'
for executable in docker python3 timeout; do
  command -v "$executable" >/dev/null || die "Missing command: $executable"
done
docker info >/dev/null 2>&1 || die 'Docker daemon is unavailable.'

check_container() {
  [[ $(docker inspect -f '{{index .Config.Labels "cloud-final.component"}}' "$CONTAINER") == model-proof ]] || die 'Container name belongs to another workload.'
}

case ${1:-} in
  bootstrap)
    [[ $# == 1 ]] || die 'Usage: start.sh bootstrap|start|stop|status'
    [[ ! -e "$STATE/manifest.json" ]] || die 'Already bootstrapped; the existing digest/model revision remain pinned. Use start.'
    install -d -m 0700 "$STATE" "$STATE/evidence" "$STATE/model"
    timeout --foreground --kill-after=30 1200 docker pull "$IMAGE_TAG"
    IMAGE=$(docker image inspect -f '{{index .RepoDigests 0}}' "$IMAGE_TAG")
    [[ "$IMAGE" == vllm/vllm-openai-cpu@sha256:* ]] || die 'Unexpected image digest/repository.'
    # No server key is generated/mounted while bootstrap has internet access.
    timeout --foreground --kill-after=30 600 docker run --rm --pull=never --user 0:0 \
      --entrypoint python3 --mount "type=bind,src=$STATE,dst=/artifacts" \
      --mount "type=bind,src=$HERE,dst=/helper,readonly" \
      -e HF_HUB_DISABLE_TELEMETRY=1 -e DO_NOT_TRACK=1 \
      "$IMAGE" /helper/bootstrap.py "$IMAGE"
    printf 'Bootstrap complete. Pinned metadata: %s/manifest.json\n' "$STATE"
    ;;
  start)
    [[ $# == 1 ]] || die 'Usage: start.sh bootstrap|start|stop|status'
    [[ -f "$STATE/manifest.json" ]] || die 'Run bootstrap first.'
    # Validates local artifacts, actual version/flags, and secret-safe auth setup
    # inside the selected image before starting the HTTP listener.
    IMAGE=$(python3 - "$STATE/manifest.json" <<'PY'
import json, re, sys
value = json.load(open(sys.argv[1]))['image_digest']
if not re.fullmatch(r'vllm/vllm-openai-cpu@sha256:[0-9a-f]{64}', value):
    raise SystemExit('Invalid pinned image digest')
print(value)
PY
)
    docker image inspect "$IMAGE" >/dev/null || die 'Pinned image is absent; start will not download it.'
    timeout --foreground --kill-after=30 180 docker run --rm --pull=never --network none --user 0:0 \
      --entrypoint python3 --mount "type=bind,src=$STATE,dst=/artifacts,readonly" \
      --mount "type=bind,src=$HERE,dst=/helper,readonly" \
      -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1 \
      -e VLLM_NO_USAGE_STATS=1 -e DO_NOT_TRACK=1 \
      "$IMAGE" /helper/server.py --check
    python3 - "$STATE/api-key" <<'PY'
import os, secrets, stat, sys
path = sys.argv[1]
try:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077:
        raise SystemExit('Existing key must be a root-owned regular file with mode0600')
else:
    with os.fdopen(fd, 'w') as handle:
        handle.write(secrets.token_urlsafe(32) + '\n')
PY
    if docker container inspect "$CONTAINER" >/dev/null 2>&1; then
      check_container
      [[ $(docker inspect -f '{{.Config.Image}}' "$CONTAINER") == "$IMAGE" ]] || die 'Existing container uses another digest.'
      [[ $(docker inspect -f '{{.State.Running}}' "$CONTAINER") == true ]] || docker start "$CONTAINER" >/dev/null
      printf 'Existing pinned container is running. Run probe.py for readiness and evidence.\n'
      exit 0
    fi
    if docker network inspect "$NETWORK" >/dev/null 2>&1; then
      [[ $(docker network inspect -f '{{.Internal}}' "$NETWORK") == true ]] || die 'Named network is not internal.'
      [[ $(docker network inspect -f '{{index .Labels "cloud-final.component"}}' "$NETWORK") == model-proof ]] || die 'Named network belongs to another workload.'
    else
      docker network create --internal --label Project=CloudFinal \
        --label cloud-final.component=model-proof "$NETWORK" >/dev/null
    fi
    docker run --detach --pull=never --name "$CONTAINER" --user 0:0 \
      --label Project=CloudFinal --label cloud-final.component=model-proof \
      --network "$NETWORK" --publish 127.0.0.1:8000:8000 \
      --memory 6g --memory-swap 6g --cpus 2 --shm-size 2g \
      --cap-drop ALL --security-opt no-new-privileges:true \
      --log-opt max-size=5m --log-opt max-file=2 \
      --mount "type=bind,src=$STATE/model,dst=/model,readonly" \
      --mount "type=bind,src=$STATE/manifest.json,dst=/artifacts/manifest.json,readonly" \
      --mount "type=bind,src=$STATE/api-key,dst=/run/secrets/vllm-api-key,readonly" \
      --mount "type=bind,src=$HERE,dst=/helper,readonly" \
      -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1 \
      -e HF_HUB_DISABLE_TELEMETRY=1 -e VLLM_NO_USAGE_STATS=1 -e DO_NOT_TRACK=1 \
      -e VLLM_CPU_KVCACHE_SPACE=1 -e VLLM_CPU_OMP_THREADS_BIND=nobind \
      -e OMP_NUM_THREADS=1 -e VLLM_WORKER_MULTIPROC_METHOD=spawn \
      --entrypoint python3 "$IMAGE" /helper/server.py >/dev/null
    printf 'Container started; model readiness is not yet verified. Run probe.py.\n'
    ;;
  stop)
    [[ $# == 1 ]] || die 'Usage: start.sh bootstrap|start|stop|status'
    check_container
    docker stop --time 30 "$CONTAINER" >/dev/null
    printf 'Model container stopped. EC2/EBS resources are unaffected.\n'
    ;;
  status)
    [[ $# == 1 ]] || die 'Usage: start.sh bootstrap|start|stop|status'
    check_container
    docker inspect -f 'status={{.State.Status}} exit_code={{.State.ExitCode}} oom_killed={{.State.OOMKilled}}' "$CONTAINER"
    ;;
  *) die 'Usage: start.sh bootstrap|start|stop|status' ;;
esac
