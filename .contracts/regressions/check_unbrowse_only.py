#!/usr/bin/env python3
"""Standing regression check: seomachine uses Unbrowse exclusively (zero DataForSEO / Exa code or creds)."""
import os
import py_compile
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
errors = []

for bad in (
    "data_sources/modules/dataforseo.py",
    "data_sources/modules/exa_search.py",
    "test_dataforseo.py",
):
    if os.path.exists(os.path.join(ROOT, bad)):
        errors.append(f"Legacy file still exists: {bad}")

if not os.path.isfile(os.path.join(ROOT, "data_sources", "modules", "unbrowse_client.py")):
    errors.append("Missing data_sources/modules/unbrowse_client.py")
if not os.path.isfile(os.path.join(ROOT, "data_sources", "modules", "unbrowse", "client.py")):
    errors.append("Missing vendored official unbrowse SDK")

FORBIDDEN = re.compile(
    r"(api\.dataforseo\.com|DATAFORSEO_LOGIN|DATAFORSEO_PASSWORD|DATAFORSEO_BASE_URL|EXA_API_KEY|from exa_py|modules\.dataforseo|modules\.exa_search|from dataforseo import|from exa_search import|from \.dataforseo import|from \.exa_search import)",
    re.IGNORECASE,
)

for dp, dirnames, fns in os.walk(ROOT):
    dirnames[:] = [d for d in dirnames if d not in (".git", ".contracts", ".contract-runs", "__pycache__", ".venv", "unbrowse")]
    for fn in fns:
        if not fn.endswith((".py", ".example", ".txt")):
            continue
        fp = os.path.join(dp, fn)
        rel = os.path.relpath(fp, ROOT)
        txt = open(fp, encoding="utf-8", errors="replace").read()
        for m in FORBIDDEN.finditer(txt):
            line = txt.count("\n", 0, m.start()) + 1
            errors.append(f"Forbidden legacy ref '{m.group(0)}' at {rel}:{line}")

for dp, dirnames, fns in os.walk(ROOT):
    dirnames[:] = [d for d in dirnames if d not in (".git", ".contracts", ".contract-runs", "__pycache__", ".venv", "unbrowse")]
    for fn in fns:
        if fn.endswith(".py"):
            fp = os.path.join(dp, fn)
            try:
                py_compile.compile(fp, doraise=True)
            except py_compile.PyCompileError as exc:
                errors.append(f"Syntax error in {os.path.relpath(fp, ROOT)}: {exc}")

if not os.path.isfile(os.path.join(ROOT, ".github", "workflows", "main-source-guard.yml")):
    errors.append("Missing .github/workflows/main-source-guard.yml")
agents_md = os.path.join(ROOT, "AGENTS.md")
if not os.path.isfile(agents_md) or "Branching rules (mandatory)" not in open(agents_md, encoding="utf-8").read():
    errors.append("Missing mandatory branching rules in AGENTS.md")

if errors:
    print(f"FAIL: {len(errors)} violation(s):")
    for e in errors[:30]:
        print(f"  - {e}")
    sys.exit(1)

print("PASS: seomachine is strictly Unbrowse-only (0 DataForSEO/Exa modules or refs, vendored SDK present, syntax valid, governance present)")
