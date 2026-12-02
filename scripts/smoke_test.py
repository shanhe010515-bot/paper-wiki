#!/usr/bin/env python3
"""10-second automated smoke test for Paper Wiki v3.0."""
import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8765"

CHECKS = [
    ("GET", "/", None),
    ("GET", "/healthz", None),
    ("GET", "/api/status", None),
    ("GET", "/api/saved", None),
    ("GET", "/api/feed/latest", None),
    ("POST", "/api/feed/jargon", {"term": "RLHF", "paper_title": "Test"}),
]

def main() -> int:
    failed = 0
    for method, path, payload in CHECKS:
        url = BASE + path
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                code = resp.getcode()
                body = resp.read(200).decode("utf-8", errors="ignore")
                ok = 200 <= code < 300 and len(body) > 0
                status = "PASS" if ok else "FAIL"
                print(f"[{status}] {method:4s} {path:20s} -> HTTP {code}")
                if not ok:
                    failed += 1
        except Exception as exc:
            print(f"[FAIL] {method:4s} {path:20s} -> {exc}")
            failed += 1
    if failed:
        print(f"\nSmoke test FAILED ({failed} errors).")
        return 1
    print("\nAll smoke tests PASSED!")
    return 0

if __name__ == "__main__":
    sys.exit(main())
