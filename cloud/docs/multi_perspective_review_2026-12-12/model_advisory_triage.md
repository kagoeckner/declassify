# Private-model dependency review — December 12, 2026

**Known vulnerable packages remain installed.** The reviewed nonstreaming chat workflow is conditionally contained, not patched or certified vulnerability-free. [The Python report](model_python_advisories.json) covers 196 installed distributions and 202 OSV queries. It found 37 advisory records in filelock 4.2.10 (30), orjson 3.13.0 (four) and setuptools 78.1.1 (three), representing 36 issues after one alias duplication. [The machine-readable triage](model_advisory_triage.json) retains every ID, alias, range, reviewed category, basis and public source URL; redundant raw upstream payloads and local-log pointers were explicitly omitted.

## Actual request and response path

The app constructs a fixed private `/v1/chat/completions` request with `stream:false`. The user supplies message strings, not arbitrary endpoints, tools, pooling or render requests. The installed chat route explicitly constructs FastAPI JSONResponse for success and ErrorResponse. FastAPI re-exports Starlette's class, whose actual renderer uses standard-library `json.dumps`; request parsing and the app response parser use stdlib `json.loads`. Registered validation/HTTP/general/engine handlers, authentication and enabled scaling middleware use the same response class. Wrapper/decorator and hosting-bootstrap source were inspected too.

The generic vLLM `create_json_response` helper does call native orjson; traced callers are pooling/embedding/token-embedding and scale-out render, outside the selected chat branch. Batch/hf3fs paths also retain native code. Fixed keys, string input, token caps or downstream response limits would not remedy a reachable vulnerable encoder by themselves. Current stdlib-path proof must not be generalized to those optional endpoints or a compromised trusted application.

| Matched category | Current basis and residual |
|---|---|
| orjson decoder key collisions and released-memoryview read | No reviewed request/response decoder uses orjson; custom binary/decoder paths require review. |
| orjson compact encoder heap overflows | Selected chat success/error branches bypass native encoding; the vulnerable library remains importable for other helpers. |
| filelock Windows/SQLite/async/soft read-write APIs | Reviewed Linux consumers use ordinary FileLock/SoftFileLock; the affected additional APIs/platforms are unused. |
| filelock ordinary/local lock cases | FileLock is used. Observed cache/tmp/triton parents are UID/GID 10002, mode 0700, no symlinks. This does not protect against same-UID/model-process compromise or future shared paths. |
| setuptools packaging paths | No runtime sdist builds/dependency installation or macOS/Windows packaging in the Linux serving path; code is not repaired. Current vLLM requires old setuptools, so a blind upgrade is not claimed safe. |

## Source-bound preflight

[The checker](../../scripts/check_model_dependency_boundary.py) reads only installed metadata/source, approved environment values and directory/mount facts. [Its manifest](../../deploy/model-dependency-boundary-2026-12-12.json) pins 89 relevant source files and all 196 versions. It rejects serializer/import/launch drift, unexpected plugins, custom hosting hooks/default model.py, unsafe cache ownership/symlinks/mounts and mismatched operator Docker/model observations. It imports no vLLM/Torch, reads no key, performs no inference and changes no service. A pass still returns `known_vulnerable_packages_remain_installed:true`.

The host-scope JSON must come from actual Docker/image/network/weight observations, not copied expected values. The socket-free model process cannot make those external observations itself. [The dated live guard](model_boundary_live.json) passed; source review recorded 140 focused guard/adapter tests, whose raw logs remain local. Changed endpoints, packages/images, hooks/plugins, launch, cache/ownership, operator trust or network/mount assumptions require renewed review.

As of the dated query, orjson's upstream latest was 3.13.0 with no verified patched release; arbitrary downgrading was not accepted as a fix. A filelock upgrade was only metadata-assessed, not installed/runtime-tested. Any future image update must preserve/reverify the required model and state and rerun compatibility checks. Public references are retained per-record in the triage, including the [orjson disclosure](https://blog.trailofbits.com/2026/12/10/unpatched-critical-vulnerabilities-in-orjson/). This review does not scan all OS/image packages, certify model weights or authorize real sensitive-data use.
