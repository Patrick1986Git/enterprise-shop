import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "validate-documentation.py"
sys.path.insert(0, str(SCRIPT.parent))
import maven_dependency_snapshot as SNAPSHOT


SPEC = importlib.util.spec_from_file_location("validate_documentation", SCRIPT)
VALIDATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VALIDATOR)

POM = """<project xmlns="http://maven.apache.org/POM/4.0.0">
  <parent>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-parent</artifactId>
    <version>4.2.1</version>
  </parent>
  <properties>
    <java.version>21</java.version>
    <hibernate-processor.version>7.4.18.Final</hibernate-processor.version>
  </properties>
</project>
"""
WRAPPER = "distributionUrl=https://example.com/apache-maven/3.10.3/apache-maven-3.10.3-bin.zip\n"
TABLE = """
| Fact | Value | Source |
| --- | --- | --- |
| Spring Boot parent | `4.2.1` | [`pom.xml`](../../pom.xml) |
| Java build version | `21` | [`pom.xml`](../../pom.xml) |
| Maven Wrapper distribution | `3.10.3` | [`maven-wrapper.properties`](../../.mvn/wrapper/maven-wrapper.properties) |
| PostgreSQL runtime base image reference | `postgres:18-alpine` | [`Dockerfile`](../../docker/postgres/Dockerfile) |
| Reviewed Ryuk compiler | `Go 1.27.5` | [`candidate.json`](../../.github/security/ryuk/candidate.json) |
| Reviewed gosu compiler | `Go 1.26.12` | [`candidate.json`](../../.github/security/gosu/candidate.json) |

"""
OVERVIEW = f"# Overview\n\nManual introduction.\n\n{VALIDATOR.BEGIN}\n{TABLE}{VALIDATOR.END}\n\nManual conclusion.\n"
RUNBOOK = "docs/operations/runbook.md"
HISTORY = "docs/testing/maven-qualification.md"


class DocumentationPolicyTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.git("init", "-q")
        self.put("AGENTS.md", "# Contributor guidance\n\n[Docs](docs/README.md)\n")
        self.put(VALIDATOR.INDEX, "# Documentation\n\n[Overview](architecture/overview.md)\n"
                 "[Runbook](operations/runbook.md)\n[Qualification](testing/maven-qualification.md)\n")
        self.put(VALIDATOR.OVERVIEW, OVERVIEW)
        self.put(RUNBOOK, "# Current operations\n\n[Script](../../scripts/example.sh)\n"
                 "[Scripts](../../scripts/)\n[Contributor guidance](/AGENTS.md#contributor-guidance)\n")
        self.put(HISTORY, "# Maven 3.10.1 qualification\n\nThe historical run used Java 17, Spring Boot 3.2.1, "
                 "Maven 3.10.1, PostgreSQL 16, and Go 1.26.11. See [the runbook](../operations/runbook.md).\n")
        self.put("scripts/example.sh", "#!/bin/sh\n")
        self.put(VALIDATOR.POM, POM)
        self.put(VALIDATOR.WRAPPER, WRAPPER)
        self.put(VALIDATOR.POSTGRES, "FROM golang:1.26.12 AS gosu-builder\nFROM postgres:18-alpine\n")
        self.put(VALIDATOR.RYUK, json.dumps({"go_version": "1.27.5", "proof": {"go_version": "1.26.11"}}))
        self.put(VALIDATOR.GOSU, json.dumps({"builder": {"go_version": "go1.26.12"}}))
        self.git("add", ".")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, check=True, stdout=subprocess.PIPE).stdout

    def put(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))

    def invoke(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = VALIDATOR.main(list(args), root=self.root)
        return code, stdout.getvalue() + stderr.getvalue()

    def assert_passes(self, *args):
        code, output = self.invoke(*args)
        self.assertEqual(0, code, output)

    def assert_rejects(self, diagnostic, *args):
        code, output = self.invoke(*args)
        self.assertEqual(1, code, output)
        self.assertIn(diagnostic, output)

    def workspace(self):
        return {path: ((self.root / path).read_bytes(), (self.root / path).stat().st_mtime_ns)
                for path in self.git("ls-files", "-z").decode().split("\0") if path}

    def commit(self, message):
        self.git("add", "--all")
        self.git("-c", "user.name=Documentation Test", "-c", "user.email=docs@example.invalid",
                 "commit", "-qm", message)
        return self.git("rev-parse", "HEAD").decode().strip()

    def snapshot(self, sha, dependencies, *, manifest_digest=None):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        destination = Path(directory.name)
        tree = ["com.company:enterprise-shop:jar:1.0-SNAPSHOT"]
        listing = ["The following files have been resolved:"]
        nodes = []
        for index, (coordinate, (version, scope)) in enumerate(dependencies.items(), 1):
            group, artifact = coordinate.split(":")
            record = f"{coordinate}:jar:{version}:{scope}"
            tree.append(("\\- " if index == len(dependencies) else "+- ") + record)
            listing.append(f"   {record}")
            nodes.append({"groupId": group, "artifactId": artifact, "type": "jar", "version": version,
                          "scope": scope, "classifier": "", "optional": "false"})
        files = {
            SNAPSHOT.TREE: ("\n".join(tree) + "\n").encode(),
            SNAPSHOT.LIST: ("\n".join(listing) + "\n").encode(),
            SNAPSHOT.STRUCTURED_TREE: SNAPSHOT.json_bytes({
                "groupId": "com.company", "artifactId": "enterprise-shop", "version": "1.0-SNAPSHOT",
                "type": "jar", "scope": "", "classifier": "", "optional": "false", "children": nodes,
            }),
        }
        source = {
            "repository": SNAPSHOT.REPOSITORY, "repository_id": SNAPSHOT.REPOSITORY_ID,
            "head_repository_id": SNAPSHOT.REPOSITORY_ID, "sha": sha, "ref": "refs/heads/test",
            "event": "local", "run_id": None, "run_attempt": None, "workflow_ref": None, "workflow_sha": None,
        }
        scanned = "2026-12-13T00:00:00Z"
        files[SNAPSHOT.SNAPSHOT] = SNAPSHOT.json_bytes(SNAPSHOT.render_snapshot(files, source, scanned))
        digest = manifest_digest or SNAPSHOT.digest(self.git("show", f"{sha}:pom.xml"))
        files[SNAPSHOT.PROVENANCE] = SNAPSHOT.json_bytes(SNAPSHOT.bundle_receipt(files, source, digest, scanned))
        for name, contents in files.items():
            (destination / name).write_bytes(contents)
        return destination

    def test_valid_repository_and_historical_versions_pass_read_only(self):
        before = self.workspace()
        self.assert_passes()
        self.assertEqual(before, self.workspace())
        self.assertEqual(b"", self.git("diff", "--name-only"))

    def test_new_document_requires_a_direct_index_link(self):
        self.put("docs/operations/new.md", "# Newly maintained\n")
        self.git("add", "docs/operations/new.md")
        index = (self.root / VALIDATOR.INDEX).read_text()
        self.put(VALIDATOR.INDEX, index + "[Operations](operations/)\n")
        self.assert_rejects("add a direct link to docs/operations/new.md")
        self.put(VALIDATOR.INDEX, index + "[New guide](operations/new.md)\n")
        self.assert_passes()

    def test_renamed_document_breaks_old_index_reference(self):
        new_path = "docs/operations/start.md"
        self.git("mv", RUNBOOK, new_path)
        self.assert_rejects("'operations/runbook.md' does not name a tracked file or directory")
        for path in (VALIDATOR.INDEX, HISTORY):
            self.put(path, (self.root / path).read_text().replace("operations/runbook.md", "operations/start.md"))
        self.assert_passes()

    def test_missing_and_untracked_runbook_targets_fail(self):
        runbook = (self.root / RUNBOOK).read_text()
        for reference in ("../../untracked.sh", "../../../outside.md", "../../scripts/example.sh/"):
            with self.subTest(reference=reference):
                self.put("untracked.sh", "")
                self.put(RUNBOOK, runbook + f"[Broken]({reference})\n")
                self.assert_rejects(f"{reference!r} does not name a tracked file or directory")
        self.put(RUNBOOK, runbook)
        (self.root / "scripts/example.sh").unlink()
        self.assert_rejects("'../../scripts/example.sh' does not name a tracked file or directory")
        self.put("scripts/example.sh", "#!/bin/sh\n")
        self.assert_passes()

    def test_heading_suffixes_escapes_and_relative_fragments(self):
        self.put("docs/operations/space (notes)#1.md", "# Café and `client_id`\n")
        self.git("add", "docs/operations/space (notes)#1.md")
        index = (self.root / VALIDATOR.INDEX).read_text()
        self.put(VALIDATOR.INDEX, index + "[Escaped](<operations/space (notes)%231.md#caf%C3%A9-and-client_id>)\n")
        runbook = (self.root / RUNBOOK).read_text() + r"""
## Repeat-1
## Repeat
## Repeat
## Repeat-2

[First](#repeat)
[Duplicate](#repeat-2)
[Collision](#repeat-2-1)
[Encoded](space%20%28notes%29%231.md#caf%C3%A9-and-client_id)
[Escaped](space%20\(notes\)%231.md#café-and-client_id)
"""
        self.put(RUNBOOK, runbook + "[Missing](#repeat-3)\n")
        self.assert_rejects("has no heading anchor #repeat-3")
        self.put(RUNBOOK, runbook)
        self.assert_passes()

    def test_examples_are_not_links_or_headings(self):
        runbook = (self.root / RUNBOOK).read_text() + r"""

`[example](absent.md)` and ``[example](absent.md) with a ` character``.
\[escaped opener](absent.md)
[External](https://example.invalid/nonexistent.md#stale)
[Email](mailto:maintainer@example.invalid)

<!-- [Comment example](absent.md) -->

    [Indented example](absent.md)

````markdown
```
[Fenced example](absent.md)
## Fenced heading
````

~~~markdown
[Another fenced example](absent.md)
~~~
"""
        self.put(RUNBOOK, runbook + "[Missing heading](#fenced-heading)\n")
        self.assert_rejects("has no heading anchor #fenced-heading")
        self.put(RUNBOOK, runbook)
        self.assert_passes()

    def test_source_change_requires_explicit_idempotent_refresh(self):
        self.put(VALIDATOR.POM, POM.replace("4.2.1", "4.2.2"))
        manual_overview = OVERVIEW.replace("Manual conclusion.", "A contributor edited this paragraph.")
        self.put(VALIDATOR.OVERVIEW, manual_overview.replace("\n", "\r\n"))
        before = self.workspace()
        self.assert_rejects("managed technology table is stale")
        self.assert_rejects("expected Spring Boot parent = 4.2.2 from pom.xml")
        self.assertEqual(before, self.workspace())
        self.assert_passes("--write")
        after = self.workspace()
        changed = {path for path in before if before[path] != after[path]}
        self.assertEqual({str(VALIDATOR.OVERVIEW)}, changed)
        expected = manual_overview.replace("4.2.1", "4.2.2").replace("\n", "\r\n").encode()
        self.assertEqual(expected, after[str(VALIDATOR.OVERVIEW)][0])
        self.assert_passes("--write")
        self.assert_passes()
        self.assertEqual(after, self.workspace())

    def test_fresh_generations_match_and_respect_markers(self):
        empty = OVERVIEW.replace(TABLE, "")
        for _ in range(2):
            self.put(VALIDATOR.OVERVIEW, empty)
            self.assert_passes("--write")
            self.assertEqual(OVERVIEW, (self.root / VALIDATOR.OVERVIEW).read_text())
        for malformed in (empty.replace(VALIDATOR.END, ""), empty + f"\n{VALIDATOR.BEGIN}\n",
                          empty.replace(VALIDATOR.BEGIN, f"```\n{VALIDATOR.BEGIN}\n```")):
            with self.subTest(malformed=malformed):
                self.put(VALIDATOR.OVERVIEW, malformed)
                before = self.workspace()
                self.assert_rejects("expected exactly one", "--write")
                self.assertEqual(before, self.workspace())

    def test_write_rejects_a_symlink_in_place_of_the_managed_document(self):
        path = self.root / VALIDATOR.OVERVIEW
        target = self.root / HISTORY
        original = OVERVIEW.replace(TABLE, "")
        self.put(HISTORY, original)
        path.unlink()
        path.symlink_to(target)
        self.assert_rejects("cannot update a symlinked document", "--write")
        self.assertEqual(original, target.read_text())
        self.assertTrue(path.is_symlink())

    def test_source_is_required_and_must_be_unambiguous(self):
        cases = (
            (VALIDATOR.POM, "<project>", "malformed XML"),
            (VALIDATOR.POM, POM.replace("21", "${jdk}"), "java.version must be a supported literal"),
            (VALIDATOR.POM, POM.replace("</properties>", "<java.version>25</java.version></properties>"),
             "expected exactly one properties/java.version, found 2"),
            (VALIDATOR.WRAPPER, WRAPPER * 2, "expected exactly one distributionUrl, found 2"),
            (VALIDATOR.WRAPPER, WRAPPER.replace("/3.10.3/", "/3.10.1/"), "matching versions"),
            (VALIDATOR.POSTGRES, "FROM ${POSTGRES}\n", "final FROM PostgreSQL image"),
            (VALIDATOR.RYUK, '{"proof": {"go_version": "1.26.11"}}', "cannot read go_version"),
            (VALIDATOR.GOSU, '{"builder": {"go_version": "go1.26.12", "go_version": "go1.27.5"}}',
             "duplicate JSON field 'go_version'"),
        )
        overview = (self.root / VALIDATOR.OVERVIEW).read_bytes()
        for path, replacement, diagnostic in cases:
            with self.subTest(path=path, diagnostic=diagnostic):
                original = (self.root / path).read_text()
                self.put(path, replacement)
                self.assert_rejects(diagnostic)
                self.assert_rejects(str(path), "--write")
                self.assertEqual(overview, (self.root / VALIDATOR.OVERVIEW).read_bytes())
                self.put(path, original)
        (self.root / VALIDATOR.WRAPPER).unlink()
        self.assert_rejects(f"{VALIDATOR.WRAPPER}: expected a tracked file")
        self.put(VALIDATOR.WRAPPER, WRAPPER)
        self.assert_passes()

    def test_declared_impact_is_advisory_and_compares_commits(self):
        base = self.commit("Baseline")
        self.put(VALIDATOR.POM, POM.replace("4.2.1", "4.2.2"))
        self.put(VALIDATOR.GOSU, '{"builder": {"go_version": "go1.26.13"}}')
        head = self.commit("Update source pins")
        self.put(VALIDATOR.POM, POM.replace("4.2.1", "9.0.0"))
        before = self.workspace()
        args = ("--impact", base)
        code, report = self.invoke(*args)
        self.assertEqual(0, code, report)
        self.assertEqual((code, report), self.invoke(*args))
        self.assertIn(f"{base}..{head}", report)
        self.assertIn("Spring Boot parent (pom.xml): 4.2.1 -> 4.2.2", report)
        self.assertIn("Reviewed gosu compiler (.github/security/gosu/candidate.json): Go 1.26.12 -> Go 1.26.13", report)
        self.assertIn("docs/operations/http-request-bounds.md: Spring Boot parent", report)
        self.assertIn("docs/operations/local-development.md: Reviewed gosu compiler", report)
        self.assertIn("Resolved project dependencies were not assessed", report)
        self.assertNotIn("9.0.0", report)
        self.assertNotIn("stripe-network-boundary.md", report)
        self.assertEqual(before, self.workspace())

    def test_resolved_runtime_change_uses_only_bound_project_evidence(self):
        pom = POM.replace("<java.version>", "<hibernate.version>7.4.15.Final</hibernate.version>\n    <java.version>")
        self.put(VALIDATOR.POM, pom)
        base = self.commit("Baseline")
        self.put(VALIDATOR.POM, pom.replace("7.4.15.Final", "7.4.16.Final").replace("7.4.18.Final", "7.4.19.Final"))
        head = self.commit("Update the runtime and processor declarations")
        dependencies = {
            "org.hibernate.orm:hibernate-core": ("7.4.15.Final", "compile"),
            "org.hibernate.orm:hibernate-processor": ("7.4.18.Final", "provided"),
            "tools.jackson.core:jackson-core": ("3.1.9", "compile"),
        }
        base_bundle = self.snapshot(base, dependencies)
        head_bundle = self.snapshot(head, dependencies | {
            "org.hibernate.orm:hibernate-core": ("7.4.16.Final", "compile"),
            "org.hibernate.orm:hibernate-processor": ("7.4.19.Final", "provided"),
        })
        before = self.workspace()
        evidence = {path: (path.read_bytes(), path.stat().st_mtime_ns)
                    for directory in (base_bundle, head_bundle) for path in directory.iterdir()}
        args = ("--impact", base, "--snapshots", str(base_bundle), str(head_bundle))
        code, report = self.invoke(*args)
        self.assertEqual(0, code, report)
        self.assertEqual((code, report), self.invoke(*args))
        self.assertIn("org.hibernate.orm:hibernate-core: 7.4.15.Final (compile) -> 7.4.16.Final (compile)", report)
        self.assertIn("docs/operations/database.md: org.hibernate.orm:hibernate-core", report)
        self.assertNotIn("hibernate-processor", report)
        self.assertNotIn("http-request-bounds.md", report)
        self.assertEqual(before, self.workspace())
        self.assertEqual(evidence, {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in evidence})

    def test_plugin_processor_and_unassociated_changes_do_not_imply_documentation_impact(self):
        plugin = """<build><plugins><plugin>
    <artifactId>spring-boot-maven-plugin</artifactId>
    <dependencies><dependency>
      <groupId>tools.jackson.core</groupId><artifactId>jackson-core</artifactId><version>3.3.0</version>
    </dependency></dependencies>
  </plugin></plugins></build>"""
        pom = POM.replace("</project>", plugin + "\n</project>")
        self.put(VALIDATOR.POM, pom)
        base = self.commit("Baseline")
        self.put(VALIDATOR.POM, pom.replace("3.3.0", "3.3.1").replace("7.4.18.Final", "7.4.19.Final"))
        head = self.commit("Change compiler and plugin dependencies")
        dependencies = {
            "tools.jackson.core:jackson-core": ("3.1.9", "compile"),
            "org.hibernate.orm:hibernate-processor": ("7.4.18.Final", "provided"),
            "sample:unassociated": ("1.0", "test"),
        }
        base_bundle = self.snapshot(base, dependencies)
        head_bundle = self.snapshot(head, dependencies | {
            "org.hibernate.orm:hibernate-processor": ("7.4.19.Final", "provided"),
            "sample:unassociated": ("1.1", "test"),
        })
        code, report = self.invoke("--impact", base, "--snapshots", str(base_bundle), str(head_bundle))
        self.assertEqual(0, code, report)
        self.assertIn("Changed resolved project dependencies (selected coordinates):\n- None.", report)
        self.assertIn("None identified from the compared facts.", report)
        self.assertNotIn("jackson-core", report)
        self.assert_passes()

    def test_impact_rejects_missing_malformed_ambiguous_or_misbound_snapshots(self):
        base = self.commit("Baseline")
        self.put(RUNBOOK, "# Revised runbook\n")
        head = self.commit("Clarify a runbook")
        dependencies = {"com.stripe:stripe-java": ("33.4.2", "compile")}
        base_bundle = self.snapshot(base, dependencies)
        head_bundle = self.snapshot(head, dependencies)
        args = ("--impact", base, "--snapshots", str(base_bundle))
        self.assert_rejects("expected a locally available Git commit", "--impact", "missing-ref")
        self.assert_rejects("does not match", *args, str(base_bundle))
        mismatched = self.snapshot(head, dependencies, manifest_digest="0" * 64)
        self.assert_rejects("snapshot POM digest does not match", *args, str(mismatched))
        receipt = head_bundle / SNAPSHOT.PROVENANCE
        original = receipt.read_bytes()
        receipt.write_bytes(b"{")
        self.assert_rejects("cannot use Maven snapshot evidence", *args, str(head_bundle))
        receipt.write_bytes(original.replace(b"{", b'{"version": 2,', 1))
        self.assert_rejects("Duplicate JSON field", *args, str(head_bundle))
        receipt.unlink()
        self.assert_rejects("provenance.json", *args, str(head_bundle))


if __name__ == "__main__":
    unittest.main()
