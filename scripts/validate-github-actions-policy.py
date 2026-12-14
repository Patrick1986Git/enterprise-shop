#!/usr/bin/env python3
"""Validate immutable GitHub Action references and checkout credential handling."""

import argparse
import re
import sys
from pathlib import Path


FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
USES_LINE = re.compile(r"^(?P<indent>\s*)-?\s*uses:\s*(?P<value>[^#]+?)(?:\s+#.*)?$")
BLOCK_SCALAR = re.compile(r"^(?P<indent>\s*)[^#\n]+:\s*[>|][+-]?\s*(?:#.*)?$")
WITH_LINE = re.compile(r"^(?P<indent>\s*)with:\s*(?:#.*)?$")
PERSIST_LINE = re.compile(
    r"^(?P<indent>\s*)persist-credentials:\s*(?P<value>[^#]+?)(?:\s+#.*)?$"
)
CONTAINER_SECURITY_JOB = re.compile(
    r"(?ms)^  container-security:\s*$\n(?P<body>.*?)(?=^  [A-Za-z0-9_-]+:\s*$|\Z)"
)
RESTORE_REHEARSAL_JOB = re.compile(
    r"(?ms)^  restore-rehearsal:\s*$\n(?P<body>.*?)(?=^  [A-Za-z0-9_-]+:\s*$|\Z)"
)
RESTORE_PR_SCOPE_JOB = re.compile(
    r"(?ms)^  restore-pr-scope:\s*$\n(?P<body>.*?)(?=^  [A-Za-z0-9_-]+:\s*$|\Z)"
)
CHECKOUT_STEP = re.compile(
    r"(?ms)^      - name: Checkout\s*$\n(?P<body>.*?)(?=^      - |\Z)"
)
CHECKOUT_REF = re.compile(r"(?m)^          ref:\s*(?P<value>.+?)\s*$")
TRIVY_SOURCE_REF = "${{ github.event.pull_request.head.sha || github.sha }}"
RESTORE_CHECKOUT_REF = re.compile(
    r"^\$\{\{\s*github\.event_name\s*==\s*(['\"])schedule\1\s*&&\s*"
    r"(['\"])master\2\s*\|\|\s*github\.event_name\s*==\s*(['\"])pull_request\3\s*&&\s*"
    r"github\.sha\s*\|\|\s*github\.ref\s*\}\}$"
)
OPENAPI_BASELINE_CHECKOUT = re.compile(
    r"(?ms)^      - name: Checkout protected-master OpenAPI baseline source\s*$\n"
    r"(?P<body>.*?)(?=^      - |\Z)"
)
OPENAPI_BASELINE_GENERATION = re.compile(
    r"(?ms)^      - name: Generate protected-master OpenAPI baseline\s*$\n"
    r"(?P<body>.*?)(?=^      - |\Z)"
)
MIGRATION_COMPATIBILITY = re.compile(
    r"(?ms)^      - name: Enforce Flyway rolling-compatibility decision boundary\s*$\n"
    r"(?P<body>.*?)(?=^      - |\Z)"
)
DEPENDENCY_REVIEW_JOB = re.compile(
    r"(?ms)^  dependency-review:\s*$\n(?P<body>.*?)(?=^  [A-Za-z0-9_-]+:\s*$|\Z)"
)
BUILD_JOB = re.compile(
    r"(?ms)^  build:\s*$\n(?P<body>.*?)(?=^  [A-Za-z0-9_-]+:\s*$|\Z)"
)
PAGES_JOB = re.compile(
    r"(?ms)^  deploy-pages:\s*$\n(?P<body>.*?)(?=^  [A-Za-z0-9_-]+:\s*$|\Z)"
)
TRIVY_PRODUCER_JOB = re.compile(
    r"(?ms)^  trivy-candidate:\s*$\n(?P<body>.*?)(?=^  [A-Za-z0-9_-]+:\s*$|\Z)"
)
JAVA21_SETUP = "actions/setup-java@d1374f8ac74474200d16ef8ecee22c7ae7a51880"
FULL_POLICY_SUITE = "python -m unittest discover -s scripts/tests -p 'test_*.py'"
DOCUMENTATION_CHECK = {"name": "Validate documentation consistency", "run": "python scripts/validate-documentation.py"}
JAVA21_CHECKS = (
    "set -euo pipefail",
    'test "$(command -v java)" -ef "$JAVA_HOME/bin/java"',
    'test "$(command -v javac)" -ef "$JAVA_HOME/bin/javac"',
    "runtime=$(java -version 2>&1)",
    "compiler=$(javac -version 2>&1)",
    "printf '%s\\n' \"$runtime\" \"$compiler\"",
    """[[ "$runtime" == 'openjdk version "21.'* && "$compiler" == 'javac 21.'* ]]""",
)
CODEQL_SHA = "819595899d1cfe1cc8699600736abce75d59edb3"
CODEQL_JOB = re.compile(
    r"(?ms)^  (?P<id>analyze(?:-python)?):\s*$\n(?P<body>.*?)(?=^  [A-Za-z0-9_-]+:\s*$|\Z)"
)


def validate_codeql_workflow(path):
    """Protect the reviewed independent source-analysis and execution boundaries."""
    contents = path.read_text(encoding="utf-8")
    errors = []
    triggers = ("on:\n  pull_request:\n    branches:\n      - master\n  push:\n"
                "    branches:\n      - master\n  schedule:\n    - cron: \"37 3 * * 3\"\n"
                "  workflow_dispatch:")
    if triggers not in contents or "pull_request_target" in contents:
        errors.append("CodeQL must retain PR/master push, schedule and explicit dispatch triggers")
    defaults = re.findall(r"(?m)^permissions:\n((?:  \S[^\n]*\n)+)", contents)
    if defaults != ["  contents: read\n"]:
        errors.append("CodeQL default workflow permissions must remain contents: read")
    matches = list(CODEQL_JOB.finditer(contents))
    jobs = {match['id']: match['body'] for match in matches}
    job_ids = re.findall(r"(?m)^  ([A-Za-z0-9_-]+):\s*$", contents.split("jobs:\n", 1)[-1])
    if len(matches) != 2 or job_ids != ["analyze", "analyze-python"]:
        errors.append("CodeQL requires independent Java/Kotlin and Python jobs")
    reviewed_actions = [f"github/codeql-action/{action}@{CODEQL_SHA}" for action in ("init", "analyze")]
    for job_id, body in jobs.items():
        language = "python" if job_id == "analyze-python" else "java-kotlin"
        mode = "none" if language == "python" else "manual"
        required = (f"          languages: {language}\n", f"          build-mode: {mode}\n",
                    "          queries: security-extended\n",
                    "    permissions:\n      contents: read\n      security-events: write\n",
                    "          persist-credentials: false\n",
                    "          ref: ${{ github.event_name == 'schedule' && 'master' || "
                    "github.event.pull_request.head.sha || github.ref }}\n")
        step_actions = [fields.get("uses") or "" for fields, _ in workflow_steps(body)]
        codeql_actions = [action for action in step_actions if action.lower().startswith("github/codeql-action/")]
        if codeql_actions != reviewed_actions or any(item not in body for item in required):
            errors.append(f"CodeQL {language} must retain reviewed action, mode, queries, permissions and checkout")
        if re.search(r"(?m)^\s+(?:if|needs|container|services|secrets):", body):
            errors.append(f"CodeQL {language} must remain unconditional and isolated")
        if re.search(r"(?m)^\s+(?:config|config-file|source-root|paths|paths-ignore|packs|skip-queries):", body):
            errors.append(f"CodeQL {language} source and security query coverage cannot be restricted")
        permissions = re.findall(r"(?m)^    permissions:\n((?:      \S[^\n]*\n)+)", body)
        upload = re.findall(r"(?m)^          upload: *([^\n#]+)", body)
        if (permissions != ["      contents: read\n      security-events: write\n"]
                or any(value.strip() != "always" for value in upload)):
            errors.append(f"CodeQL {language} must execute and upload with least privilege")
        if language == "java-kotlin":
            java_readback = "Verify Java 21 runtime and compiler"
            if not java21_precedes_step(body, java_readback, maven_cache=True):
                errors.append("CodeQL Java/Kotlin requires reviewed unconditional Temurin Java 21 setup "
                              "immediately before runtime and compiler readback")
            if any(item not in body for item in (
                    "run: python scripts/build-ryuk-candidate.py",
                    "run: ./mvnw -B clean verify", "DOCKER_HOST: unix:///var/run/docker.sock",
                    "SPRING_PROFILES_ACTIVE: test")):
                errors.append("CodeQL Java/Kotlin requires reviewed Ryuk and full Java 21 Maven verification")
            procedure = ("- name: Checkout\n", f"- name: {java_readback}\n",
                         f"uses: github/codeql-action/init@{CODEQL_SHA}",
                         "run: python scripts/build-ryuk-candidate.py", "run: ./mvnw -B clean verify",
                         f"uses: github/codeql-action/analyze@{CODEQL_SHA}")
            positions = [body.find(item) for item in procedure]
            if any(position < 0 for position in positions) or positions != sorted(positions):
                errors.append("CodeQL Java/Kotlin must verify Java after checkout and before initialization, "
                              "and populate its database between initialization and analysis")
            if re.search(r"(?m)^\s+category:", body):
                errors.append("CodeQL Java/Kotlin must preserve its existing SARIF category")
        else:
            if any(item not in body for item in (
                    "          category: /language:python\n", "          upload: always\n",
                    "          wait-for-processing: true\n",
                    "git ls-files -z -- '*.py'", "python scripts/validate-codeql-python-coverage.py",
                    "bqrs decode --format=json --entities=string,url",
                    "          name: python-codeql-evidence\n", "          if-no-files-found: error\n")):
                errors.append("CodeQL Python requires distinct processed SARIF and complete source-extraction evidence")
            steps = re.split(r"(?m)^      - ", body)[1:]
            scan = next((i for i, step in enumerate(steps) if f"uses: github/codeql-action/analyze@{CODEQL_SHA}" in step), len(steps))
            actions = re.findall(r"(?m)^        uses: ([^@\s]+)@", body)
            if (any(re.search(r"(?m)^        run:", step) for step in steps[:scan + 1])
                    or actions != ["actions/checkout", "github/codeql-action/init",
                                   "github/codeql-action/analyze", "actions/upload-artifact"]
                    or any(token in body for token in ("docker", "mvnw", "pip ", "secrets.", "sudo "))):
                errors.append("CodeQL Python must not build, install dependencies or execute repository code for extraction")
    return [f"{path}: {error}" for error in errors]


def workflow_files(workflows_dir):
    return sorted((*workflows_dir.glob("*.yml"), *workflows_dir.glob("*.yaml")))


def action_references(path):
    """Yield (line number, action reference, step indent, lines) outside block scalars."""
    lines = path.read_text(encoding="utf-8").splitlines()
    block_indent = None
    for line_number, line in enumerate(lines, start=1):
        indent = len(line) - len(line.lstrip())
        if block_indent is not None:
            if not line.strip() or indent > block_indent:
                continue
            block_indent = None
        block_match = BLOCK_SCALAR.match(line)
        if block_match:
            block_indent = len(block_match.group("indent"))
            continue
        uses_match = USES_LINE.match(line)
        if uses_match:
            value = uses_match.group("value").strip().strip("'\"")
            yield line_number, value, len(uses_match.group("indent")), lines


def checkout_persists_credentials(lines, uses_line_number, uses_indent):
    with_indent = None
    for line in lines[uses_line_number:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if indent < uses_indent or (indent == uses_indent and line.lstrip().startswith("- ")):
            break
        with_match = WITH_LINE.match(line)
        if with_match and indent >= uses_indent:
            with_indent = indent
            continue
        if with_indent is not None:
            if indent <= with_indent:
                with_indent = None
                continue
            persist_match = PERSIST_LINE.match(line)
            if persist_match and persist_match.group("value").strip().strip("'\"") == "false":
                return True
    return False


def container_security_checkout_ref(path):
    """Return the validated container-security checkout expression, when present."""
    contents = path.read_text(encoding="utf-8")
    job_match = CONTAINER_SECURITY_JOB.search(contents)
    if not job_match:
        return None
    checkout_match = CHECKOUT_STEP.search(job_match.group("body"))
    if not checkout_match:
        return None
    ref_match = CHECKOUT_REF.search(checkout_match.group("body"))
    return ref_match.group("value").strip() if ref_match else None


def restore_rehearsal_checkout_ref(path):
    contents = path.read_text(encoding="utf-8")
    job_match = RESTORE_REHEARSAL_JOB.search(contents)
    if not job_match:
        return None
    checkout_match = CHECKOUT_STEP.search(job_match.group("body").replace(
        "- name: Checkout restore rehearsal source", "- name: Checkout"
    ))
    if not checkout_match:
        return None
    ref_match = CHECKOUT_REF.search(checkout_match.group("body"))
    return ref_match.group("value").strip() if ref_match else None


def resolve_container_security_checkout_ref(expression, event_name, github_sha, pr_head_sha=None):
    """Resolve the immutable event source for the scanner and its consumers."""
    if expression != TRIVY_SOURCE_REF:
        raise ValueError("unsupported container-security checkout ref expression")
    if event_name == "pull_request":
        if not pr_head_sha:
            raise ValueError("missing immutable pull-request head SHA")
        return pr_head_sha
    return github_sha


def resolve_restore_checkout_ref(expression, event_name, github_ref, github_sha):
    """Resolve the protected schedule, immutable PR candidate, and selected-ref policy."""
    if not expression or not RESTORE_CHECKOUT_REF.fullmatch(expression):
        raise ValueError("unsupported restore-rehearsal checkout ref expression")
    if event_name == "schedule":
        return "master"
    if event_name == "pull_request":
        return github_sha
    return github_ref


def java21_precedes_step(body, step_name, *, maven_cache, commands=()):
    steps = [step.strip() for step in re.split(r"(?m)^      - ", body)[1:]]
    setup = re.compile(
        r"name: Set up Java 21\n"
        rf"        uses: {re.escape(JAVA21_SETUP)}(?:[ \t]+#[^\n]*)?\n"
        r"        with:\n"
        r"          distribution: temurin\n"
        r"          java-version: '21'\n"
        r"          problem-matcher: true"
        + (r"\n          cache: maven" if maven_cache else "")
    )
    readback = [
        f"name: {step_name}",
        "        shell: bash",
        "        run: |",
        *(f"          {line}" for line in (*JAVA21_CHECKS, *commands)),
    ]
    setup_steps = [i for i, step in enumerate(steps)
                   if step.startswith("name: Set up Java 21\n")
                   or re.search(r"(?im)^(?:        )?uses:[ \t]*['\"]?actions/setup-java@", step)]
    readback_steps = [i for i, step in enumerate(steps)
                      if step.startswith(f"name: {step_name}\n")
                      or any(command in step for command in commands)]
    return (len(setup_steps) == len(readback_steps) == 1
            and setup_steps[0] == readback_steps[0] - 1
            and setup.fullmatch(steps[setup_steps[0]]) is not None
            and steps[readback_steps[0]].splitlines() == readback)


def workflow_fields(body, indent):
    """Read scalar fields of the reviewed block-style workflow mappings."""
    fields = {}
    for key, value in re.findall(rf"(?m)^ {{{indent}}}([^\s:#]+):[ \t]*([^\n]*)$", body):
        key = key.strip("'\"")
        value = re.split(r"(?:^|[ \t]+)#", value, maxsplit=1)[0].strip()
        if len(value) >= 2 and value[0] in "'\"" and value[-1] == value[0]:
            value = value[1:-1]
        fields[key] = value if key not in fields else None
    return fields


def workflow_section(body, indent, key):
    section = re.search(
        rf"(?m)^ {{{indent}}}(?P<quote>['\"]?){key}(?P=quote):[ \t]*(?:#[^\n]*)?\n"
        rf"(?P<body>(?: {{{indent + 2},}}\S[^\n]*\n|[ \t]*(?:#[^\n]*)?\n)*)", body + "\n"
    )
    return workflow_fields(section['body'], indent + 2) if section else {}


def workflow_steps(body):
    steps = re.split(r"(?m)^      - +", body)[1:]
    return [(workflow_fields("        " + step, 8), workflow_section(step, 8, "with")) for step in steps]


def validate_trivy_handoff(contents):
    loader = "python scripts/load-trivy-candidate.py"
    upload = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
    download = "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333"
    checkout = {"persist-credentials": "false", "ref": TRIVY_SOURCE_REF}
    errors = []
    producers = list(TRIVY_PRODUCER_JOB.finditer(contents))
    if len(producers) != 1:
        return ["Trivy handoff requires exactly one producer job"]
    producer = producers[0]["body"]
    steps = workflow_steps(producer)
    if (len(steps) < 15 or steps[0][1] != checkout
            or workflow_fields(producer, 4).get("continue-on-error", "false") != "false"
            or workflow_section(producer, 4, "outputs") != {"handoff": "${{ steps.trivy-handoff.outputs.handoff }}"}
            or set(steps[-1][0]) != {"name", "id", "env", "run"}
            or steps[-1][0]["id"] != "trivy-handoff"
            or steps[-1][0]["run"] != loader + " --publish-handoff .tmp/trivy-candidate/transport.json"):
        errors.append("Trivy handoff must be published as the final step of the successful exact-HEAD producer")
    else:
        publish = re.split(r"(?m)^      - +", producer)[-1]
        outputs = {"TRIVY_COLLECTION_ID": "${{ steps.collection.outputs.artifact-id }}"}
        collection_fields, collection_inputs = steps[-14]
        if (collection_fields.get("id") != "collection" or collection_fields.get("uses") != upload
                or collection_fields.get("continue-on-error", "false") != "false"
                or collection_inputs.get("name") != "trivy-candidate-collection-attempt-${{ github.run_attempt }}"
                or collection_inputs.get("if-no-files-found") != "error" or "overwrite" in collection_inputs):
            errors.append("Trivy handoff requires a mandatory attempt-scoped collection upload")
        for i, (fields, inputs) in enumerate(steps[-13:-1]):
            slot = f"{i:02d}"
            path = f".tmp/trivy-candidate/transport/{slot}"
            outputs[f"TRIVY_PAYLOAD_{slot}"] = "${{ steps.payload-" + slot + ".outputs.artifact-id }}"
            if ({k: v for k, v in fields.items() if k != "name"} != {
                    "id": f"payload-{slot}", "uses": upload, "with": "",
                    "if": f"always() && hashFiles('{path}') != ''"}
                    or inputs != {"name": f"trivy-candidate-payload-{slot}-attempt-" + "${{ github.run_attempt }}",
                                  "path": path, "if-no-files-found": "error", "retention-days": "14"}):
                errors.append(f"Trivy handoff requires the attempt-scoped payload upload for slot {slot}")
        if workflow_section(publish, 8, "env") != outputs:
            errors.append("Trivy handoff must publish only the collection and individual payload upload IDs")

    check_env = {"TRIVY_PRODUCER_RESULT": "${{ needs.trivy-candidate.result }}",
                 "TRIVY_PRODUCER_HANDOFF": "${{ needs.trivy-candidate.outputs.handoff }}"}
    load_env = {"TRIVY_PRODUCER_ATTEMPT": "${{ steps.trivy-handoff.outputs.attempt }}",
                "TRIVY_EXPECTED_CHUNKS": "${{ steps.trivy-handoff.outputs.chunks }}"}
    for name, pattern in (("build", BUILD_JOB), ("container-security", CONTAINER_SECURITY_JOB)):
        job = pattern.search(contents)
        body = job["body"] if job else ""
        steps = workflow_steps(body)
        blocks = re.split(r"(?m)^      - +", body)[1:]
        fields = workflow_fields(body, 4)
        if (len(steps) < 4 or fields.get("needs") != "trivy-candidate"
                or fields.get("continue-on-error", "false") != "false" or steps[0][1] != checkout
                or [{k: v for k, v in fields.items() if k != "name"} for fields, _ in steps[1:4]] != [
                    {"id": "trivy-handoff", "env": "", "run": loader + " --check-handoff"},
                    {"uses": download, "with": ""},
                    {"env": "", "run": loader + ' --producer-attempt "$TRIVY_PRODUCER_ATTEMPT"'
                     ' --expected-chunks "$TRIVY_EXPECTED_CHUNKS"'}]
                or workflow_section(blocks[1], 8, "env") != check_env
                or steps[2][1] != {"artifact-ids": "${{ steps.trivy-handoff.outputs.artifact-ids || 'missing' }}",
                                  "digest-mismatch": "error", "path": ".tmp/trivy-downloads"}
                or workflow_section(blocks[3], 8, "env") != load_env):
            errors.append(f"Trivy handoff in {name} must check the successful producer output, download exact "
                          "same-run IDs with mandatory digests, and validate the producer attempt before loading")
    return errors


def validate_pages_workflow(contents, build):
    errors = []
    jobs = list(PAGES_JOB.finditer(contents))
    if len(jobs) != 1:
        return ["CI must define exactly one Pages deployment job"]

    body = jobs[0]['body']
    job = workflow_fields(body, 4)
    condition = (job.get("if") or "").removeprefix("${{").removesuffix("}}").split()
    master_push = "github.event_name == 'push' && github.ref == 'refs/heads/master'"
    if (condition != master_push.split() or job.get("needs") not in ("build", "[build]")
            or job.keys() & {"continue-on-error", "strategy"}):
        errors.append("Pages master push and build dependency must be mandatory")
    if (workflow_section(body, 4, "permissions") != {"contents": "read", "pages": "write", "id-token": "write"}
            or workflow_section(body, 4, "environment") != {
                "name": "github-pages", "url": "${{ steps.deployment.outputs.page_url }}"
            } or job.get("permissions") != "" or job.get("environment") != ""):
        errors.append("Pages permissions and deployment environment must match the reviewed boundary")
    if (job.get("env") != "" or workflow_section(body, 4, "env") != {
            "PAGES_ARTIFACT_NAME": "github-pages-${{ github.run_attempt }}"
    }):
        errors.append("Pages attempt name must be defined once at job scope")

    site_path = "target/generated-docs/site"
    name = "${{ env.PAGES_ARTIFACT_NAME }}"
    steps = workflow_steps(body)
    for fields, _ in steps:
        fields.pop("name", None)
    if steps != [
        ({"uses": "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333", "with": ""},
         {"artifact-ids": "${{ needs.build.outputs.api-docs-site-id || 'missing' }}",
          "path": site_path, "digest-mismatch": "error"}),
        ({"uses": "actions/configure-pages@45bfe0192ca1faeb007ade9deae92b16b8254a0d"}, {}),
        ({"uses": "actions/upload-pages-artifact@fc324d3547104276b827a68afc52ff2a11cc49c9", "with": ""},
         {"name": name, "path": site_path}),
        ({"uses": "actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346", "id": "deployment", "with": ""},
         {"artifact_name": name}),
    ]:
        errors.append("Pages action sequence and inputs must retain exact artifact identity and fail-closed digest validation")

    build_steps = workflow_steps(build)
    producers = [(fields, inputs) for fields, inputs in build_steps if fields.get("id") == "api-docs-site"]
    if (not build_steps or not (build_steps[0][0].get("uses") or "").startswith("actions/checkout@")
            or build_steps[0][0].keys() - {"name", "uses", "with"} or build_steps[0][0].get("with") != ""
            or build_steps[0][1] != {"persist-credentials": "false", "ref": TRIVY_SOURCE_REF}
            or workflow_section(build, 4, "outputs").get("api-docs-site-id") !=
                "${{ steps.api-docs-site.outputs.artifact-id }}"
            or len(producers) != 1):
        errors.append("Pages build artifact provenance requires the exact push source and successful build upload ID")
    else:
        fields, inputs = producers[0]
        fields.pop("name", None)
        if (fields != {"id": "api-docs-site", "uses": "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
                       "with": ""}
                or inputs != {"name": "api-docs-site-${{ github.run_attempt }}", "path": f"{site_path}/**",
                              "if-no-files-found": "error"}):
            errors.append("Pages build artifact provenance requires the reviewed attempt-scoped site upload")
    return errors


def validate_maven_snapshot_workflow(contents):
    errors = []
    if (workflow_section(contents, 0, "permissions") != {"contents": "read"}
            or len(re.findall(r"(?m)^\s*['\"]?permissions['\"]?\s*:", contents)) != 1
            or "secrets." in contents or "github.token" in contents):
        errors.append("Maven snapshot must have only contents: read and no credential inputs")

    header, _, body = contents.partition("\n    steps:\n")
    reviewed_header = (
        "name: Maven dependency snapshot\n\n"
        "on:\n  pull_request:\n    branches:\n      - master\n  push:\n    branches:\n      - master\n\n"
        "permissions:\n  contents: read\n\n"
        "jobs:\n  collect:\n    if: github.repository == 'Patrick1986Git/enterprise-shop'\n"
        "    runs-on: ubuntu-latest\n    timeout-minutes: 12\n    outputs:\n"
        "      artifact-id: ${{ steps.evidence.outputs.artifact-id }}\n"
        "      artifact-digest: ${{ steps.evidence.outputs.artifact-digest }}"
    )
    if header != reviewed_header:
        errors.append("Maven snapshot must retain the reviewed triggers, job condition and artifact outputs")

    expected_steps = [
        ({"uses": "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1", "with": ""},
         {"persist-credentials": "false", "ref": TRIVY_SOURCE_REF}),
        ({"uses": JAVA21_SETUP, "with": ""},
         {"distribution": "temurin", "java-version": "21", "problem-matcher": "true"}),
        ({"run": "python scripts/validate-maven-wrapper.py"}, {}),
        ({"env": "", "run": "|"}, {}),
        ({"id": "evidence", "uses": "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9", "with": ""},
         {"name": "maven-dependency-snapshot-attempt-${{ github.run_attempt }}",
          "path": "${{ runner.temp }}/maven-dependency-snapshot/",
          "if-no-files-found": "error", "retention-days": "14"}),
    ]
    steps = workflow_steps(body)
    if (not body.startswith("      - name: ") or any(not fields.get("name") for fields, _ in steps)
            or [({k: v for k, v in fields.items() if k != "name"}, inputs) for fields, inputs in steps] != expected_steps):
        return errors + ["Maven snapshot must use the reviewed checkout, Java 21, Wrapper check, collection and upload steps"]

    blocks = re.split(r"(?m)^      - +", body)[1:]
    collector_env = {"EXPECTED_HEAD": TRIVY_SOURCE_REF,
                     "HEAD_REPOSITORY_ID": "${{ github.event.pull_request.head.repo.id || github.repository_id }}"}
    if workflow_section(blocks[3], 8, "env") != collector_env:
        errors.append("Maven snapshot collection requires the exact checkout SHA and head repository bindings")

    blocks[3], _, command_block = blocks[3].partition("\n        run: |\n")
    commands = (
        *JAVA21_CHECKS,
        'dir="$RUNNER_TEMP/maven-dependency-snapshot"',
        'mkdir "$dir"',
        "./mvnw -B -ntp validate dependency:tree -Dverbose=true -DoutputType=text -Dtokens=standard \\",
        '  -DoutputEncoding=UTF-8 -DappendOutput=false -DoutputFile="$dir/maven-tree.txt"',
        "./mvnw -B -ntp dependency:tree -Dverbose=true -DoutputType=json \\",
        '  -DoutputEncoding=UTF-8 -DappendOutput=false -DoutputFile="$dir/maven-tree.json"',
        "./mvnw -B -ntp dependency:list -DincludeScope=test -Dmdep.outputScope=true \\",
        "  -DoutputAbsoluteArtifactFilename=false -DoutputEncoding=UTF-8 -DappendOutput=false \\",
        '  -DoutputFile="$dir/maven-list.txt"',
        'python scripts/maven_dependency_snapshot.py "$dir"',
    )
    if command_block.rstrip("\n") != "\n".join(f"          {command}" for command in commands):
        errors.append("Maven snapshot must run only the reviewed collection commands")

    # Reject fields in YAML syntax outside the scalar reader's reviewed block style.
    expected_lines = [1 + len(fields) + len(inputs) for fields, inputs in expected_steps]
    expected_lines[3] += len(collector_env) - 1
    for block, count in zip(blocks, expected_lines, strict=True):
        if sum(bool(line.strip()) and not line.lstrip().startswith("#") for line in block.splitlines()) != count:
            errors.append("Maven snapshot steps must contain only the reviewed fields")
            break
    return errors


def validate_workflows(workflows_dir, require_codeql=False):
    violations = []
    if require_codeql and not (workflows_dir / "codeql.yml").is_file():
        violations.append(f"{workflows_dir}: required Java/Kotlin and Python CodeQL workflow is missing")
    for path in workflow_files(workflows_dir):
        for line_number, reference, uses_indent, lines in action_references(path):
            if reference.startswith("./"):
                continue
            action, separator, revision = reference.rpartition("@")
            if not separator or not action or not FULL_SHA.fullmatch(revision):
                violations.append(
                    f"{path}:{line_number}: external action must use a full 40-character "
                    f"lowercase commit SHA: {reference}"
                )
                continue
            if action.lower() == "actions/checkout" and not checkout_persists_credentials(
                lines, line_number, uses_indent
            ):
                violations.append(
                    f"{path}:{line_number}: {reference} must explicitly set "
                    "persist-credentials: false"
                )
        if path.name == "codeql.yml":
            violations.extend(validate_codeql_workflow(path))
        if path.name == "maven-dependency-snapshot.yml":
            contents = path.read_text(encoding="utf-8")
            violations.extend(f"{path}: {error}" for error in validate_maven_snapshot_workflow(contents))
        if path.name == "ci.yml":
            contents = path.read_text(encoding="utf-8")
            if not re.search(r"(?m)^permissions:\s*$\n  contents: read\s*$", contents):
                violations.append(f"{path}: default workflow permissions must remain contents: read")
            build = BUILD_JOB.search(contents)
            violations.extend(f"{path}: {error}" for error in validate_pages_workflow(
                contents, build['body'] if build else ""))
            violations.extend(f"{path}: {error}" for error in validate_trivy_handoff(contents))
            if (not build or
                    'python scripts/validate-master-protection.py --repository "${{ github.repository }}"'
                    not in build.group("body")):
                violations.append(
                    f"{path}: required build job must validate the live protected-master policy"
                )
            documentation_steps = [
                fields for fields, _ in workflow_steps(build["body"] if build else "")
                if fields.get("name") == DOCUMENTATION_CHECK["name"]
                or "scripts/validate-documentation.py" in (fields.get("run") or "")
            ]
            if documentation_steps != [DOCUMENTATION_CHECK]:
                violations.append(
                    f"{path}: required build job must run exactly one unconditional read-only documentation check"
                )
            for job_id, job, suite_name in (
                ("build", build, "Test CI policy tooling"),
                ("container-security", CONTAINER_SECURITY_JOB.search(contents),
                 "Test component-aware vulnerability policy"),
            ):
                if not job or not java21_precedes_step(
                        job.group("body"), suite_name, maven_cache=job_id == "build",
                        commands=(FULL_POLICY_SUITE,)):
                    violations.append(
                        f"{path}: {job_id} requires reviewed unconditional Temurin Java 21 setup "
                        f"immediately before {suite_name}"
                    )
            dependency_review = DEPENDENCY_REVIEW_JOB.search(contents)
            dependency_review_requirements = (
                "if: github.event_name == 'pull_request'",
                "ref: ${{ github.event.pull_request.head.sha }}",
                "repository: ${{ github.event.pull_request.base.repo.full_name }}",
                "ref: ${{ github.event.pull_request.base.sha }}",
                "path: target/dependency-review-base",
                "persist-credentials: false",
                "BASE_REPOSITORY: ${{ github.event.pull_request.base.repo.full_name }}",
                "BASE_SHA: ${{ github.event.pull_request.base.sha }}",
                "HEAD_SHA: ${{ github.event.pull_request.head.sha }}",
                'test "$BASE_REPOSITORY" = "${{ github.repository }}"',
                "git -C target/dependency-review-base rev-parse HEAD",
                'test "$(git rev-parse HEAD)" = "$HEAD_SHA"',
                "actions/dependency-review-action@bbc44d14a204704ccc493733616cd1e93a0321ec",
                "fail-on-severity: high",
                "fail-on-scopes: runtime, development, unknown",
                "license-check: false",
                "show-openssf-scorecard: false",
            )
            if not dependency_review or any(
                    item not in dependency_review.group("body")
                    for item in dependency_review_requirements):
                violations.append(
                    f"{path}: dependency review must compare the immutable same-repository PR base/head, "
                    "fail for HIGH/CRITICAL findings in every dependency scope, and leave license policy disabled"
                )
            checkout_ref = container_security_checkout_ref(path)
            if checkout_ref != TRIVY_SOURCE_REF:
                violations.append(
                    f"{path}: container-security checkout must use the exact PR head for pull_request "
                    "and the immutable event SHA for schedule, workflow_dispatch and push"
                )
            rehearsal_ref = restore_rehearsal_checkout_ref(path)
            if not rehearsal_ref or not RESTORE_CHECKOUT_REF.fullmatch(rehearsal_ref):
                violations.append(
                    f"{path}: restore-rehearsal checkout must use protected master for schedule "
                    "the immutable candidate SHA for pull requests, and github.ref for protected "
                    "push and explicit workflow_dispatch refs"
                )
            scope = RESTORE_PR_SCOPE_JOB.search(contents)
            scope_requirements = (
                "if: github.event_name == 'pull_request'",
                "run_restore: ${{ steps.scope.outputs.run_restore }}",
                "persist-credentials: false",
                "fetch-depth: 0",
                "ref: ${{ github.event.pull_request.head.sha }}",
                "BASE_SHA: ${{ github.event.pull_request.base.sha }}",
                "HEAD_SHA: ${{ github.event.pull_request.head.sha }}",
                "python scripts/restore_pr_scope.py",
                '--base-sha "$BASE_SHA"',
                '--head-sha "$HEAD_SHA"',
            )
            if not scope or any(item not in scope.group("body") for item in scope_requirements):
                violations.append(
                    f"{path}: restore PR scope detection must use the complete immutable base/head "
                    "history, disable persisted credentials, and publish the repository-owned decision"
                )
            rehearsal = RESTORE_REHEARSAL_JOB.search(contents)
            if (not rehearsal
                    or "needs: restore-pr-scope" not in rehearsal.group("body")
                    or "always()" not in rehearsal.group("body")
                    or "github.event_name == 'push'" not in rehearsal.group("body")
                    or "github.event_name == 'schedule'" not in rehearsal.group("body")
                    or "github.event_name == 'workflow_dispatch'" not in rehearsal.group("body")
                    or "github.event_name == 'pull_request'" not in rehearsal.group("body")
                    or "needs.restore-pr-scope.outputs.run_restore == 'true'" not in rehearsal.group("body")
                    or "run: ./scripts/restore-rehearsal.sh" not in rehearsal.group("body")
                    or "run: ./scripts/historical-forward-restore-rehearsal.sh" not in rehearsal.group("body")):
                violations.append(
                    f"{path}: restore-rehearsal must run for push, schedule, explicit dispatch, and "
                    "restore-relevant PRs, and invoke both repository-owned restore scripts"
                )
            baseline_checkout = OPENAPI_BASELINE_CHECKOUT.search(contents)
            required = (
                "if: github.event_name == 'pull_request'",
                "repository: ${{ github.event.pull_request.base.repo.full_name }}",
                "ref: ${{ github.event.pull_request.base.sha }}",
                "path: target/openapi-baseline-source",
                "persist-credentials: false",
            )
            if not baseline_checkout or any(item not in baseline_checkout.group("body") for item in required):
                violations.append(
                    f"{path}: OpenAPI baseline checkout must be PR-only, use the PR base repository/SHA, "
                    "use the isolated baseline path, and disable persisted credentials"
                )
            baseline_generation = OPENAPI_BASELINE_GENERATION.search(contents)
            if (not baseline_generation
                    or "SPRING_PROFILES_ACTIVE: test" not in baseline_generation.group("body")):
                violations.append(
                    f"{path}: OpenAPI baseline generation must use the canonical test Spring profile"
                )
            compatibility = MIGRATION_COMPATIBILITY.search(contents)
            compatibility_required = (
                "if: github.event_name == 'pull_request'",
                "BASE_REPOSITORY: ${{ github.event.pull_request.base.repo.full_name }}",
                "BASE_SHA: ${{ github.event.pull_request.base.sha }}",
                'test "$BASE_REPOSITORY" = "${{ github.repository }}"',
                "git -C target/openapi-baseline-source rev-parse HEAD",
                "python scripts/validate_migration_compatibility.py",
                "--base target/openapi-baseline-source",
                "--candidate .",
            )
            if not compatibility or any(
                    item not in compatibility.group("body") for item in compatibility_required):
                violations.append(
                    f"{path}: Flyway compatibility policy must fail closed against the exact "
                    "pull-request base repository and SHA"
                )
    return violations


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "workflows_dir",
        nargs="?",
        type=Path,
        default=Path(".github/workflows"),
    )
    args = parser.parse_args()

    violations = validate_workflows(args.workflows_dir, require_codeql=True)
    if violations:
        for violation in violations:
            print(violation, file=sys.stderr)
        return 1
    print(f"GitHub Actions policy passed for {args.workflows_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
