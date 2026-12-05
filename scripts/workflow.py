"""Shared task body for Make, Windows and the container."""
from __future__ import annotations

from collections import Counter
from contextlib import closing
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))
os.environ["PYTHONPATH"] = str(ROOT / "src")


def execute(*args):
    subprocess.run([sys.executable, "-m", *map(str, args)], check=True)


def demo():
    from voxguard.cli import audit_file
    from voxguard.evaluation.scenarios import generate_calls
    from voxguard.persistence.store import Store, demo_database
    from voxguard.policies.rules import load_policy
    from voxguard.semantic.model import detect

    started = time.perf_counter()
    policy = load_policy()
    output = ROOT / "artifacts"
    output.mkdir(exist_ok=True)
    cases = list(generate_calls(24, seed=17))
    with tempfile.TemporaryDirectory() as directory:
        sample = Path(directory) / "calls.jsonl"
        sample.write_text("".join(json.dumps(event)+"\n" for case in cases for event in case.events),encoding="utf-8")
        with closing(Store(Path(directory)/"sample.sqlite", policy, detect)) as db:
            audit_started = time.perf_counter()
            audited = audit_file(db, sample, output/"sample-audit.jsonl", trusted=True)
            audit_seconds = time.perf_counter()-audit_started
    with closing(Store(demo_database(output, policy), policy, detect)) as console:
        for case in cases:
            console.ingest(case.events, trusted=True)
    reports = [json.loads(line) for line in (output/"sample-audit.jsonl").read_text(encoding="utf-8").splitlines()]
    if not reports or any(r["decision"] not in {"PASS","REVIEW","FAIL"} for r in reports):
        raise RuntimeError("Invalid audit result.")
    execute("pytest", "-q", "tests/unit/test_engine.py", "tests/integration/test_api.py")
    setup = float(os.environ.get("VOXGUARD_SETUP_SECONDS", "0"))
    seconds = setup + time.perf_counter()-started
    summary = {**audited, "seed":17, "policy_version":policy.version, "audit_seconds":round(audit_seconds,4),
               "calls_per_second":round(len(reports)/audit_seconds,2),
               "events_per_second":round(audited["input_events"]/audit_seconds,2),
               "outcomes":dict(Counter(r["decision"] for r in reports)), "environment_setup_seconds":round(setup,4),
               "new_environment":os.environ.get("VOXGUARD_NEW_VENV","False")=="True", "setup_plus_workflow_seconds":round(seconds,3)}
    (output/"sample-summary.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(summary,indent=2))
    if seconds > 180:
        raise SystemExit("The measured sample exceeded 180 seconds.")


def main():
    task = sys.argv[1] if len(sys.argv)>1 else "run"
    if task == "run":
        demo()
    elif task == "lint":
        execute("ruff","check","src","scripts","tests")
    elif task in {"test","verify"}:
        execute("pytest","-q","--cov=voxguard","--cov-report=term-missing")
        if task == "verify":
            execute("ruff","check","src","scripts","tests")
            execute("voxguard.cli","validate-policy")
            text = (ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
            count = len(text.split())
            regex_count = len(re.findall(r"\b\w+\b", text))
            if count > 800 or regex_count > 800:
                sys.exit(f"SUBMISSION.md exceeds 800 words (split={count}, tokens={regex_count}).")
            print(f"Submission word count: split={count}, tokens={regex_count} (limit 800)")
    elif task in {"stress","benchmark"}:
        execute("voxguard.cli","benchmark",*(["--suite"] if task=="stress" else []))
    elif task == "serve":
        execute("voxguard.cli","serve")
    else:
        sys.exit("Choose run, test, verify, benchmark, stress, lint or serve.")


if __name__ == "__main__":
    main()
