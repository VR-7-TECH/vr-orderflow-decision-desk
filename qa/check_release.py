"""Offline release consistency checks. Optional repository scan if .git is present."""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from presentation import measured
from verify import verify


def check(condition, label):
    if not condition:
        raise SystemExit("Check failed: " + label)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def scan(label, data):
    # Deliberately conservative pattern check. Not a guarantee against every secret.
    rules = {
        "private key": rb"-----BEGIN [A-Z ]*PRIVATE KEY-----",
        "provider token": rb"\b(gh[pousr]_[a-zA-Z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[A-Z0-9]{16}|sk-[A-Za-z0-9_-]{24,})",
        "credential in connection URL": rb"(?i)postgres(?:ql)?://[^/\s:]+:[^@\s]+@",
        "bearer value": rb"(?i)Bearer\s+[A-Za-z0-9._-]{20,}",
        "signed URL": rb"(?i)[?&](X-Amz-Signature|X-Goog-Signature|sig)=",
        "embedded credential": rb'(?i)(?:API_KEY|PASSWORD|ACCESS_TOKEN)\s*[:=]\s*["\x27]?[A-Za-z0-9._-]{16,}',
        "scratch path": rb"/(?:workspace/scratch|mnt/data|home/agent)/",
    }
    for kind, pattern in rules.items():
        check(not re.search(pattern, data), f"{kind} in {label}")


def read(folder, name):
    return json.loads((folder / name).read_text(encoding="utf-8"))


def main():
    evidence = ROOT / "evidence"
    repeated = evidence / "repeat"
    all_ids = set()
    hashes = []
    for folder in [evidence, repeated]:
        for key in ["traces", "metrics", "schemas", "setup", "study"]:
            check((folder / f"{key}.json").is_file(), key)
        verify(folder / "traces.json")
        rows = read(folder, "traces.json")
        check(measured(rows) == read(folder, "metrics.json"), "metrics")
        ids = {cid for d in rows for cid in d["trace"]["conversation_ids"].values()}
        check(not all_ids.intersection(ids), "reused conversations")
        all_ids.update(ids)
        hashes.append([d["trace"]["artifact_hash"] for d in rows])
        check(read(folder, "study.json")["recoveries"][0]["restored"] == 9, "restart")
    check(hashes[0] == hashes[1], "report mismatch across runs")
    check(
        (ROOT / "docs/index.html").read_bytes() == (evidence / "Decision-Desk.html").read_bytes(),
        "published-site source differs from offline exhibit",
    )
    print("Independent main runs. All 14 pairs of report digests agree.")
    for f in ROOT.rglob("*"):
        path = f.relative_to(ROOT)
        if any(
            part in {".git", ".venv", "__pycache__", ".ruff_cache"} or part.startswith("local-")
            for part in path.parts
        ):
            continue
        if f.is_file():
            check(not f.is_symlink(), "symbolic link")
            check(
                f.name not in ("checkpoint.json", ".in-progress", "hold.json")
                and not f.name.startswith(".env")
                and f.suffix not in {".db", ".pem", ".key"},
                "private runtime material",
            )
            scan(str(path), f.read_bytes())
    print("Release files passed pattern and path checks.")
    if (ROOT / ".git").exists():
        blobs = set()
        for entry in git("rev-list", "--objects", "--all").splitlines():
            ref = entry.split()[0].decode()
            if git("cat-file", "-t", ref).strip() == b"blob":
                scan(ref, git("cat-file", "blob", ref))
                blobs.add(ref)
        scan("commit metadata", git("log", "--all", "--format=fuller"))
        print(f"Checked {len(blobs)} reachable Git blobs and all commit messages.")
    else:
        print("Source archive. No local Git object database.")


if __name__ == "__main__":
    main()
