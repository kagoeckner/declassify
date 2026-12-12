# Historical AWS and model-trial source

This directory preserves **13 original source files** from the cloud final's
early operator/model trial. They are copied byte for byte, with their relative
layout and file modes retained. [source_manifest.json](source_manifest.json)
records each original education-workspace path, byte count and SHA-256. This
README and that manifest are new preservation documentation, not original trial
artifacts.

For the supported application and deployment procedure, use
[`cloud/README.md`](../../README.md) and [`cloud/deploy/`](../../deploy/).
The files here are historical prototypes with operator-specific identities,
dated resource assumptions and their original path dependencies. They have not
been adapted into a portable current installer. The original
[`model_proof/README.txt`](model_proof/README.txt) also retains its historical
commands, measurements and then-pending acceptance statements.

## Preserved files and their effects

| Original relative path | Historical purpose and execution boundary |
| --- | --- |
| `aws` | Wrapper for a privately installed AWS CLI, isolated login/profile files and region settings. It passes through CLI arguments; it is not intrinsically read-only. No CLI installation or credential files are included. |
| `preflight/account_preflight.py` | Reads account, resource, eligibility and cost information, then writes a local report. The optional fallback uses explicitly dated public-price inputs, not current prices. |
| `prepare_trial.py` | Creates/reuses local SSH material and tagged key/security-group records, authorizes restricted SSH ingress and prepares an exact EC2 request. The instance request is a dry run, but key/network preparation has real side effects. |
| `bootstrap_host.sh` | Historical cloud-init: installs host packages/Docker and a two-hour systemd poweroff timer. Applying it would change a host; it is not the current availability configuration. |
| `run_guidance_evaluation.py` | Plans or executes a bounded evaluation on one pinned existing trial host. Its default plan is offline; `--run-approved` can start/stop that host, use SSH and make real model requests. The flag does not itself establish authorization. |
| `test_run_guidance_evaluation.py` | Offline/disposable fixture tests of the runner's scope, packaging, interruption and shutdown-result handling. Cloud/SSH calls are stubbed or forbidden. |
| `model_proof/bootstrap.py` | Network-enabled, allowlisted model download and immutable revision/manifest preparation inside a selected image. |
| `model_proof/server.py` | Verifies installed vLLM options/cache settings and reads a private API-key file before serving. |
| `model_proof/probe.py` | Makes a bounded real request to the validated private trial-model endpoint and writes measurements. A successful HTTP response still requires factual review. |
| `model_proof/start.sh` | Historical model-image/bootstrap/start/stop/status helper with its own container/network/state names. Bootstrap resolves a tag and model revision; it can download artifacts. |
| `model_proof/README.txt` | Original trial procedure and its dated result/compatibility limits, preserved unchanged. |
| `iam/cloud-final-ec2-policy.json` | Historical IAM policy source, including resource-management permissions. It is not an instruction to apply the policy to a current account. |
| `iam/cloud-final-ec2-policy.draft.json` | Earlier policy draft, retained separately rather than silently replaced by the later policy. |

## Original layout and assumptions

These scripts were written for this layout:

```text
final_project/
├── .local/                  # private CLI/login/SSH/preflight/trial state; omitted
├── cloud_app/               # application checkout used by the historical runner
└── session_1/
    ├── aws
    ├── bootstrap_host.sh
    ├── preflight/account_preflight.py
    ├── prepare_trial.py
    ├── run_guidance_evaluation.py
    ├── test_run_guidance_evaluation.py
    ├── model_proof/         # five preserved helper/documentation files
    └── iam/                 # two preserved policy sources
```

The new preservation directory is named `early_trials`, not `session_1`.
Source-derived `ROOT` paths were intentionally left unchanged:

- The wrapper looks one level above its directory for `.local/bin/aws` and
  isolated `.local/aws/` state. The preflight helper finds that sibling wrapper
  and writes a report beneath the original parent's private `.local/preflight/`.
- The trial preparation and evaluation runner refer to `session_1/aws` beneath
  their derived root. They also expect omitted `.local` discovery, connection,
  trusted-host and key files. Account/ARN and instance pins remain historical.
- The evaluation runner expects the old sibling `cloud_app/` source layout,
  including an allowlisted application package and `deploy/model_proof/` helpers.
  Those assumptions do not become correct merely by running it from this archive.
- Model helpers expect the original container mounts `/artifacts`, `/model` and
  `/run/secrets/vllm-api-key`, host state `/var/lib/cloud-final-model-proof` and
  deployed helpers under `/opt/cloud-final-proof`. The original README's relative
  lecture/evidence references point outside this preserved source set and are
  historical references, not newly published captures.

The four model-proof code files match the existing current helper copies by
SHA-256; the original trial README differs. Both source locations are retained
to preserve their roles and lineage. No original code was edited to make the
new archive location execute as a current deployment.

## Focused offline test

After inspecting the entire test module, the preserved runner test was executed
from this directory using the original application's installed Python
environment, with bytecode writes disabled:

```sh
python -B -m unittest -v test_run_guidance_evaluation.py
```

**Nine tests passed** on December 12, 2026. They use temporary directories and
stubbed/forbidden cloud and SSH operations; no AWS, model, Git or network call
was made. This is a separate historical-helper check, not a deployment run or an
addition to the recorded 1,344 current-application tests. Current pytest settings
collect `tests/`, so this historical test is run explicitly.

No `.local` state, credentials, login/token caches, SSH keys, status/handoff files,
trial captures, runtime data, model weights, images or assignment PDF were copied.
Pattern inspection found no embedded AWS access-key identifier, private-key block
or static assigned AWS credential in the selected sources. This is a bounded
source check, not a guarantee of secret absence or a publication approval.
