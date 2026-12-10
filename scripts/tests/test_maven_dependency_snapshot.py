import copy
from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock
from zipfile import ZipFile


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import maven_dependency_snapshot as snapshot
import maven_snapshot_publication as publication


HEAD = "a" * 40
SCANNED = "2026-12-09T12:01:00Z"
CHECKED_AT = snapshot.timestamp("2026-12-09T12:02:01Z")
MANIFEST_DIGEST = "b" * 64
TREE = b"""com.company:enterprise-shop:jar:1.0-SNAPSHOT
+- sample:main:jar:1.0:compile (version managed from 0.9)
|  +- sample:shared:jar:2.0:runtime (version managed from 1.0)
|  \\- sample:framework:jar:2.3:compile
+- sample:tests:jar:3.0:test
|  \\- (sample:shared:jar:1.4:test - omitted for conflict with 2.0)
\\- sample:processor:jar:1.3:provided
   \\- (sample:shared:jar:2.0:provided - omitted for duplicate)
"""
LIST = b"""The following files have been resolved:
   sample:main:jar:1.0:compile -- module sample.main [auto]
   sample:shared:jar:2.0:runtime -- module shared (auto)
   sample:framework:jar:2.3:compile
   sample:tests:jar:3.0:test
   sample:processor:jar:1.3:provided
"""


def json_node(name, version, scope, *children, group="sample"):
    value = {"groupId": group, "artifactId": name, "version": version, "scope": scope,
             "type": "jar", "classifier": "", "optional": "false"}
    if children:
        value["children"] = list(children)
    return value


JSON_TREE = snapshot.json_bytes(json_node(
    "enterprise-shop", "1.0-SNAPSHOT", "",
    json_node("main", "1.0", "compile", json_node("shared", "2.0", "runtime"),
              json_node("framework", "2.3", "compile")),
    json_node("tests", "3.0", "test", json_node("shared", "1.4", "test")),
    json_node("processor", "1.3", "provided", json_node("shared", "2.0", "provided")),
    group="com.company",
))
MAVEN_FILES = {snapshot.TREE: TREE, snapshot.STRUCTURED_TREE: JSON_TREE, snapshot.LIST: LIST}
SOURCE = {
    "repository": snapshot.REPOSITORY, "repository_id": snapshot.REPOSITORY_ID,
    "head_repository_id": snapshot.REPOSITORY_ID, "sha": HEAD, "ref": snapshot.MASTER,
    "run_id": 300, "run_attempt": 2, "event": "push",
    "workflow_ref": f"{snapshot.REPOSITORY}/{snapshot.WORKFLOW}@{snapshot.MASTER}",
    "workflow_sha": HEAD,
}


def bundle(source=SOURCE):
    files = MAVEN_FILES | {snapshot.SNAPSHOT: snapshot.json_bytes(snapshot.render_snapshot(MAVEN_FILES, source, SCANNED))}
    return files | {snapshot.PROVENANCE: snapshot.json_bytes(
        snapshot.bundle_receipt(files, source, MANIFEST_DIGEST, SCANNED))}


class MavenSnapshotTest(unittest.TestCase):
    def test_selected_versions_edges_and_scopes(self):
        resolved = snapshot.resolved_graph(TREE, JSON_TREE, LIST)
        main, shared, tests, processor, framework = (
            f"pkg:maven/sample/{name}@{version}"
            for name, version in (("main", "1.0"), ("shared", "2.0"), ("tests", "3.0"),
                                  ("processor", "1.3"), ("framework", "2.3"))
        )
        self.assertEqual(len(resolved), 5)
        self.assertEqual(resolved[main]["dependencies"], [framework, shared])
        self.assertEqual(resolved[tests]["dependencies"], [shared])
        self.assertEqual(resolved[processor]["dependencies"], [shared])
        self.assertEqual(resolved[shared], {
            "package_url": shared, "relationship": "indirect", "scope": "runtime",
            "metadata": {"maven_scope": "runtime"}, "dependencies": [],
        })
        self.assertEqual(resolved[main]["relationship"], "direct")
        self.assertEqual(resolved[main]["scope"], "runtime")
        self.assertEqual(resolved[tests]["scope"], "development")
        self.assertNotIn("scope", resolved[processor])
        self.assertEqual(resolved[processor]["metadata"], {"maven_scope": "provided"})
        self.assertNotIn("pkg:maven/sample/shared@1.4", resolved)

    def test_manifest_and_normalization(self):
        header, *rows = LIST.splitlines()
        reordered = b"\n".join([header] + list(reversed(rows))) + b"\n"
        evidence = MAVEN_FILES | {snapshot.TREE: TREE.replace(b"\n", b"\r\n"), snapshot.LIST: reordered}
        other = snapshot.render_snapshot(evidence, SOURCE, SCANNED)
        self.assertEqual(bundle()[snapshot.SNAPSHOT], snapshot.json_bytes(other))
        self.assertEqual(other["manifests"]["pom.xml"]["file"], {"source_location": "pom.xml"})
        self.assertEqual(other["version"], 0)
        self.assertEqual(other["sha"], HEAD)
        self.assertEqual(other["job"]["id"], "300.2")

    def test_rejects_incomplete_or_contradictory_maven_evidence(self):
        for label, tree, listing in (
            ("missing record", TREE, LIST.replace(b"   sample:framework:jar:2.3:compile\n", b"")),
            ("duplicate record", TREE, LIST + b"   sample:shared:jar:2.0:runtime\n"),
            ("wrong scope", TREE, LIST.replace(b":provided", b":runtime")),
            ("wrong version", TREE, LIST.replace(b"2.3:compile", b"9.0:compile")),
            ("truncated tree", TREE.rsplit(b"\n", 4)[0], LIST),
            ("malformed branch", TREE.replace(b"|  +-", b"   +-"), LIST),
            ("unknown scope", TREE.replace(b":provided", b":system"), LIST),
            ("classifier", TREE.replace(b":jar:2.3", b":jar:tests:2.3"), LIST),
            ("wrong conflict winner", TREE.replace(b"conflict with 2.0", b"conflict with 9.0"), LIST),
            ("broken reference", TREE.replace(b"sample:shared:jar:2.0:provided", b"sample:absent:jar:2.0:provided"), LIST),
            ("invalid PURL", TREE.replace(b"sample:framework:", b"sample:in/valid:"), LIST),
        ):
            with self.subTest(label=label), self.assertRaises(ValueError):
                snapshot.resolved_graph(tree, JSON_TREE, listing)

    def test_rejects_truncation_that_keeps_every_resolved_identity(self):
        truncated = TREE.rsplit(b"\n", 2)[0] + b"\n"
        with self.assertRaisesRegex(ValueError, "occurrences or edges"):
            snapshot.resolved_graph(truncated, JSON_TREE, LIST)

    def test_rejects_json_tree_with_occurrence_moved_to_another_parent(self):
        tree = json.loads(JSON_TREE)
        first, second, _ = tree["children"]
        second["children"].append(first["children"].pop())
        with self.assertRaisesRegex(ValueError, "occurrences or edges"):
            snapshot.resolved_graph(TREE, snapshot.json_bytes(tree), LIST)

    def test_rejects_payload_mismatch_even_if_digest_is_recomputed(self):
        for change in (
            lambda value: value.__setitem__("sha", "c" * 40),
            lambda value: value.__setitem__("ref", "refs/heads/topic"),
            lambda value: value["manifests"]["pom.xml"]["resolved"]["pkg:maven/sample/main@1.0"]
                .__setitem__("dependencies", ["pkg:maven/sample/absent@9.0"]),
        ):
            files = bundle()
            payload = json.loads(files[snapshot.SNAPSHOT])
            change(payload)
            files[snapshot.SNAPSHOT] = snapshot.json_bytes(payload)
            files[snapshot.PROVENANCE] = snapshot.json_bytes(
                snapshot.bundle_receipt(files, SOURCE, MANIFEST_DIGEST, SCANNED))
            with self.assertRaisesRegex(ValueError, "schema or contents"):
                snapshot.validate_bundle(files)

    def test_rejects_missing_digest_manifest_and_duplicate_provenance_fields(self):
        for name in (*snapshot.MAVEN_FILES, snapshot.PROVENANCE, snapshot.SNAPSHOT):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Missing"):
                files = bundle()
                del files[name]
                snapshot.validate_bundle(files)
        files = bundle()
        files[snapshot.LIST] += b" "
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            snapshot.validate_bundle(files)
        files = bundle()
        files[snapshot.PROVENANCE] = b'{"version": 1, "version": 1}'
        with self.assertRaisesRegex(ValueError, "Duplicate JSON"):
            snapshot.validate_bundle(files)

    def test_rejects_wrong_repository_ref_sha_and_workflow(self):
        for overrides in ({"repository": "other/enterprise-shop"}, {"sha": "wrong"},
                          {"ref": "refs/heads/topic"}, {"event": "workflow_run"},
                          {"workflow_ref": f"{snapshot.REPOSITORY}/.github/workflows/ci.yml@{snapshot.MASTER}"},
                          {"head_repository_id": 42}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                snapshot.render_snapshot(MAVEN_FILES, SOURCE | overrides, SCANNED)


class PublicationQualificationTest(unittest.TestCase):
    def setUp(self):
        repository = {"id": snapshot.REPOSITORY_ID, "full_name": snapshot.REPOSITORY}
        self.master = {"name": "master", "protected": True, "commit": {"sha": HEAD}}
        self.run = {"id": 300, "run_attempt": 2, "event": "push", "workflow_id": 400, "path": snapshot.WORKFLOW,
                    "jobs_url": f"{publication.REPOSITORY_API}/actions/runs/300/jobs",
                    "head_sha": HEAD, "head_branch": "master", "repository": repository, "head_repository": repository}
        self.producer = {"id": 500, "run_id": 300, "run_attempt": 2, "name": "collect",
                         "head_sha": HEAD, "head_branch": "master",
                         "status": "completed", "conclusion": "success", "started_at": "2026-12-09T12:00:00Z",
                         "completed_at": "2026-12-09T12:02:00Z"}
        self.artifact = {"id": 600, "name": "maven-dependency-snapshot-attempt-2", "expired": False,
                         "created_at": "2026-12-09T12:01:23Z", "expires_at": "2026-12-23T12:01:22Z",
                         "workflow_run": {"id": 300, "head_sha": HEAD, "head_branch": "master",
                                          "repository_id": snapshot.REPOSITORY_ID,
                                          "head_repository_id": snapshot.REPOSITORY_ID}}
        self.pack(bundle())
        self.refresh = Mock(return_value=self.master)
        self.response = {"id": 700, "created_at": SCANNED, "message": "Updated", "result": "SUCCESS"}
        self.transport = Mock(return_value=(publication.API_URL, 201, "application/json",
                                            snapshot.json_bytes(self.response)))

    def pack(self, files):
        target = BytesIO()
        with ZipFile(target, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        self.contents = target.getvalue()
        digest = "sha256:" + snapshot.digest(self.contents)
        self.artifact.update(size_in_bytes=len(self.contents), digest=digest)
        self.handoff = publication.Handoff(workflow_id=400, run_id=300, run_attempt=2, job_id=500, sha=HEAD,
                                           artifact_id=600, artifact_digest=digest, manifest_sha256=MANIFEST_DIGEST)

    def submit(self):
        return publication.qualify_submission(self.transport, self.refresh, self.handoff, self.run,
                                              self.producer, self.artifact, self.contents, self.master, now=CHECKED_AT)

    def test_exact_contract_with_one_mock_post(self):
        self.assertEqual(self.submit(), 700)
        self.refresh.assert_called_once_with()
        self.transport.assert_called_once_with(
            "https://api.github.com/repos/Patrick1986Git/enterprise-shop/dependency-graph/snapshots",
            method="POST",
            headers={"Accept": "application/vnd.github+json", "Content-Type": "application/json",
                     "X-GitHub-Api-Version": "2026-03-10"},
            body=bundle()[snapshot.SNAPSHOT], timeout=15, max_response_bytes=8192, follow_redirects=False)

    def test_rejects_fork_pr_branch_workflow_and_superseded_attempt(self):
        expected = copy.deepcopy(self.run)
        for overrides in ({"head_repository": {"id": 99, "full_name": "fork/enterprise-shop"}},
                          {"repository": {"id": 99, "full_name": "other/enterprise-shop"}},
                          {"event": "pull_request"}, {"head_branch": "topic"}, {"workflow_id": 401},
                          {"path": ".github/workflows/ci.yml"}, {"run_attempt": 3}, {"id": 301},
                          {"head_sha": "c" * 40}):
            with self.subTest(overrides=overrides), self.assertRaisesRegex(ValueError, "producer run"):
                self.run = expected | overrides
                self.submit()
        self.transport.assert_not_called()

    def test_requires_latest_run_endpoint_even_if_attempt_id_matches(self):
        self.run["jobs_url"] = f"{publication.REPOSITORY_API}/actions/runs/300/attempts/2/jobs"
        with self.assertRaisesRegex(ValueError, "producer run"):
            self.submit()
        self.transport.assert_not_called()

    def test_rejects_wrong_collector_job_or_substituted_artifact(self):
        producer, artifact = self.producer.copy(), self.artifact.copy()
        for changes in ({"id": 501}, {"conclusion": "failure"}, {"run_attempt": 1}, {"name": "other"},
                        {"head_branch": "topic"}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "collector job"):
                self.producer = producer | changes
                self.submit()
        self.producer = producer
        for changes in ({"id": 601}, {"expired": True}, {"name": "maven-dependency-snapshot-attempt-1"},
                        {"workflow_run": artifact["workflow_run"] | {"id": 301}}, {"digest": "unknown"},
                        {"created_at": "2026-12-09T11:59:59Z"}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "[Aa]rtifact"):
                self.artifact = artifact | changes
                self.submit()
        self.artifact = artifact
        self.contents = b"x" + self.contents[1:]
        with self.assertRaisesRegex(ValueError, "ZIP SHA-256"):
            self.submit()
        self.transport.assert_not_called()

    def test_rejects_expired_or_missing_expiry_even_if_flag_is_false(self):
        for expires_at in ("2026-12-09T12:02:00Z", "2026-12-09T12:02:01Z"):
            with self.subTest(expires_at=expires_at), self.assertRaisesRegex(ValueError, "validity window"):
                self.artifact["expires_at"] = expires_at
                self.submit()
        del self.artifact["expires_at"]
        with self.assertRaisesRegex(ValueError, "exact UTC timestamp"):
            self.submit()
        self.transport.assert_not_called()

    def test_rejects_resent_receipt_and_a_pr_bundle_even_with_valid_digests(self):
        self.handoff = replace(self.handoff, manifest_sha256="c" * 64)
        with self.assertRaisesRegex(ValueError, "trusted checkout"):
            self.submit()
        pr = SOURCE | {"event": "pull_request", "ref": "refs/pull/42/head",
                       "workflow_ref": f"{snapshot.REPOSITORY}/{snapshot.WORKFLOW}@refs/pull/42/merge",
                       "head_repository_id": 99}
        self.pack(bundle(pr))
        with self.assertRaisesRegex(ValueError, "trusted checkout"):
            self.submit()
        self.pack(bundle() | {"unexpected.txt": b"data"})
        with self.assertRaisesRegex(ValueError, "unexpected"):
            self.submit()
        self.transport.assert_not_called()

    def test_rechecks_master_before_post(self):
        self.refresh.return_value = self.master | {"commit": {"sha": "c" * 40}}
        with self.assertRaisesRegex(ValueError, "stale"):
            self.submit()
        self.transport.assert_not_called()

    def test_rejects_bad_response_without_retrying(self):
        for endpoint, status, content_type, body in (
            ("https://example.invalid/snapshots", 201, "application/json", b"{}"),
            (publication.API_URL, 302, "application/json", b"{}"),
            (publication.API_URL, 403, "application/json", b"{}"),
            (publication.API_URL, 429, "application/json", b"{}"),
            (publication.API_URL, 503, "application/json", b"{}"),
            (publication.API_URL, 201, "text/html", b"{}"),
            (publication.API_URL, 201, "application/json", b" " * 8193),
            (publication.API_URL, 201, "application/json", b"invalid json"),
            (publication.API_URL, 201, "application/json", b'{"id": 700, "id": 701}'),
            (publication.API_URL, 201, "application/json", snapshot.json_bytes(self.response | {"id": True})),
            (publication.API_URL, 201, "application/json", snapshot.json_bytes(self.response | {"result": "ACCEPTED"})),
            (publication.API_URL, 201, "application/json", snapshot.json_bytes(self.response | {"result": "INVALID"})),
        ):
            with self.subTest(status=status, body=body[:20]), self.assertRaises(ValueError):
                self.transport.reset_mock()
                self.transport.return_value = (endpoint, status, content_type, body)
                try:
                    self.submit()
                finally:
                    self.transport.assert_called_once()

    def test_timeout_does_not_retry_an_ambiguous_post(self):
        self.transport.side_effect = TimeoutError
        with self.assertRaisesRegex(ValueError, "outcome is unknown"):
            self.submit()
        self.transport.assert_called_once()
