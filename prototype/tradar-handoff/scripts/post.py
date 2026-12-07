"""Send files to a local engine's POST /import/sbom the way the app's Import screen does."""
import base64, json, sys, urllib.request, urllib.error, yaml

port, label, sbom_path, scan_path, platform = sys.argv[1:6]

def part(path):
    name = path.rsplit("/", 1)[-1]
    return {"name": name, "base64": base64.b64encode(open(path, "rb").read()).decode()}

body = {"sbom": part(sbom_path)}
if scan_path != "-":
    body["scan"] = part(scan_path)
if platform != "-":
    body["platform"] = platform
req = urllib.request.Request(f"http://127.0.0.1:{port}/import/sbom", data=json.dumps(body).encode(),
                             headers={"Content-Type": "application/json"}, method="POST")
print(f"\n######## {label}")
try:
    with urllib.request.urlopen(req, timeout=120) as resp:
        status, data = resp.status, json.loads(resp.read())
except urllib.error.HTTPError as err:
    status, data = err.code, json.loads(err.read() or b"{}")
print("HTTP", status)
if "error" in data:
    e = data["error"]
    print("refused:", e.get("code"), "|", e.get("message"))
    for n in e.get("notes") or []:
        print("  note:", n)
    sys.exit(0)
print("product:", data["product"], "| platform:", data["platform"], "| suggested name:", data["suggested_name"])
print("counts:", data["counts"])
print("warnings:", len(data["warnings"]))
for w in data["warnings"]:
    print("  -", w[:300])
doc = yaml.safe_load(data["model_text"])
statuses = {a.get("assertion_status") for a in doc.get("assertions", [])}
print("assertion statuses in the model:", statuses, "| reviews:", len(doc.get("reviews", []) or []))
rep = data["report_text"]
for head in ("## Written to", "## What the SBOM held", "## What the scan held", "## Left out, with counts"):
    i = rep.find(head)
    if i >= 0:
        j = rep.find("\n## ", i + 3)
        print(rep[i:j if j > 0 else None].strip()[:1500])
open(f"{sys.argv[6]}", "w").write(json.dumps(data, indent=1)) if len(sys.argv) > 6 else None
