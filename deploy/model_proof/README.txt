HISTORICAL STANDALONE MODEL-PROOF HELPERS

These four source files are byte-identical copies of the helpers used for the
December 2, 2026 private CPU vLLM feasibility trial. They are included so the
cloud application repository contains the source behind its historical model
measurement. Source filenames and SHA-256 hashes are recorded in:

  ../../docs/model_trial_2026-12-02.json

That JSON contains an explicitly selected, sanitized request/response, artifact
pins, timing, hardware/memory observations and the historical stopped-state
summary. It excludes account/resource identifiers, IP addresses, credentials
and private runtime files. It is evidence of a host-side model probe, not an
application-to-model request, a Save/Retrieve demonstration, or a current AWS
state check. The source evidence is preserved unchanged in the education
workspace; the bundled JSON is a field-selected publication copy.

SOURCE ROLES

  bootstrap.py  Network-enabled, allowlisted image/model preparation helper.
  server.py     Checks pinned serving options and loads the private runtime key.
  start.sh      Historical bootstrap/start/stop/status container wrapper.
  probe.py      Host-side private-endpoint, authentication, timing/memory probe.

DEFAULTS ARE HISTORICAL

The unchanged `start.sh bootstrap` path defaults to the lecture's
HuggingFaceTB/SmolLM2-135M-Instruct model and resolves an image tag at bootstrap.
It is not the entry point for the planned full application deployment.
bootstrap.py also accepts the allowlisted Qwen model as its optional model
argument; that alternative was prepared during the original bounded trial.
The selected Qwen/Qwen2.5-0.5B-Instruct model, immutable revision and image digest
are recorded in the bundled evidence. The existing authorized host retained
those cached artifacts under /var/lib/cloud-final-model-proof at the historical
checkpoint. The selected runtime manifest, rather than a new bootstrap, controls
an offline restart. Current cache availability has not been checked here.

The default probe asks for a summary and permits 100 output tokens. The recorded
successful factual-question request was a separate bounded probe with a 40-token
ceiling. Its exact actual request and answer are in the bundled JSON. The later
application adapter uses its own focused question prompt and 64-token ceiling.
Do not describe the unchanged default probe as reproducing the factual request
byte-for-byte.

The historical model container uses an internal Docker network and required API
authentication. Its launcher requests a loopback publication, but Docker omitted
that mapping in the trial. The probe therefore resolves the validated container
endpoint on the internal bridge; it does not create a public model listener.
The runtime key is generated on the host and read from a root-owned file. Key
filenames and private directory paths in these sources are configuration, not
bundled key values. Never copy the runtime directory, key file or model cache
into this repository.

CURRENT PROJECT HANDOFF

Full application Compose configuration, web proxying (optionally HTTPS), persistent-volume setup
and the deployment/verification/shutdown runbook are still pending. These
archived helpers do not supply that complete deployment. Use the full application
deployment instructions when they are prepared. Do not run a duplicate model
trial, redownload cached models or restart cloud resources just because these
historical sources have been packaged.

Stopping a model container does not stop an EC2 host or remove retained-storage
charges. The included shutdown summary is the December 2 observation only.
Packaging these files performed no cloud operations, started no server, and
made no new deployment claim.
