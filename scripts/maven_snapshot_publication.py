"""Publication qualification contract. This module has no live transport or entry point."""

from dataclasses import dataclass
from datetime import datetime, timezone
from io import BytesIO
import re
from zipfile import BadZipFile, ZipFile

from maven_dependency_snapshot import (
    EVIDENCE_FILES, MASTER, MAX_FILE_BYTES, PROVENANCE, REPOSITORY, REPOSITORY_ID, SHA, SNAPSHOT, WORKFLOW,
    digest, matches, positive_int, read_json, require, timestamp, validate_bundle,
)


REPOSITORY_API = f"https://api.github.com/repos/{REPOSITORY}"
API_URL = f"{REPOSITORY_API}/dependency-graph/snapshots"
API_VERSION = "2026-03-10"
ARCHIVE_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
MAX_ARCHIVE_BYTES = 2 * 1024 * 1024
MAX_RESPONSE_BYTES = 8192
POST_TIMEOUT_SECONDS = 15


@dataclass(frozen=True)
class Handoff:
    """Expected identity from the approved workflow, attempt job, and upload outputs."""

    workflow_id: int
    run_id: int
    run_attempt: int
    job_id: int
    sha: str
    artifact_id: int
    artifact_digest: str
    manifest_sha256: str


def has_fields(value, expected):
    return isinstance(value, dict) and all(type(value.get(key)) is type(item) and value[key] == item
                                           for key, item in expected.items())


def check_master(master, sha):
    require(has_fields(master, {"name": "master", "protected": True})
            and has_fields(master.get("commit"), {"sha": sha}),
            "Snapshot is stale or protected master could not be verified")


def archive_files(contents):
    names = set(EVIDENCE_FILES) | {PROVENANCE}
    try:
        with ZipFile(BytesIO(contents)) as archive:
            members = archive.infolist()
            require(len(members) == len(names) and {info.filename for info in members} == names
                    and all(not (info.flag_bits & 1) and 0 < info.file_size <= MAX_FILE_BYTES for info in members),
                    "Missing, duplicate, unexpected, encrypted, or oversized snapshot ZIP entry")
            return {info.filename: archive.read(info) for info in members}
    except (BadZipFile, EOFError, NotImplementedError, RuntimeError) as error:
        raise ValueError("Invalid snapshot ZIP") from error


def qualify(handoff, run, producer, artifact, contents, master, *, now=None):
    require(all(positive_int(number) for number in
                (handoff.workflow_id, handoff.run_id, handoff.run_attempt, handoff.job_id, handoff.artifact_id))
            and matches(SHA, handoff.sha) and matches(ARCHIVE_DIGEST, handoff.artifact_digest),
            "Missing authoritative producer handoff")
    check_master(master, handoff.sha)
    # The latest run and historical attempt share a run id and url. Their jobs_url values differ.
    jobs_url = f"{REPOSITORY_API}/actions/runs/{handoff.run_id}/jobs"
    require(has_fields(run, {"id": handoff.run_id, "run_attempt": handoff.run_attempt,
                             "workflow_id": handoff.workflow_id, "path": WORKFLOW, "jobs_url": jobs_url,
                             "event": "push", "head_sha": handoff.sha, "head_branch": "master"})
            and has_fields(run.get("repository"), {"id": REPOSITORY_ID, "full_name": REPOSITORY})
            and has_fields(run.get("head_repository"), {"id": REPOSITORY_ID, "full_name": REPOSITORY}),
            "Wrong or superseded protected-master producer run")
    require(has_fields(producer, {"id": handoff.job_id, "run_id": handoff.run_id,
                                  "run_attempt": handoff.run_attempt, "name": "collect",
                                  "head_sha": handoff.sha, "head_branch": "master",
                                  "status": "completed", "conclusion": "success"}),
            "No successful collector job in the authorized attempt")
    require(type(contents) is bytes and 0 < len(contents) <= MAX_ARCHIVE_BYTES, "Invalid snapshot ZIP size")
    require(has_fields(artifact, {"id": handoff.artifact_id, "expired": False,
                                  "name": f"maven-dependency-snapshot-attempt-{handoff.run_attempt}",
                                  "digest": handoff.artifact_digest, "size_in_bytes": len(contents)})
            and has_fields(artifact.get("workflow_run"),
                           {"id": handoff.run_id, "head_sha": handoff.sha, "head_branch": "master",
                            "repository_id": REPOSITORY_ID, "head_repository_id": REPOSITORY_ID}),
            "Snapshot artifact does not match the authorized producer handoff")
    created = timestamp(artifact.get("created_at"))
    expires = timestamp(artifact.get("expires_at"))
    checked_at = datetime.now(timezone.utc) if now is None else now
    require(created <= checked_at < expires, "Snapshot artifact is outside its validity window")
    require(digest(contents) == handoff.artifact_digest.removeprefix("sha256:"), "Snapshot ZIP SHA-256 mismatch")
    require(timestamp(producer.get("started_at")) <= created <= timestamp(producer.get("completed_at")),
            "Artifact creation does not belong to the successful attempt")
    files = archive_files(contents)
    receipt = validate_bundle(files)
    source = {"repository": REPOSITORY, "repository_id": REPOSITORY_ID, "head_repository_id": REPOSITORY_ID,
              "event": "push", "ref": MASTER, "sha": handoff.sha, "run_id": handoff.run_id,
              "run_attempt": handoff.run_attempt, "workflow_ref": f"{REPOSITORY}/{WORKFLOW}@{MASTER}",
              "workflow_sha": handoff.sha}
    require(receipt["source"] == source and receipt["manifest_sha256"] == handoff.manifest_sha256
            and timestamp(producer["started_at"]) <= timestamp(receipt["scanned"]) <= created,
            "Snapshot provenance does not match the trusted checkout or attempt")
    return files[SNAPSHOT]


def validate_response(url, status, content_type, body):
    require(url == API_URL, "Unexpected submission response URL. Check GitHub before retrying.")
    status_text = f"HTTP {status}" if type(status) is int and 100 <= status <= 599 else "invalid HTTP status"
    require(type(status) is int and status == 201,
            f"GitHub returned {status_text}. Check the submission outcome and service status before retrying.")
    require(isinstance(content_type, str) and content_type.partition(";")[0].strip().lower() in
            {"application/json", "application/vnd.github+json"} and type(body) is bytes
            and len(body) <= MAX_RESPONSE_BYTES, "Invalid submission response. Check GitHub before retrying.")
    try:
        response = read_json(body)
        timestamp(response["created_at"])
        require(positive_int(response["id"]) and isinstance(response["message"], str)
                and response["result"] in {"SUCCESS", "ACCEPTED", "INVALID"}, "Invalid submission response fields")
    except (KeyError, TypeError, ValueError, RecursionError) as error:
        raise ValueError("Malformed submission response. Check GitHub before retrying.") from error
    require(response["result"] == "SUCCESS",
            f"GitHub returned {response['result']} for snapshot {response['id']}. Inspect graph precedence and freshness.")
    return response["id"]


def qualify_submission(transport, read_master, handoff, run, producer, artifact, contents, master, *, now=None):
    """Exercise one authenticated request contract with an injected, bounded transport."""
    snapshot = qualify(handoff, run, producer, artifact, contents, master, now=now)
    check_master(read_master(), handoff.sha)
    headers = {"Accept": "application/vnd.github+json", "Content-Type": "application/json",
               "X-GitHub-Api-Version": API_VERSION}
    try:
        result = transport(API_URL, method="POST", headers=headers, body=snapshot, timeout=POST_TIMEOUT_SECONDS,
                           max_response_bytes=MAX_RESPONSE_BYTES, follow_redirects=False)
    except OSError as error:
        raise ValueError("Snapshot POST outcome is unknown. Check GitHub before retrying.") from error
    require(isinstance(result, tuple) and len(result) == 4, "Missing submission response. Check GitHub before retrying.")
    return validate_response(*result)
