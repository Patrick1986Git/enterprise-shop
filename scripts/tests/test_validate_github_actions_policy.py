import importlib.util
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "validate-github-actions-policy.py"
SPEC = importlib.util.spec_from_file_location("github_actions_policy", SCRIPT)
POLICY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(POLICY)
SHA = "0123456789abcdef0123456789abcdef01234567"
DEPENDENCY_REVIEW_SHA = "bbc44d14a204704ccc493733616cd1e93a0321ec"
SETUP_JAVA_SHA = "d1374f8ac74474200d16ef8ecee22c7ae7a51880"
UNREVIEWED_SETUP_JAVA_REVISIONS = (
    "b843ebf9b913146b38da2eaa7aeddf76074ae1ad",
    "de7274f081f381c8f8158605e0321c36c376e2e6",
    SHA, "v6.1.0", "v6.3.0", "main", SETUP_JAVA_SHA[:7],
)


class MavenSnapshotWorkflowPolicyTest(unittest.TestCase):
    def setUp(self):
        self.path = SCRIPT.parents[1] / ".github/workflows/maven-dependency-snapshot.yml"
        self.workflow = self.path.read_text(encoding="utf-8")

    def validate(self, contents):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / self.path.name
            path.write_text(contents, encoding="utf-8")
            return POLICY.validate_workflows(Path(directory))

    def test_read_only_snapshot_workflow_passes(self):
        self.assertEqual(self.validate(self.workflow), [])

    def test_rejects_workflow_or_job_permission_expansion(self):
        for contents in (
            self.workflow.replace("contents: read", "contents: write"),
            self.workflow.replace("contents: read", "contents: read\n  actions: write"),
            self.workflow.replace("  collect:\n", "  collect:\n    permissions: write-all\n"),
            self.workflow.replace("HEAD_REPOSITORY_ID:", "GH_TOKEN: ${{ github.token }}\n          HEAD_REPOSITORY_ID:"),
        ):
            with self.subTest(contents=contents):
                self.assertTrue(any("only contents: read" in message for message in self.validate(contents)))

    def test_rejects_privileged_events_and_wrong_source(self):
        for change in (
            self.workflow.replace("  pull_request:", "  pull_request_target:"),
            self.workflow.replace("- master", "- topic", 1),
            self.workflow.replace(POLICY.TRIVY_SOURCE_REF, "master"),
            self.workflow.replace("persist-credentials: false", "persist-credentials: true"),
            self.workflow.replace("maven-dependency-snapshot-attempt-${{ github.run_attempt }}", "snapshot"),
        ):
            with self.subTest(change=change):
                self.assertTrue(any("Maven snapshot" in message for message in self.validate(change)))

    def reject(self, before, after, diagnostic):
        self.assertIn(before, self.workflow)
        errors = self.validate(self.workflow.replace(before, after, 1))
        self.assertTrue(any(diagnostic in message for message in errors), errors)

    def test_rejects_altered_collection_commands(self):
        command = '          mkdir "$dir"'
        self.reject(command, command + "\n          printf '%s\\n' review-probe", "reviewed collection commands")
        self.reject("-DincludeScope=test", "-DincludeScope=runtime", "reviewed collection commands")
        self.reject("-DoutputType=json", "-DoutputType=text", "reviewed collection commands")

    def test_java_setup_rejects_unreviewed_references(self):
        for revision in UNREVIEWED_SETUP_JAVA_REVISIONS:
            with self.subTest(revision=revision):
                self.reject(f"actions/setup-java@{SETUP_JAVA_SHA}", f"actions/setup-java@{revision}",
                            "reviewed checkout, Java 21")

    def test_java_setup_rejects_unreviewed_inputs(self):
        for before, after in (
            ("distribution: temurin", "distribution: zulu"),
            ("java-version: '21'", "java-version: '25'"),
            ("          problem-matcher: true\n", ""),
            ("problem-matcher: true", "problem-matcher: false"),
            ("problem-matcher: true", "problem-matcher: ${{ true }}"),
            ("problem-matcher: true", "problem-matcher: true\n          java-package: jre"),
            ("problem-matcher: true", "problem-matcher: true\n          cache: maven"),
            ("problem-matcher: true", "problem-matcher: true\n          set-default: false"),
            ("      - name: Set up Java 21\n", "      - name: Set up Java 21\n        if: false\n"),
        ):
            with self.subTest(setting=after):
                self.reject(before, after, "reviewed checkout, Java 21")

    def test_java_setup_and_readback_precede_collection(self):
        setup = self.workflow.index("      - name: Set up Java 21\n")
        wrapper = self.workflow.index("      - name: Check Maven Wrapper integrity\n")
        collect = self.workflow.index("      - name: Collect and reconcile Maven project dependencies\n")
        java_step = self.workflow[setup:wrapper]
        wrapper_step = self.workflow[wrapper:collect]
        for change, replacement in (
            ("missing", wrapper_step),
            ("duplicated", java_step + java_step + wrapper_step),
            ("reordered", wrapper_step + java_step),
        ):
            with self.subTest(change=change):
                self.reject(java_step + wrapper_step, replacement, "reviewed checkout, Java 21")
        for command in POLICY.JAVA21_CHECKS[1:]:
            with self.subTest(command=command):
                self.reject(f"          {command}\n", "", "reviewed collection commands")

    def test_rejects_changes_to_job_guard_and_provenance(self):
        for before, after, diagnostic in (
            ("github.repository == 'Patrick1986Git/enterprise-shop'", "false", "job condition"),
            ("\njobs:", "\nenv:\n  REVIEW_SENTINEL: unexpected\njobs:", "job condition"),
            ("artifact-id: ${{ steps.evidence.outputs.artifact-id }}", "artifact-id: 12345", "artifact outputs"),
            ("artifact-digest: ${{ steps.evidence.outputs.artifact-digest }}",
             "artifact-digest: ${{ steps.checkout.outputs.artifact-digest }}", "artifact outputs"),
            ("EXPECTED_HEAD: " + POLICY.TRIVY_SOURCE_REF, "EXPECTED_HEAD: ${{ github.sha }}", "checkout SHA"),
            ("HEAD_REPOSITORY_ID: ${{ github.event.pull_request.head.repo.id || github.repository_id }}",
             "HEAD_REPOSITORY_ID: ${{ github.repository_id }}", "head repository"),
        ):
            with self.subTest(field=before):
                self.reject(before, after, diagnostic)

    def test_rejects_unreviewed_step_settings(self):
        checkout = "        with:\n          persist-credentials"
        self.reject(checkout, "        if: false\n" + checkout, "reviewed checkout")
        collect = "      - name: Collect and reconcile Maven project dependencies\n"
        self.reject(collect, collect + "        continue-on-error: true\n", "reviewed checkout")
        self.reject(collect, collect + "        ? continue-on-error\n        : true\n", "only the reviewed fields")
        self.reject("          retention-days: 14", "          retention-days: 14\n          overwrite: true",
                    "collection and upload steps")


class CodeQLWorkflowPolicyTest(unittest.TestCase):
    def setUp(self):
        self.workflow = (SCRIPT.parents[1] / ".github/workflows/codeql.yml").read_text()

    def validate(self, contents):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "codeql.yml"
            path.write_text(contents, encoding="utf-8")
            return POLICY.validate_workflows(Path(directory))

    def reject(self, before, after, diagnostic):
        self.assertIn(before, self.workflow)
        errors = self.validate(self.workflow.replace(before, after))
        self.assertTrue(any(diagnostic in error for error in errors), errors)

    def test_reviewed_dual_language_workflow_passes(self):
        reviewed_sha = "819595899d1cfe1cc8699600736abce75d59edb3"
        self.assertEqual(reviewed_sha, POLICY.CODEQL_SHA)
        references = [reference for _, reference, _, _ in POLICY.action_references(
            SCRIPT.parents[1] / ".github/workflows/codeql.yml"
        ) if reference.startswith("github/codeql-action/")]
        self.assertEqual([f"github/codeql-action/{action}@{reviewed_sha}"
                          for action in ("init", "analyze", "init", "analyze")], references)
        self.assertEqual([], self.validate(self.workflow))

    def test_previous_codeql_releases_are_no_longer_reviewed(self):
        for previous_sha in (
            "915412ff23e8b7659517e607487dbeae018f2934",
            "6f2ac81f5cd81fe351a197ba0b00d91d03cd2aee",
            "24c54180a607b1449ed407dd24f251e4e9147c8d",
            "2892aa5e19bbd11bc0cff5427e3b750a04d9e3c2",
        ):
            for action in ("init", "analyze"):
                reviewed = f"github/codeql-action/{action}@{POLICY.CODEQL_SHA}"
                revoked = f"github/codeql-action/{action}@{previous_sha}"
                for language, workflow in (
                    ("java-kotlin", self.workflow.replace(reviewed, revoked, 1)),
                    ("python", revoked.join(self.workflow.rsplit(reviewed, 1))),
                ):
                    with self.subTest(previous_sha=previous_sha, action=action, language=language):
                        errors = self.validate(workflow)
                        self.assertTrue(any(f"CodeQL {language} must retain reviewed action" in error
                                            for error in errors), errors)

    def test_mutable_and_short_codeql_references_are_rejected(self):
        for revision in ("v4", "v4.39.6", "main", POLICY.CODEQL_SHA[:7]):
            for action in ("init", "analyze"):
                with self.subTest(revision=revision, action=action):
                    self.reject(f"github/codeql-action/{action}@{POLICY.CODEQL_SHA}",
                                f"github/codeql-action/{action}@{revision}", "full 40-character")

    def test_unreviewed_full_codeql_shas_are_rejected(self):
        for revision in (SHA, "f" * 40):
            for action in ("init", "analyze"):
                with self.subTest(revision=revision, action=action):
                    self.reject(f"github/codeql-action/{action}@{POLICY.CODEQL_SHA}",
                                f"github/codeql-action/{action}@{revision}", "reviewed action")

    def test_java_cannot_add_another_codeql_action(self):
        step = "      - name: Retain Java CodeQL review evidence\n"
        extra = ("      - name: Extra CodeQL analyze\n"
                 "        uses: github/codeql-action/analyze@915412ff23e8b7659517e607487dbeae018f2934\n\n")
        self.reject(step, extra + step, "CodeQL java-kotlin must retain reviewed action")

    def test_language_jobs_cannot_be_reordered(self):
        java, python = self.workflow.split("  analyze-python:\n", 1)
        header, java = java.split("  analyze:\n", 1)
        errors = self.validate(header + "  analyze-python:\n" + python + "  analyze:\n" + java)
        self.assertTrue(any("independent Java/Kotlin and Python" in error for error in errors), errors)

    def test_either_language_job_cannot_disappear(self):
        for job in ("analyze", "analyze-python"):
            with self.subTest(job=job):
                self.reject(f"  {job}:\n", f"  removed-{job}:\n", "independent Java/Kotlin and Python")

    def test_whole_codeql_workflow_cannot_disappear_from_cli_policy(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertTrue(POLICY.validate_workflows(Path(directory), require_codeql=True))

    def test_java_build_cannot_move_before_initialization(self):
        self.reject("      - name: Initialize CodeQL\n",
                    "      - name: Early build\n        run: ./mvnw -B clean verify\n\n"
                    "      - name: Initialize CodeQL\n", "between initialization and analysis")

    def test_java_manual_and_python_no_build_modes_cannot_change(self):
        for mode in ("manual", "none"):
            with self.subTest(mode=mode):
                self.reject(f"build-mode: {mode}", "build-mode: autobuild", "mode, queries")

    def test_security_queries_and_languages_cannot_be_reduced(self):
        for before, after in (("queries: security-extended", "queries: security-and-quality"),
                              ("languages: python", "languages: javascript-typescript"),
                              ("languages: java-kotlin", "languages: python")):
            with self.subTest(before=before):
                self.reject(before, after, "mode, queries")

    def test_java_jdk_build_and_ryuk_procedure_remain_required(self):
        for before in ("run: ./mvnw -B clean verify",
                       "run: python scripts/build-ryuk-candidate.py", "SPRING_PROFILES_ACTIVE: test"):
            with self.subTest(before=before):
                self.reject(before, "removed: true", "full Java 21 Maven verification")

    def test_java_setup_rejects_unreviewed_references(self):
        for revision in UNREVIEWED_SETUP_JAVA_REVISIONS:
            with self.subTest(revision=revision):
                self.reject(f"actions/setup-java@{SETUP_JAVA_SHA}",
                            f"actions/setup-java@{revision}", "reviewed unconditional Temurin Java 21 setup")

    def test_java_setup_rejects_unreviewed_inputs(self):
        for before, after in (
            ("distribution: temurin", "distribution: zulu"),
            ("java-version: '21'", "java-version: '25'"),
            ("          cache: maven", "          java-package: jre"),
            ("          cache: maven\n", ""),
            ("          cache: maven\n", "          cache: maven\n          mvn-plugin-repositories: custom\n"),
            ("          problem-matcher: true\n", ""),
            ("problem-matcher: true", "problem-matcher: false"),
            ("problem-matcher: true", "problem-matcher: ${{ true }}"),
            ("        with:\n", "        if: false\n        with:\n"),
            ("        with:\n", "        continue-on-error: true\n        with:\n"),
        ):
            with self.subTest(setting=after):
                self.reject(before, after, "reviewed unconditional Temurin Java 21 setup")

    def test_java_setup_and_readback_precede_codeql_initialization(self):
        setup = self.workflow.index("      - name: Set up Java 21\n")
        readback = self.workflow.index("      - name: Verify Java 21 runtime and compiler\n")
        init = self.workflow.index("      - name: Initialize CodeQL\n")
        ryuk = self.workflow.index("      - name: Build reviewed unpublished Ryuk candidate\n")
        for missing, workflow in (
            ("setup", self.workflow[:setup] + self.workflow[readback:]),
            ("readback", self.workflow[:readback] + self.workflow[init:]),
        ):
            with self.subTest(missing=missing):
                errors = self.validate(workflow)
                self.assertTrue(any("reviewed unconditional Temurin Java 21 setup" in error
                                    for error in errors), errors)
        workflow = (self.workflow[:setup] + self.workflow[init:ryuk]
                    + self.workflow[setup:init] + self.workflow[ryuk:])
        errors = self.validate(workflow)
        self.assertTrue(any("between initialization and analysis" in error for error in errors), errors)

    def test_java_readback_and_single_setup_are_required(self):
        self.reject("          compiler=$(javac -version 2>&1)\n", "", "runtime and compiler readback")
        self.reject("      - name: Initialize CodeQL\n",
                    f"      - uses: 'actions/setup-java@{SETUP_JAVA_SHA}'\n"
                    "      - name: Initialize CodeQL\n", "reviewed unconditional Temurin Java 21 setup")

    def test_pull_request_target_cannot_be_introduced(self):
        self.reject("  pull_request:", "  pull_request_target:", "triggers")

    def test_master_push_pr_schedule_and_dispatch_cannot_disappear(self):
        for before in ("  push:", "  pull_request:", "  schedule:", "  workflow_dispatch:", "      - master"):
            with self.subTest(before=before):
                self.reject(before, "  removed:", "triggers")

    def test_persisted_checkout_credentials_fail(self):
        self.reject("persist-credentials: false", "persist-credentials: true", "persist-credentials")

    def test_permissions_cannot_be_broadened_or_sarif_disabled(self):
        for before, after in (("contents: read", "contents: write"),
                              ("security-events: write", "security-events: read"),
                              ("upload: always", "upload: never")):
            with self.subTest(before=before):
                self.reject(before, after, "least privilege")
        self.reject("      security-events: write\n", "      security-events: write\n      id-token: write\n",
                    "least privilege")
        self.reject("permissions:\n  contents: read\n", "permissions:\n  contents: read\n  id-token: write\n",
                    "default workflow permissions")

    def test_java_and_python_uploads_remain_distinct(self):
        self.reject("category: /language:python", "category: /language:java-kotlin", "distinct processed SARIF")
        self.reject("      - name: Analyze with CodeQL\n",
                    "      - name: Analyze with CodeQL\n        with:\n          category: /language:python\n",
                    "existing SARIF category")

    def test_python_extraction_and_processed_upload_are_required(self):
        for before in ("python scripts/validate-codeql-python-coverage.py", "git ls-files -z -- '*.py'",
                       "wait-for-processing: true", "name: python-codeql-evidence", "if-no-files-found: error",
                       "bqrs decode --format=json --entities=string,url"):
            with self.subTest(before=before):
                self.reject(before, "removed: true", "source-extraction evidence")

    def test_job_cannot_be_skipped_or_given_privileged_services(self):
        for extra in ("    if: false", "    needs: analyze", "    container: ubuntu:latest",
                      "    services:", "    secrets: inherit"):
            with self.subTest(extra=extra):
                self.reject("  analyze-python:\n", "  analyze-python:\n" + extra + "\n", "unconditional and isolated")

    def test_source_filters_and_query_suppression_cannot_hide_owned_files(self):
        for extra in ("          source-root: scripts", "          config-file: reduced.yml",
                      "          paths-ignore: scripts", "          skip-queries: true"):
            with self.subTest(extra=extra):
                self.reject("          languages: python\n", "          languages: python\n" + extra + "\n",
                            "coverage cannot be restricted")

    def test_python_database_population_cannot_execute_candidate_code(self):
        for command in ("python scripts/build-ryuk-candidate.py", "./mvnw -B clean verify", "pip install -r requirements.txt"):
            with self.subTest(command=command):
                self.reject("      - name: Initialize Python CodeQL\n",
                            "      - name: Unreviewed execution\n        run: " + command +
                            "\n\n      - name: Initialize Python CodeQL\n", "must not build")

    def test_pr_sha_and_dispatch_checkout_semantics_remain_required(self):
        self.reject("github.event.pull_request.head.sha", "github.sha", "permissions and checkout")


class PagesWorkflowPolicyTest(unittest.TestCase):
    WORKFLOW = SCRIPT.parents[1] / ".github/workflows/ci.yml"
    PAGES_NAME = "github-pages-${{ github.run_attempt }}"
    BUILD_ID = "${{ needs.build.outputs.api-docs-site-id || 'missing' }}"

    def setUp(self):
        self.workflow = self.WORKFLOW.read_text()

    def validate(self, contents):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ci.yml"
            path.write_text(contents, encoding="utf-8")
            return POLICY.validate_workflows(Path(directory))

    def reject(self, before, after, diagnostic, job=None):
        if job:
            match = job.search(self.workflow)
            self.assertIn(before, match[0])
            changed = self.workflow[:match.start()] + match[0].replace(before, after, 1) + self.workflow[match.end():]
        else:
            self.assertIn(before, self.workflow)
            changed = self.workflow.replace(before, after, 1)
        errors = self.validate(changed)
        self.assertTrue(any(diagnostic in error for error in errors), errors)

    def test_pages_uses_build_id_and_one_attempt_name(self):
        self.assertIn(f"PAGES_ARTIFACT_NAME: {self.PAGES_NAME}", self.workflow)
        self.assertIn(f"artifact-ids: {self.BUILD_ID}", self.workflow)
        self.assertEqual([], self.validate(self.workflow))

    def test_static_pages_name_is_rejected(self):
        self.reject(self.PAGES_NAME, "github-pages", "Pages attempt name")

    def test_pages_upload_and_deploy_must_share_the_name(self):
        for key in ("name", "artifact_name"):
            with self.subTest(key=key):
                self.reject(f"          {key}: ${{{{ env.PAGES_ARTIFACT_NAME }}}}\n",
                            f"          {key}: other-${{{{ github.run_attempt }}}}\n",
                            "Pages action sequence and inputs")

    def test_missing_build_or_pages_artifact_identity_is_rejected(self):
        for line in (f"          artifact-ids: {self.BUILD_ID}\n",
                     "          name: ${{ env.PAGES_ARTIFACT_NAME }}\n",
                     "          artifact_name: ${{ env.PAGES_ARTIFACT_NAME }}\n"):
            with self.subTest(line=line.strip()):
                self.reject(line, "", "Pages action sequence and inputs")
        self.reject("      api-docs-site-id: ${{ steps.api-docs-site.outputs.artifact-id }}\n",
                    "", "Pages build artifact provenance")

    def test_build_artifact_is_qualified_and_unique_even_on_a_full_rerun(self):
        self.reject("name: api-docs-site-${{ github.run_attempt }}", "name: api-docs-site",
                    "Pages build artifact provenance")
        self.reject("github.event.pull_request.head.sha || github.sha", "github.ref",
                    "Pages build artifact provenance", job=POLICY.BUILD_JOB)
        self.reject(self.BUILD_ID, "${{ needs.build.outputs.api-docs-site-id }}",
                    "Pages action sequence and inputs")

    def test_pages_requires_master_push_and_successful_build(self):
        for line in ("    if: github.event_name == 'push' && github.ref == 'refs/heads/master'\n",
                     "    needs: build\n"):
            with self.subTest(line=line.strip()):
                self.reject(line, "", "Pages master push and build dependency")
        self.reject("  deploy-pages:\n", "  removed-pages:\n", "exactly one Pages deployment job")

    def test_pages_rejects_expanded_permissions(self):
        self.reject("      pages: write\n", "      pages: write\n      actions: write\n",
                    "Pages permissions and deployment environment")

    def test_pages_rejects_disabled_failure_handling(self):
        for key in ("continue-on-error", '"continue-on-error"'):
            with self.subTest(key=key):
                self.reject("    needs: build\n", f"    needs: build\n    {key}: true\n",
                            "Pages master push and build dependency")
        self.reject("        id: deployment\n", "        id: deployment\n        continue-on-error: true\n",
                    "Pages action sequence and inputs")
        self.reject("        id: deployment\n", "        id: deployment\n        if: always()\n",
                    "Pages action sequence and inputs")

    def test_pages_requires_digest_errors_to_fail_the_job(self):
        self.reject("          digest-mismatch: error\n", "          digest-mismatch: warn\n",
                    "Pages action sequence and inputs", job=POLICY.PAGES_JOB)

    def test_pages_policy_accepts_quoted_values_and_comments(self):
        revised = self.workflow.replace("      pages: write", '      pages: "write" # deployment access')
        revised = revised.replace(f"PAGES_ARTIFACT_NAME: {self.PAGES_NAME}",
                                  f'PAGES_ARTIFACT_NAME: "{self.PAGES_NAME}"')
        self.assertEqual([], self.validate(revised))

    def test_pages_upload_runs_once_per_attempt(self):
        self.reject("    needs: build\n", "    needs: build\n    strategy:\n      matrix:\n        copy: [1, 2]\n",
                    "Pages master push and build dependency")


class GitHubActionsPolicyTest(unittest.TestCase):
    def validate(self, contents, filename="fixture.yml"):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / filename
            path.write_text(contents, encoding="utf-8")
            return POLICY.validate_workflows(Path(directory))

    def workflow(self, reference, extra=""):
        return f"jobs:\n  test:\n    steps:\n      - uses: {reference}\n{extra}"

    def java21_steps(self, suite_name, *, maven_cache):
        setup = (
            "      - name: Set up Java 21\n"
            f"        uses: actions/setup-java@{SETUP_JAVA_SHA} # v6.3.0\n"
            "        with:\n"
            "          distribution: temurin\n"
            "          java-version: '21'\n"
            "          problem-matcher: true\n"
        )
        if maven_cache:
            setup += "          cache: maven\n"
        suite = f"      - name: {suite_name}\n        shell: bash\n        run: |\n"
        suite += "".join(f"          {line}\n" for line in (*POLICY.JAVA21_CHECKS, POLICY.FULL_POLICY_SUITE))
        return setup + "\n", suite + "\n"

    def ci_workflow(self, ref, container_ref=POLICY.TRIVY_SOURCE_REF):
        dependency_review = (
            "  dependency-review:\n"
            "    if: github.event_name == 'pull_request'\n"
            "    steps:\n"
            "      - name: Checkout candidate source\n"
            f"        uses: actions/checkout@{SHA}\n"
            "        with:\n"
            "          ref: ${{ github.event.pull_request.head.sha }}\n"
            "          persist-credentials: false\n"
            "      - name: Checkout exact protected-base source\n"
            f"        uses: actions/checkout@{SHA}\n"
            "        with:\n"
            "          repository: ${{ github.event.pull_request.base.repo.full_name }}\n"
            "          ref: ${{ github.event.pull_request.base.sha }}\n"
            "          path: target/dependency-review-base\n"
            "          persist-credentials: false\n"
            "      - name: Validate dependency-review provenance\n"
            "        env:\n"
            "          BASE_REPOSITORY: ${{ github.event.pull_request.base.repo.full_name }}\n"
            "          BASE_SHA: ${{ github.event.pull_request.base.sha }}\n"
            "          HEAD_SHA: ${{ github.event.pull_request.head.sha }}\n"
            "        run: |\n"
            "          test \"$BASE_REPOSITORY\" = \"${{ github.repository }}\"\n"
            "          test \"$(git -C target/dependency-review-base rev-parse HEAD)\" = \"$BASE_SHA\"\n"
            "          test \"$(git rev-parse HEAD)\" = \"$HEAD_SHA\"\n"
            "      - name: Review dependency changes\n"
            f"        uses: actions/dependency-review-action@{DEPENDENCY_REVIEW_SHA}\n"
            "        with:\n"
            "          fail-on-severity: high\n"
            "          fail-on-scopes: runtime, development, unknown\n"
            "          license-check: false\n"
            "          show-openssf-scorecard: false\n"
        )
        build_java = "".join(self.java21_steps("Test CI policy tooling", maven_cache=True))
        container_java = "".join(self.java21_steps("Test component-aware vulnerability policy", maven_cache=False))
        production = PagesWorkflowPolicyTest.WORKFLOW.read_text()
        producer = production[production.index("  trivy-candidate:\n"):production.index("  build:\n")]
        handoff = production[production.index("      - name: Check Trivy producer handoff\n"):
                             production.index("      - name: Validate live protected-master policy\n")]
        build = self.workflow(
            f"actions/checkout@{SHA}",
            "        with:\n"
            "          persist-credentials: false\n"
            f"          ref: {POLICY.TRIVY_SOURCE_REF}\n"
            f"{handoff}"
            "      - name: Validate live protected-master policy\n"
            "        run: python scripts/validate-master-protection.py --repository \"${{ github.repository }}\"\n"
            f"{build_java}"
            "      - name: Validate documentation consistency\n"
            "        run: python scripts/validate-documentation.py\n"
            "      - name: Upload static API docs site\n"
            "        id: api-docs-site\n"
            "        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9\n"
            "        with:\n"
            "          name: api-docs-site-${{ github.run_attempt }}\n"
            "          path: target/generated-docs/site/**\n"
            "          if-no-files-found: error\n"
            "  container-security:\n"
            "    needs: trivy-candidate\n"
            "    steps:\n"
            "      - name: Checkout\n"
            f"        uses: actions/checkout@{SHA}\n"
            "        with:\n"
            "          persist-credentials: false\n"
            f"          ref: {container_ref}\n"
            f"{handoff}"
            f"{container_java}"
            "      - name: Checkout protected-master OpenAPI baseline source\n"
            "        if: github.event_name == 'pull_request'\n"
            f"        uses: actions/checkout@{SHA}\n"
            "        with:\n"
            "          repository: ${{ github.event.pull_request.base.repo.full_name }}\n"
            "          ref: ${{ github.event.pull_request.base.sha }}\n"
            "          path: target/openapi-baseline-source\n"
            "          persist-credentials: false\n"
            "      - name: Generate protected-master OpenAPI baseline\n"
            "        if: github.event_name == 'pull_request'\n"
            "        env:\n"
            "          BASE_SHA: ${{ github.event.pull_request.base.sha }}\n"
            "          SPRING_PROFILES_ACTIVE: test\n"
            "        run: echo generate\n"
            "      - name: Enforce Flyway rolling-compatibility decision boundary\n"
            "        if: github.event_name == 'pull_request'\n"
            "        env:\n"
            "          BASE_REPOSITORY: ${{ github.event.pull_request.base.repo.full_name }}\n"
            "          BASE_SHA: ${{ github.event.pull_request.base.sha }}\n"
            "        run: |\n"
            "          test \"$BASE_REPOSITORY\" = \"${{ github.repository }}\"\n"
            "          test \"$(git -C target/openapi-baseline-source rev-parse HEAD)\" = \"$BASE_SHA\"\n"
            "          python scripts/validate_migration_compatibility.py \\\n"
            "            --base target/openapi-baseline-source \\\n"
            "            --candidate .\n",
        ).removeprefix("jobs:\n").replace(
            "  test:\n", "  build:\n    needs: trivy-candidate\n    outputs:\n"
            "      api-docs-site-id: ${{ steps.api-docs-site.outputs.artifact-id }}\n", 1
        )
        _, pages_header, pages = production.partition("\n  deploy-pages:\n")
        workflow = "permissions:\n  contents: read\njobs:\n" + dependency_review + producer + build
        return workflow + (
            "  restore-pr-scope:\n"
            "    if: github.event_name == 'pull_request'\n"
            "    outputs:\n"
            "      run_restore: ${{ steps.scope.outputs.run_restore }}\n"
            "    steps:\n"
            "      - name: Checkout candidate source for restore scope detection\n"
            f"        uses: actions/checkout@{SHA}\n"
            "        with:\n"
            "          persist-credentials: false\n"
            "          fetch-depth: 0\n"
            "          ref: ${{ github.event.pull_request.head.sha }}\n"
            "      - name: Determine whether the PR affects restore execution\n"
            "        id: scope\n"
            "        env:\n"
            "          BASE_SHA: ${{ github.event.pull_request.base.sha }}\n"
            "          HEAD_SHA: ${{ github.event.pull_request.head.sha }}\n"
            "        run: |\n"
            "          python scripts/restore_pr_scope.py \\\n"
            "            --base-sha \"$BASE_SHA\" \\\n"
            "            --head-sha \"$HEAD_SHA\"\n"
            "  restore-rehearsal:\n"
            "    needs: restore-pr-scope\n"
            "    if: always() && (github.event_name == 'push' || github.event_name == 'schedule' || github.event_name == 'workflow_dispatch' || (github.event_name == 'pull_request' && needs.restore-pr-scope.outputs.run_restore == 'true'))\n"
            "    steps:\n"
            "      - name: Checkout restore rehearsal source\n"
            f"        uses: actions/checkout@{SHA}\n"
            "        with:\n"
            "          persist-credentials: false\n"
            f"          ref: {ref}\n"
            "      - name: Run synthetic PostgreSQL logical restore rehearsal\n"
            "        run: ./scripts/restore-rehearsal.sh\n"
            "      - name: Run historical-forward PostgreSQL restore rehearsal\n"
            "        run: ./scripts/historical-forward-restore-rehearsal.sh\n"
        ) + pages_header + pages

    def assert_rejects_java21_prerequisite(self, replace):
        contents = (SCRIPT.parents[1] / ".github/workflows/ci.yml").read_text()
        for job_id, suite_name in (("build", "Test CI policy tooling"),
                                   ("container-security", "Test component-aware vulnerability policy")):
            with self.subTest(job=job_id):
                setup, suite = self.java21_steps(suite_name, maven_cache=job_id == "build")
                self.assertIn(setup + suite, contents)
                changed = replace(setup, suite)
                self.assertNotEqual(setup + suite, changed)
                errors = self.validate(contents.replace(setup + suite, changed, 1), "ci.yml")
                self.assertTrue(any(f"{job_id} requires reviewed unconditional Temurin Java 21 setup"
                                    in error for error in errors), errors)

    def test_reviewed_ci_configures_java21_before_both_policy_suites(self):
        self.assertEqual(f"actions/setup-java@{SETUP_JAVA_SHA}", POLICY.JAVA21_SETUP)
        contents = (SCRIPT.parents[1] / ".github/workflows/ci.yml").read_text()
        self.assertEqual([], self.validate(contents, "ci.yml"))

    def test_rejects_missing_java_setup(self):
        self.assert_rejects_java21_prerequisite(lambda setup, suite: suite)

    def test_rejects_duplicate_java_setup(self):
        self.assert_rejects_java21_prerequisite(lambda setup, suite: setup + setup + suite)

    def test_rejects_java_setup_after_policy_suite(self):
        self.assert_rejects_java21_prerequisite(lambda setup, suite: suite + setup)

    def test_rejects_wrong_java_feature_version(self):
        self.assert_rejects_java21_prerequisite(
            lambda setup, suite: setup.replace("java-version: '21'", "java-version: '25'") + suite)

    def test_rejects_unreviewed_distribution_or_setup_action(self):
        self.assert_rejects_java21_prerequisite(
            lambda setup, suite: setup.replace("distribution: temurin", "distribution: zulu") + suite)
        for revision in UNREVIEWED_SETUP_JAVA_REVISIONS:
            with self.subTest(revision=revision):
                self.assert_rejects_java21_prerequisite(
                    lambda setup, suite: setup.replace(SETUP_JAVA_SHA, revision) + suite)

    def test_rejects_conditional_or_ineffective_java_setup(self):
        for before, after in (("        with:\n", "        if: false\n        with:\n"),
                              ("        with:\n", "        continue-on-error: true\n        with:\n"),
                              ("          distribution: temurin\n",
                               "          distribution: temurin\n          java-package: jre\n"),
                              ("          distribution: temurin\n",
                               "          distribution: temurin\n          set-default: false\n")):
            with self.subTest(setting=after.strip()):
                self.assert_rejects_java21_prerequisite(
                    lambda setup, suite: setup.replace(before, after) + suite)

    def test_rejects_changed_java_cache_or_new_maven_settings(self):
        def change_cache(setup, suite):
            cache = "          cache: maven\n"
            if cache in setup:
                return setup.replace(cache, "") + suite
            return setup.rstrip() + "\n" + cache + "\n" + suite

        self.assert_rejects_java21_prerequisite(change_cache)
        for setting in ("mvn-server-repository-origins", "mvn-plugin-repositories", "mvn-mirrors"):
            with self.subTest(setting=setting):
                self.assert_rejects_java21_prerequisite(
                    lambda setup, suite: setup.rstrip() + f"\n          {setting}: custom\n\n" + suite)

    def test_rejects_missing_or_incorrect_java_problem_matcher(self):
        for matcher in ("", "          problem-matcher: false\n", "          problem-matcher: ${{ true }}\n"):
            with self.subTest(matcher=matcher):
                self.assert_rejects_java21_prerequisite(
                    lambda setup, suite: setup.replace("          problem-matcher: true\n", matcher) + suite)

    def test_rejects_missing_java_home_runtime_or_compiler_readback(self):
        for readback in POLICY.JAVA21_CHECKS[1:]:
            with self.subTest(readback=readback):
                self.assert_rejects_java21_prerequisite(
                    lambda setup, suite: setup + suite.replace(f"          {readback}\n", ""))

    def test_accepts_external_action_pinned_to_full_sha(self):
        self.assertEqual([], self.validate(self.workflow(f"owner/action@{SHA}")))

    def test_rejects_mutable_major_tag(self):
        self.assertTrue(self.validate(self.workflow("owner/action@v4")))

    def test_rejects_release_tag(self):
        self.assertTrue(self.validate(self.workflow("owner/action@v4.2.2")))

    def test_rejects_branch(self):
        self.assertTrue(self.validate(self.workflow("owner/action@main")))

    def test_rejects_short_sha(self):
        self.assertTrue(self.validate(self.workflow("owner/action@0123456")))

    def test_allows_local_action(self):
        self.assertEqual([], self.validate(self.workflow("./.github/actions/example")))

    def test_rejects_checkout_without_disabled_credentials(self):
        violations = self.validate(self.workflow(f"actions/checkout@{SHA}"))
        self.assertIn("persist-credentials: false", violations[0])

    def test_accepts_checkout_with_disabled_credentials(self):
        workflow = self.workflow(
            f"actions/checkout@{SHA}",
            "        with:\n          persist-credentials: false\n",
        )
        self.assertEqual([], self.validate(workflow))

    def test_reports_workflow_filename_and_offending_action(self):
        violations = self.validate(self.workflow("owner/action@main"), "named.yaml")
        self.assertIn("named.yaml", violations[0])
        self.assertIn("owner/action@main", violations[0])

    def test_scans_yml_and_yaml_files(self):
        with tempfile.TemporaryDirectory() as directory:
            workflows = Path(directory)
            (workflows / "one.yml").write_text(
                self.workflow("owner/one@main"), encoding="utf-8"
            )
            (workflows / "two.yaml").write_text(
                self.workflow("owner/two@main"), encoding="utf-8"
            )
            violations = POLICY.validate_workflows(workflows)
        self.assertEqual(2, len(violations))
        self.assertTrue(any("one.yml" in violation for violation in violations))
        self.assertTrue(any("two.yaml" in violation for violation in violations))

    def test_ignores_action_like_text_in_run_block(self):
        workflow = "jobs:\n  test:\n    steps:\n      - run: |\n          uses: image@example:tag\n"
        self.assertEqual([], self.validate(workflow))

    def test_container_security_checkout_preserves_event_ref_semantics(self):
        expression = POLICY.TRIVY_SOURCE_REF
        restore_expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        self.assertEqual([], self.validate(self.ci_workflow(restore_expression, expression), "ci.yml"))

        refs = {
            "schedule": ("protected-master-event-sha", "protected-master-event-sha"),
            "workflow_dispatch": ("selected-ref-event-sha", "selected-ref-event-sha"),
            "pull_request": ("merge-event-sha", "candidate-head-sha"),
            "push": ("protected-push-event-sha", "protected-push-event-sha"),
        }
        for event_name, (github_sha, expected) in refs.items():
            with self.subTest(event_name=event_name):
                self.assertEqual(
                    expected,
                    POLICY.resolve_container_security_checkout_ref(
                        expression, event_name, github_sha, "candidate-head-sha"
                    ),
                )

    def test_rejects_container_security_checkout_that_anchors_dispatch_to_master(self):
        expression = (
            "${{ (github.event_name == 'schedule' || "
            "github.event_name == 'workflow_dispatch') && 'master' || github.ref }}"
        )
        restore_expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        violations = self.validate(self.ci_workflow(restore_expression, expression), "ci.yml")
        self.assertTrue(any("workflow_dispatch" in violation for violation in violations))

    def test_restore_rehearsal_preserves_event_and_candidate_ref_semantics(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        self.assertEqual([], self.validate(self.ci_workflow(expression), "ci.yml"))
        refs = {
            "schedule": "master",
            "pull_request": "candidate-sha",
            "workflow_dispatch": "refs/heads/selected",
            "push": "refs/heads/master",
        }
        for event_name, expected in refs.items():
            with self.subTest(event_name=event_name):
                self.assertEqual(expected, POLICY.resolve_restore_checkout_ref(
                    expression, event_name, "refs/heads/selected" if event_name == "workflow_dispatch" else "refs/heads/master", "candidate-sha"
                ))

    def test_rejects_unconditional_restore_rehearsal_on_pull_requests(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression).replace(
            "needs.restore-pr-scope.outputs.run_restore == 'true'",
            "github.event_name == 'pull_request'",
        )
        violations = self.validate(workflow, "ci.yml")
        self.assertTrue(any("restore-relevant PRs" in violation for violation in violations))

    def test_rejects_shallow_restore_scope_detection(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression).replace("          fetch-depth: 0\n", "")
        violations = self.validate(workflow, "ci.yml")
        self.assertTrue(any("complete immutable base/head history" in violation for violation in violations))

    def test_rejects_restore_scope_detection_using_mutable_base_ref(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression).replace(
            "BASE_SHA: ${{ github.event.pull_request.base.sha }}",
            "BASE_SHA: ${{ github.base_ref }}",
        )
        violations = self.validate(workflow, "ci.yml")
        self.assertTrue(any("complete immutable base/head history" in violation for violation in violations))

    def test_rejects_workflow_without_read_only_default_permissions(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression).replace("permissions:\n  contents: read\n", "")
        violations = self.validate(workflow, "ci.yml")
        self.assertTrue(any("default workflow permissions" in violation for violation in violations))

    def test_rejects_build_without_live_master_protection_validation(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression).replace(
            "      - name: Validate live protected-master policy\n"
            "        run: python scripts/validate-master-protection.py --repository \"${{ github.repository }}\"\n",
            "",
        )
        violations = self.validate(workflow, "ci.yml")
        self.assertTrue(any("live protected-master policy" in violation for violation in violations))

    def test_build_requires_one_unconditional_read_only_documentation_check(self):
        workflow = PagesWorkflowPolicyTest.WORKFLOW.read_text()
        name = "      - name: Validate documentation consistency\n"
        command = "        run: python scripts/validate-documentation.py\n"
        step = name + command
        self.assertIn(step, workflow)
        self.assertEqual([], self.validate(workflow, "ci.yml"))
        for label, replacement in (
            ("missing", ""),
            ("duplicate", step * 2),
            ("condition", name + "        if: false\n" + command),
            ("allowed failure", name + "        continue-on-error: true\n" + command),
            ("write", step.replace("validate-documentation.py", "validate-documentation.py --write")),
        ):
            with self.subTest(label=label):
                violations = self.validate(workflow.replace(step, replacement), "ci.yml")
                self.assertTrue(any("unconditional read-only documentation check" in error for error in violations))

    def test_dependency_review_requires_exact_release_identity(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression)
        self.assertEqual([], self.validate(workflow, "ci.yml"))
        for rejected_ref in ("a1d282b36b6f3519aa1f3fc636f609c47dddb294", "v5", "v5.0.1",
                             DEPENDENCY_REVIEW_SHA[:7], SHA):
            with self.subTest(ref=rejected_ref):
                violations = self.validate(workflow.replace(DEPENDENCY_REVIEW_SHA, rejected_ref), "ci.yml")
                self.assertTrue(any("dependency review" in violation for violation in violations))

    def test_rejects_dependency_review_without_exact_base_and_head_provenance(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression)
        for before, after in (
            ("repository: ${{ github.event.pull_request.base.repo.full_name }}", "repository: ${{ github.repository }}"),
            ("ref: ${{ github.event.pull_request.base.sha }}", "ref: ${{ github.base_ref }}"),
            ("ref: ${{ github.event.pull_request.head.sha }}", "ref: ${{ github.head_ref }}"),
            ('          test "$(git -C target/dependency-review-base rev-parse HEAD)" = "$BASE_SHA"\n', ""),
            ('          test "$(git rev-parse HEAD)" = "$HEAD_SHA"\n', ""),
        ):
            with self.subTest(setting=before):
                violations = self.validate(workflow.replace(before, after, 1), "ci.yml")
                self.assertTrue(any("dependency review" in violation for violation in violations))

    def test_rejects_weakened_dependency_review_severity_or_scopes(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression)
        for before, after in (
            ("fail-on-severity: high", "fail-on-severity: critical"),
            ("fail-on-scopes: runtime, development, unknown", "fail-on-scopes: runtime, unknown"),
        ):
            with self.subTest(setting=after):
                violations = self.validate(workflow.replace(before, after), "ci.yml")
                self.assertTrue(any("dependency review" in violation for violation in violations))

    def test_rejects_dependency_review_license_policy(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression).replace(
            "license-check: false", "license-check: true"
        )
        violations = self.validate(workflow, "ci.yml")
        self.assertTrue(any("license policy disabled" in violation for violation in violations))

    def test_rejects_restore_rehearsal_without_historical_forward_scenario(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression).replace(
            "      - name: Run historical-forward PostgreSQL restore rehearsal\n"
            "        run: ./scripts/historical-forward-restore-rehearsal.sh\n",
            "",
        )
        violations = self.validate(workflow, "ci.yml")
        self.assertTrue(any("both repository-owned restore scripts" in violation for violation in violations))

    def test_rejects_restore_rehearsal_schedule_from_candidate_ref(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression).replace(
            f"          ref: {expression}\n      - name: Run synthetic PostgreSQL logical restore rehearsal",
            "          ref: ${{ github.ref }}\n      - name: Run synthetic PostgreSQL logical restore rehearsal",
        )
        violations = self.validate(workflow, "ci.yml")
        self.assertTrue(any("restore-rehearsal checkout" in violation for violation in violations))

    def test_rejects_openapi_baseline_checkout_from_candidate_ref(self):
        workflow = self.ci_workflow("${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}")
        workflow = workflow.replace(
            "ref: ${{ github.event.pull_request.base.sha }}",
            "ref: ${{ github.event.pull_request.head.sha }}",
        )
        violations = self.validate(workflow, "ci.yml")
        self.assertTrue(any("OpenAPI baseline checkout" in violation for violation in violations))

    def test_rejects_openapi_baseline_generation_without_test_profile(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression).replace(
            "          SPRING_PROFILES_ACTIVE: test\n", ""
        )
        violations = self.validate(workflow, "ci.yml")
        self.assertTrue(any("canonical test Spring profile" in violation for violation in violations))

    def test_rejects_openapi_baseline_generation_with_different_profile(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression).replace(
            "SPRING_PROFILES_ACTIVE: test", "SPRING_PROFILES_ACTIVE: default"
        )
        violations = self.validate(workflow, "ci.yml")
        self.assertTrue(any("canonical test Spring profile" in violation for violation in violations))

    def test_rejects_missing_flyway_compatibility_boundary(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression)
        start = workflow.index("      - name: Enforce Flyway rolling-compatibility decision boundary\n")
        end = workflow.index("  restore-pr-scope:\n", start)
        violations = self.validate(workflow[:start] + workflow[end:], "ci.yml")
        self.assertTrue(any("Flyway compatibility policy" in violation for violation in violations))

    def test_rejects_flyway_compatibility_against_mutable_base(self):
        expression = "${{ github.event_name == 'schedule' && 'master' || github.event_name == 'pull_request' && github.sha || github.ref }}"
        workflow = self.ci_workflow(expression).replace(
            "BASE_SHA: ${{ github.event.pull_request.base.sha }}\n",
            "BASE_SHA: ${{ github.base_ref }}\n",
        )
        violations = self.validate(workflow, "ci.yml")
        self.assertTrue(any("Flyway compatibility policy" in violation for violation in violations))


class TrivyWorkflowPolicyTest(unittest.TestCase):
    def setUp(self):
        self.workflow = PagesWorkflowPolicyTest.WORKFLOW.read_text()

    def test_both_consumers_share_exact_id_and_producer_success_contract(self):
        self.assertEqual([], POLICY.validate_trivy_handoff(self.workflow))
        for name, next_job in (("build", "docker-validation"), ("container-security", "deploy-pages")):
            prefix, header, rest = self.workflow.partition(f"  {name}:\n")
            body, footer, suffix = rest.partition(f"  {next_job}:\n")
            for old, new in (
                ("    needs: trivy-candidate\n", ""),
                (POLICY.TRIVY_SOURCE_REF, "${{ github.ref }}"),
                ("needs.trivy-candidate.result", "'success'"),
                ("needs.trivy-candidate.outputs.handoff", "github.run_attempt"),
                ("          artifact-ids: ${{ steps.trivy-handoff.outputs.artifact-ids || 'missing' }}",
                 "          pattern: trivy-candidate-*"),
                ("          digest-mismatch: error\n", "          digest-mismatch: warn\n"),
                ("          path: .tmp/trivy-downloads\n",
                 "          path: .tmp/trivy-downloads\n          run-id: 12345\n"),
                ("--expected-chunks", "--directory"),
            ):
                with self.subTest(job=name, input=old):
                    self.assertIn(old, body)
                    changed = prefix + header + body.replace(old, new, 1) + footer + suffix
                    errors = POLICY.validate_trivy_handoff(changed)
                    self.assertTrue(any(f"Trivy handoff in {name}" in error for error in errors), errors)

    def test_producer_cannot_publish_early_or_take_ids_from_another_slot(self):
        for old, new in (
            ("        id: trivy-handoff\n        env:\n          TRIVY_COLLECTION_ID:",
             "        id: trivy-handoff\n        if: always()\n        env:\n          TRIVY_COLLECTION_ID:"),
            ("steps.payload-11.outputs.artifact-id", "steps.payload-10.outputs.artifact-id"),
            ("trivy-candidate-collection-attempt-${{ github.run_attempt }}", "trivy-candidate-collection"),
            ("trivy-candidate-payload-01-attempt-${{ github.run_attempt }}", "trivy-candidate-payload-01"),
            ("      handoff: ${{ steps.trivy-handoff.outputs.handoff }}\n", ""),
        ):
            with self.subTest(input=old):
                self.assertIn(old, self.workflow)
                self.assertTrue(POLICY.validate_trivy_handoff(self.workflow.replace(old, new, 1)))

    def test_failure_uploads_require_available_evidence_and_success_uploads_are_mandatory(self):
        mandatory = (
            "Upload Trivy candidate collection evidence", "Upload Ryuk compatibility evidence",
            "Upload build-tool security evidence", "Upload unpublished Ryuk candidate proof",
            "Upload actual image scanner compatibility", "Upload builder security evidence",
            "Upload auxiliary container evidence before policy", "Upload auxiliary Ryuk image payload",
            "Upload auxiliary container policy decision",
        )
        for name in mandatory:
            with self.subTest(upload=name):
                body = self.workflow.split(f"      - name: {name}\n", 1)[1].split("\n\n", 1)[0]
                self.assertIn("always() && (success() || hashFiles(", body)
                self.assertIn("!= '')", body)
                self.assertIn("if-no-files-found: error", body)
                paths = body.split("\n          path: ", 1)[1].splitlines()
                paths = [paths[0]] if paths[0] != "|" else [
                    line.strip() for line in paths[1:] if line.startswith("            ")]
                for path in paths:
                    self.assertIn(repr(path), body.split("        uses:", 1)[0])
        body = self.workflow.split("      - name: Upload builder policy decision\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn("always() && hashFiles('.tmp/container-security/builder/policy-result.json') != ''", body)
        self.assertIn("if-no-files-found: warn", body)


if __name__ == "__main__":
    unittest.main()
