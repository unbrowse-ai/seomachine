#!/usr/bin/env python3
"""Live E2E regression check for seomachine against local unbrowse-node (127.0.0.1:7788)."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "data_sources"))


def get_token():
    tok = (os.environ.get("UNBROWSE_AGENT_TOKEN") or "").strip()
    if tok:
        return tok
    if shutil.which("unbrowse-node"):
        p = subprocess.run(["unbrowse-node", "agent", "token"], text=True, capture_output=True)
        if p.returncode == 0 and p.stdout.strip():
            return p.stdout.strip()
    return ""


def main():
    tok = get_token()
    if not tok:
        print("FAIL: UNBROWSE_AGENT_TOKEN unavailable")
        sys.exit(1)
    os.environ.setdefault("UNBROWSE_NODE", "http://127.0.0.1:7788")
    os.environ["UNBROWSE_AGENT_TOKEN"] = tok

    from modules.unbrowse_client import UnbrowseSEO
    client = UnbrowseSEO()
    serp = client.get_serp_data("rust programming language", depth=10)
    organic = serp.get("organic_results") or []
    if len(organic) < 3:
        print(f"FAIL: expected >=3 organic results, got {len(organic)}: {serp}")
        sys.exit(1)
    rankings = client.get_rankings("rust-lang.org", ["rust programming language"])
    pos = rankings[0].get("position") if rankings else None
    if not pos:
        print(f"FAIL: expected rust-lang.org ranking position, got {rankings}")
        sys.exit(1)
    ideas = client.get_keyword_ideas("rust programming", limit=10)
    if len(ideas) < 2:
        print(f"FAIL: expected >=2 autocomplete keyword ideas, got {ideas}")
        sys.exit(1)
    print(
        f"PASS: seomachine live E2E verified (organic={len(organic)}, "
        f"rust-lang.org pos={pos}, keyword_ideas={len(ideas)}, source={serp.get('source')})"
    )


if __name__ == "__main__":
    main()
