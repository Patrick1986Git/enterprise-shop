import contextlib
import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "validate-documentation.py"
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


if __name__ == "__main__":
    unittest.main()
