import json
from pathlib import Path
import urllib.request


key = Path("/run/secrets/vllm-api-key").read_text().strip()
request = urllib.request.Request("http://127.0.0.1:8000/v1/models", headers={"Authorization": "Bearer " + key})
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
with opener.open(request, timeout=5) as response:
    result = json.loads(response.read(65536))
if "Qwen/Qwen2.5-0.5B-Instruct" not in [item.get("id") for item in result.get("data", [])]:
    raise SystemExit(1)
