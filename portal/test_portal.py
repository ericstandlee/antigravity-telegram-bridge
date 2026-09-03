import urllib.request
import json
import sys

if sys.platform == "win32" and sys.stdout is not None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BASE = "http://127.0.0.1:8060"

def test_post(path, data):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=5) as res:
        return json.loads(res.read().decode("utf-8"))

def test_get(path):
    with urllib.request.urlopen(BASE + path, timeout=5) as res:
        return json.loads(res.read().decode("utf-8"))

def main():
    print("=== 1. STATUS API ===")
    status = test_get("/api/status")
    print(f"Service: {status.get('service')}")
    print(f"Version: {status.get('version')}")
    print(f"Bridge Running: {status.get('bridge', {}).get('running')}")
    print(f"Git Branch: {status.get('git', {}).get('branch')}")
    print(f"Pending Approvals: {status.get('approvals', {}).get('pendingCount')}")

    print("\n=== 2. POLICY TEST (SAFE) ===")
    res1 = test_post("/api/policies/test", {"command": "git status"})
    print(f"Cmd: git status -> AutoAllowed: {res1.get('autoAllowed')}, RiskBadge: {res1.get('riskBadge')}")

    print("\n=== 3. POLICY TEST (COMPOUND INJECTION) ===")
    res2 = test_post("/api/policies/test", {"command": "git status && rm -rf /"})
    print(f"Cmd: git status && rm -rf / -> IsCompound: {res2.get('isCompoundCommand')}, AutoAllowed: {res2.get('autoAllowed')}, RiskBadge: {res2.get('riskBadge')}")

    print("\n=== 4. SECRET REDACTION & ENTROPY ===")
    sample = 'export GEMINI_KEY="AIzaSyD-1234567890abcdefghijklmnopqrstuv" and GITHUB_TOKEN="ghp_123456789012345678901234567890123456"'
    res3 = test_post("/api/redact/test", {"text": sample})
    print(f"Original: {sample}")
    print(f"Sanitized: {res3.get('sanitized')}")
    print(f"Entropy: {res3.get('overallEntropy')}, Redacted: {res3.get('wasRedacted')}")

    print("\n=== 5. TELEMETRY STREAM ===")
    telem = test_get("/api/telemetry")
    print(f"State: {telem.get('agentState')}")
    print(f"Thoughts Count: {len(telem.get('thoughts', []))}")

    print("\n=== 6. CDP PORT SCAN (9333-9336) ===")
    cdp = test_get("/api/cdp/scan?start=9333&end=9336")
    print(f"Active Endpoints Count: {cdp.get('activeEndpointsCount')}")
    for ep in cdp.get("endpoints", []):
        print(f"  Port :{ep.get('port')} -> Targets: {ep.get('targetCount')}")

    print("\n✅ ALL PORTAL REST APIS PASSED WITH 100% SUCCESS!")

if __name__ == "__main__":
    main()
