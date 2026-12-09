#!/usr/bin/env python3
"""Reconcile Maven project evidence and render a dependency snapshot locally."""

import argparse
from collections import Counter
from datetime import datetime, timezone
from graphlib import TopologicalSorter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "Patrick1986Git/enterprise-shop"
REPOSITORY_ID = 1124180177
MASTER = "refs/heads/master"
WORKFLOW = ".github/workflows/maven-dependency-snapshot.yml"
MANIFEST = "pom.xml"
TREE = "maven-tree.txt"
LIST = "maven-list.txt"
SNAPSHOT = "snapshot.json"
PROVENANCE = "provenance.json"
EVIDENCE_FILES = (TREE, LIST, SNAPSHOT)
MAX_FILE_BYTES = 512 * 1024

DETECTOR = {"name": "enterprise-shop-maven", "version": "1.0.0", "url": f"https://github.com/{REPOSITORY}"}
CORRELATOR = "enterprise-shop-maven-pom"
SCOPES = {"compile": "runtime", "runtime": "runtime", "provided": "development", "test": "development"}
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
PART = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
JAR = re.compile(rf"({PART}):({PART}):jar:({PART})")
BRANCH = re.compile(r"((?:\|  |   )*)(\+- |\\- )(.+)")
LIST_ROW = re.compile(r" *(\S+)(?: -- module [\w.$]+(?: \[auto\]| \(auto\))?)?")
TREE_NOTE = re.compile(r"(?:version managed from|scope managed from|scope not updated to|"
                       r"scope updated from|version selected from constraint) [^;]+|optional")
PR_REF = re.compile(r"refs/pull/([1-9][0-9]*)/head")
SOURCE_FIELDS = {"repository", "repository_id", "head_repository_id", "sha", "ref", "event",
                 "run_id", "run_attempt", "workflow_ref", "workflow_sha"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def positive_int(value):
    return type(value) is int and value > 0


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def digest(contents):
    return hashlib.sha256(contents).hexdigest()


def json_bytes(value):
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def unique_fields(pairs):
    fields = dict(pairs)
    require(len(fields) == len(pairs), "Duplicate JSON field")
    return fields


def read_json(contents):
    require(len(contents) <= MAX_FILE_BYTES, "Oversized JSON evidence")
    return json.loads(contents, object_pairs_hook=unique_fields)


def timestamp(value):
    require(matches(re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z"), value),
            "Expected an exact UTC timestamp")
    return datetime.fromisoformat(value)


def coordinate(value):
    jar, separator, scope = value.rpartition(":")
    artifact = JAR.fullmatch(jar)
    require(separator and artifact and scope in SCOPES,
            "Expected a resolved, unclassified JAR with a supported Maven scope")
    group, name, version = artifact.groups()
    return f"pkg:maven/{group}/{name}", version, scope


def resolved_list(contents):
    lines = contents.decode().strip().splitlines()
    require(lines and lines[0] == "The following files have been resolved:", "Invalid Maven dependency:list header")
    resolved = {}
    for line in lines[1:]:
        row = LIST_ROW.fullmatch(line)
        require(row, "Malformed Maven resolved dependency record")
        key, version, scope = coordinate(row[1])
        require(key not in resolved, f"Duplicate resolved dependency {key}")
        resolved[key] = (version, scope)
    require(resolved, "Maven resolved dependency list is empty")
    return resolved


def tree_record(value):
    omitted = value.startswith("(")
    row = re.fullmatch(r"\((\S+) - (.+)\)" if omitted else r"(\S+)(?: \((.+)\))?", value)
    require(row, "Malformed Maven dependency:tree record")
    notes = row[2].split("; ") if row[2] else []
    reasons = [note for note in notes if note.startswith("omitted for ")]
    require(len(reasons) == int(omitted) and all(TREE_NOTE.fullmatch(note) for note in notes if note not in reasons),
            "Unsupported Maven dependency:tree annotation")
    return coordinate(row[1]), reasons[0] if omitted else None


def resolved_graph(tree, listing):
    require(max(len(tree), len(listing)) <= MAX_FILE_BYTES, "Oversized Maven graph evidence")
    lines = tree.decode().splitlines()
    root = JAR.fullmatch(lines[0]) if lines else None
    require(root and root.groups()[:2] == ("com.company", "enterprise-shop"), "Wrong Maven project root")
    records, ancestors = [], []
    for line in lines[1:]:
        branch = BRANCH.fullmatch(line)
        require(branch, "Malformed Maven tree branch")
        depth = len(branch[1]) // 3
        require(depth <= len(ancestors), "Missing Maven tree parent")
        if depth < len(ancestors):
            require(ancestors[depth][0] and not any(item[0] for item in ancestors[depth + 1:]),
                    "Truncated or contradictory Maven tree siblings")
            del ancestors[depth:]
        require(branch[1] == "".join("|  " if more else "   " for more, _, _ in ancestors),
                "Contradictory Maven tree indentation")
        record, reason = tree_record(branch[3])
        parent = ancestors[-1][1] if ancestors else None
        require(not ancestors or ancestors[-1][2] is None, "Omitted Maven node has children")
        records.append((parent, record, reason))
        ancestors.append((branch[2] == "+- ", record[0], reason))
    require(records and not any(item[0] for item in ancestors), "Empty or truncated Maven dependency tree")

    selected, direct, edges = {}, set(), {}
    for parent, (key, version, scope), reason in records:
        if reason is None:
            require(key not in selected, f"Duplicate selected Maven dependency {key}")
            selected[key] = (version, scope)
        if parent is None:
            require(reason is None, "Direct Maven dependency was omitted")
            direct.add(key)
        else:
            children = edges.setdefault(parent, set())
            require(key not in children and key != parent, f"Duplicate or self-referential Maven edge for {parent}")
            children.add(key)

    require(selected == resolved_list(listing), "Maven tree and resolved list disagree on identities or scopes")
    for _, (key, version, _), reason in records:
        require(key in selected, f"Maven tree references an unresolved dependency {key}")
        winner = selected[key][0]
        if reason is not None:
            require(reason == ("omitted for duplicate" if version == winner else f"omitted for conflict with {winner}"),
                    f"Maven omission disagrees with the resolved version of {key}")

    # GitHub represents edges between identities, with one node per PURL in this manifest.
    TopologicalSorter(edges).prepare()

    urls = {key: f"{key}@{version}" for key, (version, _) in selected.items()}
    return {urls[key]: {
        "package_url": urls[key],
        "relationship": "direct" if key in direct else "indirect",
        "scope": SCOPES[scope],
        "metadata": {"maven_scope": scope},
        "dependencies": sorted(urls[child] for child in edges.get(key, ())),
    } for key, (_, scope) in sorted(selected.items())}


def validate_source(source):
    require(isinstance(source, dict) and source.keys() == SOURCE_FIELDS, "Missing or malformed checkout provenance")
    require(source["repository"] == REPOSITORY and positive_int(source["repository_id"])
            and source["repository_id"] == REPOSITORY_ID
            and positive_int(source["head_repository_id"]) and matches(SHA, source["sha"]),
            "Wrong repository or checkout SHA")
    event, ref = source["event"], source["ref"]
    if event == "local":
        require(isinstance(ref, str) and ref.startswith("refs/heads/")
                and all(source[key] is None for key in ("run_id", "run_attempt", "workflow_ref", "workflow_sha")),
                "Malformed local checkout provenance")
        return
    require(positive_int(source["run_id"]) and positive_int(source["run_attempt"])
            and matches(SHA, source["workflow_sha"]), "Missing workflow run or attempt provenance")
    pr_ref = PR_REF.fullmatch(ref) if isinstance(ref, str) else None
    if event == "pull_request" and pr_ref:
        workflow_ref = f"refs/pull/{pr_ref[1]}/merge"
    else:
        require(event == "push" and ref == MASTER and source["sha"] == source["workflow_sha"]
                and source["head_repository_id"] == REPOSITORY_ID, "Unauthorized workflow event or Git ref")
        workflow_ref = MASTER
    require(source["workflow_ref"] == f"{REPOSITORY}/{WORKFLOW}@{workflow_ref}", "Wrong producer workflow ref")


def render_snapshot(tree, listing, source, scanned):
    validate_source(source)
    timestamp(scanned)
    run, attempt = source["run_id"], source["run_attempt"]
    job = {"correlator": CORRELATOR, "id": f"{run}.{attempt}" if run else f"local-{source['sha']}"}
    if run:
        job["html_url"] = f"https://github.com/{REPOSITORY}/actions/runs/{run}/attempts/{attempt}"
    return {
        "version": 0, "sha": source["sha"], "ref": source["ref"],
        "detector": DETECTOR, "job": job, "scanned": scanned,
        "manifests": {MANIFEST: {"name": MANIFEST, "file": {"source_location": MANIFEST},
                                 "resolved": resolved_graph(tree, listing)}},
    }


def bundle_receipt(files, source, manifest_digest, scanned):
    return {
        "version": 1, "source": source, "manifest_sha256": manifest_digest, "scanned": scanned,
        "files_sha256": {name: digest(files[name]) for name in EVIDENCE_FILES},
    }


def validate_bundle(files):
    require(files.keys() == set(EVIDENCE_FILES) | {PROVENANCE}
            and all(len(value) <= MAX_FILE_BYTES for value in files.values()),
            "Missing, unexpected, or oversized snapshot evidence")
    receipt = read_json(files[PROVENANCE])
    require(isinstance(receipt, dict) and
            receipt.keys() == {"version", "source", "manifest_sha256", "scanned", "files_sha256"}
            and type(receipt["version"]) is int and receipt["version"] == 1
            and matches(DIGEST, receipt["manifest_sha256"]), "Invalid snapshot provenance receipt")
    require(receipt == bundle_receipt(files, receipt["source"], receipt["manifest_sha256"], receipt["scanned"]),
            "Snapshot evidence digest mismatch")
    expected = render_snapshot(files[TREE], files[LIST], receipt["source"], receipt["scanned"])
    require(files[SNAPSHOT] == json_bytes(expected), "Snapshot schema or contents disagree with Maven evidence")
    return receipt


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()


def checkout_source(env):
    require(git("status", "--porcelain", "--untracked-files=normal") == "",
            "Dependency evidence requires a clean checkout")
    require(git("remote", "get-url", "origin").removesuffix(".git") == f"https://github.com/{REPOSITORY}",
            "Wrong dependency evidence origin")
    require(git("ls-files", "--", MANIFEST, ":(glob)**/pom.xml") == MANIFEST,
            "Only the reviewed single Maven manifest is supported")
    sha = git("rev-parse", "HEAD")
    if env.get("GITHUB_ACTIONS") == "true":
        require(env["EXPECTED_HEAD"] == sha, "Checked out the wrong workflow SHA")
        ref = env["GITHUB_REF"]
        if env["GITHUB_EVENT_NAME"] == "pull_request":
            require(matches(re.compile(r"refs/pull/[1-9][0-9]*/merge"), ref), "Invalid pull request workflow ref")
            ref = ref.removesuffix("/merge") + "/head"
        return {
            "repository": env["GITHUB_REPOSITORY"], "repository_id": int(env["GITHUB_REPOSITORY_ID"]),
            "head_repository_id": int(env["HEAD_REPOSITORY_ID"]), "sha": sha, "ref": ref,
            "event": env["GITHUB_EVENT_NAME"], "run_id": int(env["GITHUB_RUN_ID"]),
            "run_attempt": int(env["GITHUB_RUN_ATTEMPT"]), "workflow_ref": env["GITHUB_WORKFLOW_REF"],
            "workflow_sha": env["GITHUB_WORKFLOW_SHA"],
        }
    return {"repository": REPOSITORY, "repository_id": REPOSITORY_ID, "head_repository_id": REPOSITORY_ID,
            "sha": sha, "ref": git("symbolic-ref", "HEAD"), "event": "local",
            "run_id": None, "run_attempt": None, "workflow_ref": None, "workflow_sha": None}


def read_evidence(path):
    with path.open("rb") as file:
        contents = file.read(MAX_FILE_BYTES + 1)
    require(len(contents) <= MAX_FILE_BYTES, f"Oversized evidence file: {path.name}")
    return contents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="directory containing the fresh Maven tree and resolved list")
    args = parser.parse_args()
    try:
        source = checkout_source(os.environ)
        files = {name: read_evidence(args.directory / name) for name in (TREE, LIST)}
        scanned = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        snapshot = render_snapshot(files[TREE], files[LIST], source, scanned)
        files[SNAPSHOT] = json_bytes(snapshot)
        files[PROVENANCE] = json_bytes(bundle_receipt(files, source, digest((ROOT / MANIFEST).read_bytes()), scanned))
        for name in (SNAPSHOT, PROVENANCE):
            with (args.directory / name).open("xb") as file:
                file.write(files[name])
        resolved = snapshot["manifests"][MANIFEST]["resolved"]
        print(f"Maven dependency snapshot for {source['sha']}: {len(resolved)} identities, "
              f"{sum(len(node['dependencies']) for node in resolved.values())} edges")
        print("Relationships:", dict(sorted(Counter(node["relationship"] for node in resolved.values()).items())))
        print("Maven scopes:", dict(sorted(Counter(node["metadata"]["maven_scope"] for node in resolved.values()).items())))
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        print(f"Maven dependency snapshot rejected: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
