FIRST CPU MODEL PROOF -- run on the authorized Ubuntu EC2 host

Prerequisites: Docker daemon, Python3, GNU timeout, internet access during
bootstrap only. These helpers do not create EC2/IAM/EBS/cloud resources.

Copy this whole directory to the host, then from that directory run:
  sudo bash start.sh bootstrap
  sudo bash start.sh start
  sudo python3 probe.py --wait-ready 600 --timeout 120
  sudo bash start.sh status
  sudo bash start.sh stop

Bootstrap resolves the lecture CPU image tag to a digest and the lecture model
to a Hugging Face commit. It downloads only the safetensors/tokenizer/config
files, not the repository's ONNX/training artifacts. Exact image/version/model
revision are recorded in /var/lib/cloud-final-model-proof/manifest.json.
Successful bootstrap refuses to resolve a new version on repeat invocation.

start.sh bootstrap defaults to the lecture model. The bootstrap helper also
accepts the one planned alternative, Qwen/Qwen2.5-0.5B-Instruct, as an optional
second argument after IMAGE_DIGEST. No arbitrary model IDs are accepted. The
December 2 trial bootstrapped that alternative directly inside the SAME pinned
CPU image, after stopping/archiving the original model state. Do not replace a
working manifest or download another model merely to restart cached artifacts.

Start makes no downloads. It checks the chosen image's real --help and installed
CPU cache/auth settings before launching. Actual compatibility remains untested
until those checks and the real request pass on EC2. A changed upstream image
that removes a required option fails clearly instead of silently dropping it.

Runtime: selected allowlisted model, float32, context1024, one concurrent
sequence; the lecture model uses1GiB KV cache and Qwen uses0.25GiB. For Qwen,
server.py supplies --kv-cache-memory-bytes 268435456 and removes the conflicting
legacy VLLM_CPU_KVCACHE_SPACE setting before serving/spawning. Actual quarter-GiB
cache admission was verified in the pinned vLLM image. The default probe permits
100 output tokens; the final factual-question check used40. The container has a6GiB
memory limit and no swap,2GiB shared-memory ceiling, one OpenMP inference
thread, and no added Linux capabilities. The internal Docker network has no
external route. The launcher requests a127.0.0.1:8000 publication, but Docker
may omit that mapping on an internal bridge. The host-side probe instead resolves
the container's private IPv4 and fixed port8000 after validating the expected
container/network labels, internal bridge, network ID, membership and IPAM subnet.
It creates no listener or external route and accepts no arbitrary endpoint.
Models are mounted
read-only and Hugging Face/Transformers offline flags are enabled. No AWS
credentials or instance-role permissions are needed by the model.

A random root-owned0600 API-key file stays under /var/lib/cloud-final-model-proof.
The launcher reads it inside the container into VLLM_API_KEY: it is absent from
Docker command arguments and configured Docker environment. Root/Docker access
can still read it and the server process environment; this is not a secret vault.
The image must support VLLM_API_KEY authentication. The probe verifies401 for
unauthenticated model discovery before sending the authenticated request.

JSON evidence records the actual private endpoint and validated network facts,
actual output, pinned artifacts, timing, cgroup memory
before/after and the container lifetime peak (including startup). It does not
claim that the lifetime peak was caused only by the request. Missing cgroup
measurements are marked unavailable. Every failed probe writes failure evidence
and returns nonzero. A successful API response still needs factual review.

Evidence: /var/lib/cloud-final-model-proof/evidence/*.json. Only these sanitized
JSON files and manifest.json are intended for the project evidence directory;
never copy the entire runtime directory or api-key into the repository.

If startup fails:
  sudo bash start.sh status
  sudo docker logs --tail 100 cloud-final-model-proof
Do not add privileged mode, enlarge hardware, change model, or expose the model
port automatically. Diagnose the exact failure first. Log output has not been
verified secret-free on an actual selected image; inspect/redact before sharing.

Stopping the container does not stop EC2 or remove EBS/IPv4 billing. Use the
separate approved cloud shutdown procedure. Models and pinned image remain for
offline restart; starting an already-created container retains its configuration.

References:
  ../../../week_12/transcription_support/lecture_slides.extracted.txt, pages4-8
  https://docs.vllm.ai/en/stable/getting_started/installation/cpu/
  https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct
  https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct/tree/main
  https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct
  https://docs.docker.com/reference/cli/docker/network/create/#network-internal-mode---internal

Actual December 2 results and shutdown evidence:
  ../evidence/model_trial_2026-12-02/REPORT.txt
Both models mostly echoed text for general summaries. Qwen answered one focused
factual question correctly; Kyle's task selection/acceptance remains pending.
Its observed cgroup lifetime peak reached the6GiB cap, including startup, with
no reported OOM. This bounded proof is not evidence of concurrent-load capacity.
