# Testing strategy

Analyzer cache isolation regressions run offline with `python -m unittest discover -s scripts/tests -p 'test_go_analyzer_cache.py'`. They reject persistent cache overlays, module/checksum configuration bypasses and automatic toolchain selection, and execute the gosu entrypoint against an offline poisoned-cache boundary. The focused suite supplements the real authenticated Go cache-substitution probe and exact-head hosted builds; its synthetic Docker boundary is not analyzer provenance evidence.

Auxiliary container governance runs offline with `python -m unittest discover -s scripts/tests -p 'test_auxiliary*.py'`. Dependency-free fixtures prove image census/review, digest/platform/version ownership, HIGH/CRITICAL blocking, fail-closed scanner/database/SBOM/package identity, exception/fixture isolation, scanner self-trust limits and scheduled/read-only exact-head execution. Compressed Go fixtures additionally mutate UPX test/decompression/repeat statuses, both executable hashes, architecture, exact module/compiler/source identities, tool integrity, analysis/execution separation, binary govulncheck and provenance. Candidate regressions additionally cover vulnerable/patched Go, source/binary graph mismatch, unaccepted Docker HIGH findings, rejection of all applicability decisions (including CVE/image leakage, drift and expiry), missing/failed source analysis, daemon reachability, image drift and stale databases. Run them with `python -m unittest discover -s scripts/tests -p 'test_ryuk_candidate*.py'`. The complete scripts policy suite also runs in CI.

Hosted container-security additionally requires actual Hadolint, installed-gosu-version govulncheck, image resolution, raw Trivy evidence, CycloneDX conversion, upstream scanner executable provenance and auxiliary policy decisions. Advisory gates enforce HIGH/CRITICAL policy independently of package readback. CI and Java/Kotlin CodeQL build the exact unpublished Ryuk candidate before Maven. Testcontainers executes its content-addressed local reference. Runtime assertions verify configuration identity and the writable Docker socket, and a post-JVM check verifies cleanup. The official compressed image remains separate comparison evidence. The [CI workflow](../../.github/workflows/ci.yml) schedules fresh supply-chain verification against protected master.

## Local/test password-recovery foundation

PasswordRecoveryTokenTest, PasswordRecoveryChallengeTest and PasswordRecoveryServiceTest cover purpose/format binding,
canonical parsing, the JDK constant-time comparator, exact expiry equality and canonical replacement validation.
PasswordRecoveryFoundationIT uses real PostgreSQL with separate runtime/migration/operator identities. It exercises
both winning race orders, observed advisory waits, rollback/overflow/timeout/deadlock, JWT invalidation, immutable state,
inactive/ADMIN exclusions, runtime privileges and dump/restore invalidation. A test-only memory capture receives raw
material only after commit; assertions never print it. Application/JAR checks prove no recovery bean, mapping or packaged
capture. Existing administrator and JWT tests remain required.

Build the reviewed Ryuk candidate first, then use the normal Java 21 wrapper lifecycle. Focused examples:

```bash
./mvnw -Dtest=PasswordRecoveryTokenTest,PasswordRecoveryChallengeTest,PasswordRecoveryServiceTest test
./mvnw -Dit.test=PasswordRecoveryFoundationIT,AdministratorLifecycleIT,JwtAuthorizationFreshnessIT verify
```

The complete clean verify, JaCoCo, migration/OpenAPI, security and restore gates remain unchanged. Local fixture policy
is not public admission/timing proof or real mail/provider readiness.

## Tooling

### Python and Java/Kotlin CodeQL

The existing Java/Kotlin CodeQL job retains its manual Java 21 Maven verification.
The independent Python CodeQL job performs no-build `security-extended` analysis
of all tracked Python tooling and tests. Its database must actually contain each
tracked source path and identical source bytes; a green job with incomplete
extraction fails acceptance. The separate Python SARIF category, processed upload,
decoded extracted-file query and source inventory are documented in
[the CodeQL security boundary](../operations/container-security.md#repository-owned-codeql-source-analysis).

Run the offline regressions with:

```bash
python -m unittest scripts.tests.test_validate_github_actions_policy scripts.tests.test_validate_codeql_python_coverage
python scripts/validate-github-actions-policy.py
python -m unittest discover -s scripts/tests -p 'test_*.py'
```

Workflow mutations reject removal of either language, changed build procedures or
queries, disabled/shared uploads, missing extraction evidence, lost schedule/master
triggers, privileged triggers, conditional jobs, changed checkout identities,
unreviewed actions, broadened permissions and Python database-population commands.
Extraction fixtures reject empty/partial query results, archived-but-unextracted
files, source changes, unsafe paths and future tracked files missing from analysis.
They use local temporary fixtures and no external network. Hosted acceptance still
requires real extraction, query execution and SARIF processing on the exact final
HEAD for both languages, plus every existing CI/application/security gate. Finding
counts are review evidence; they are not a guarantee of vulnerability absence.

The permanent required-status fixtures use an independent literal eight-context
expectation and exercise all 256 subsets, accepting only the complete eight with
GitHub Actions integration `15368`. The old seven-check set without `Analyze
Python` is explicitly rejected. Every context's rename, duplication, incorrect or
missing integration, additional contexts and weakened protection controls remain
negative cases. See the
[required protected-master checks](../operations/container-security.md#required-protected-master-checks).
Run `python -m unittest scripts.tests.test_validate_master_protection` offline.
The compressed Go suite additionally verifies independent helper and collector
validation against the reviewed official Ryuk policy, rejection before network
access, deliberate future version adoption, fixed HTTPS request hosts/scope and
response-byte/subject integrity with network mocked:
`python -m unittest scripts.tests.test_auxiliary_compressed_go`.

- Follow the [Java build version and Maven Wrapper distribution](../architecture/overview.md#technology-pins) for repeatable local and CI commands.
- CI and Java/Kotlin CodeQL use `SPRING_PROFILES_ACTIVE=test` and the Maven `clean verify` lifecycle.
- Before local `clean verify`, follow [reviewed Ryuk preparation](../operations/local-development.md#maven-and-testcontainers-verification). `./mvnw test` can run without candidate preparation. CI and Java/Kotlin CodeQL rebuild and analyze the [reviewed Ryuk candidate](../../.github/security/ryuk/candidate.json) using its pinned toolchain. Offline regressions preserve prior advisory evidence and check the current candidate policy.
- The test stack includes JUnit Jupiter, AssertJ, Mockito, Spring MVC test support, Spring Security test support, Testcontainers PostgreSQL, Flyway test support, and ArchUnit. Persistence integration tests start isolated PostgreSQL containers independently of Compose and its role bootstrap.

Mockito static mocking is used in service tests, including Stripe SDK entry points. The build config starts tests with Mockito as an explicit `-javaagent` to avoid JDK 21+ dynamic self-attach warnings and keep execution compatible with stricter future JDK defaults.

## Repository compiler-warning policy

`RepositoryCompilerWarningPolicyTest` enforces repository-owned deprecated API use (including APIs marked for removal) and unchecked casts, conversions, invocations, and generic varargs warnings in production and test Java sources. Surefire runs the policy during the existing `test` and `verify` lifecycle in CI and CodeQL. Reproduce it locally under a Java 21 JDK with:

```bash
./mvnw -B -Dtest=RepositoryCompilerWarningPolicyRegressionTest,RepositoryCompilerWarningPolicyTest test
SPRING_PROFILES_ACTIVE=test ./mvnw -B clean verify
```

The ordinary Maven compilation and its MapStruct and Hibernate processors remain unchanged. After they produce the real application, test classes, mappers, and metamodels, the policy uses the public Java compiler API for one additional source audit with `-Xlint:deprecation,unchecked`. It uses Surefire's actual resolved classpath and compiles into a temporary directory without loading or replacing the resulting classes. Processing is not repeated in this audit; the original Maven compilation continues to run both processors and display their diagnostics. This adds a compilation pass, not another application build or test-suite execution. Maven Compiler Plugin's normal logging retains source locations and human messages but discards javac diagnostic codes, so it cannot supply this structured ownership evidence without a compiler extension or fragile log parsing.

The source inventory executes Git through a validated absolute path, defaulting to `/usr/bin/git` on the Linux CI/CodeQL runners. If Git is installed elsewhere, pass `-DcompilerWarningPolicy.gitExecutable=/absolute/path/to/git` to Maven. Relative, missing, non-executable, and directory paths fail closed; the policy does not search the current directory or `PATH` for a command.

The policy reads diagnostic kinds, codes, and source URIs directly from javac, checks successful completion and a parse event for every inventoried source, rejects source changes during the audit, and fails on missing, malformed, unstructured, or summary-only evidence. Java 21's `compiler.warn.prob.found.req` wrapper is reviewed for unchecked casts/conversions alongside `compiler.warn.unchecked.*` and the two deprecated-use codes; executable fixtures prove casts, assignments, raw member calls, generic arrays/varargs, and deprecated use in both source roots. The warning limit is raised so external diagnostics cannot exhaust javac's default warning budget. New packages under either source root are discovered automatically; Java files outside `src/main/java` and `src/test/java`, or source-tree symlinks, require an explicit ownership-policy review rather than being silently omitted. Only root `.git` and `target` are excluded from filesystem source discovery. A separate NUL-delimited `git ls-files` inventory must also be covered completely, so forcibly tracking Java under build/generated output cannot bypass ownership enforcement; missing Git evidence fails closed.

Generated sources under `target/generated-sources` and `target/generated-test-sources`, processor Messager diagnostics (even when they name a repository element), dependency/classpath annotation noise, Maven/plugin/repository metadata messages, and JVM/toolchain warnings are outside this source policy. Maven logs are never policy input. Other lint families, including raw types and serialization identifiers, are not enabled by the contract. A global `-Xlint:all -Werror` would conflate those unrelated families with the reviewed warnings; even narrow `-Werror` rejects generated-source warnings without an ownership boundary. Regression fixtures prove that distinction without committing Java warning debt into repository source.

A new framework deprecation at a repository call site must be migrated to its supported replacement with equivalent behavior and focused regression coverage. Do not suppress the warning, widen the diagnostic exclusions, disable processors, or change dependency versions merely to satisfy this policy. When adding a source root or changing the toolchain/compiler diagnostic model, update the ownership contract and its negative fixtures explicitly. `-DskipTests` and selecting unrelated tests omit this Surefire policy; the authoritative merge gates continue to require the complete `clean verify` lifecycle.

## Surefire XML suite counts

In the historical Surefire 3.5.6 qualification, Maven ran all 25 tests in `CartServiceImplTest` but the XML suite declared 24. The JUnit Platform provider uses the enclosing class as the report source for nested tests. Surefire counts method signatures within that source, so the two nested `shouldCreateCartWhenMissing` methods shared one counter entry. The XML still contained both result elements with their respective nested classnames, and Maven's execution summary counted both tests.

The cart tests use operation-prefixed method names so their signatures are distinct within the suite. A focused rerun reports 25 executions, 25 declared tests and 25 testcase elements. Changing display names alone cannot resolve this collision. When investigating retained reports, compare suite attributes with the actual testcase and outcome elements and the corresponding Maven phase summary. Treat each parameterized or repeated invocation as its own testcase record.

Apache Surefire tracks the underlying report identity change in [apache/maven-surefire#3418](https://github.com/apache/maven-surefire/pull/3418), which carries JUnit Platform unique IDs into aggregation. Recheck this case during future Surefire qualification.

## Coverage reporting

JaCoCo measures which production bytecode instructions, lines, and branches execute during the Maven test lifecycle. Both the Surefire unit/service/WebMvc/repository test phase and the Failsafe `*IT.java` integration-test phase, including Testcontainers PostgreSQL paths, contribute to one `target/jacoco.exec` execution-data file. The agent uses append mode, so a later fork or test phase adds its probes instead of replacing coverage recorded by the first phase. No project-specific coverage exclusions are configured.

JaCoCo's `prepare-agent` goal populates the existing `argLine` property. Surefire and Failsafe resolve that value with Maven's late `@{argLine}` syntax and then add the existing explicit Mockito `-javaagent`; consequently both agents are present without replacing or duplicating the Mockito agent.

Run the complete suite and structural report validation locally with:

```bash
SPRING_PROFILES_ACTIVE=test ./mvnw -B clean verify
python scripts/validate-jacoco-report.py \
  --github-summary /tmp/jacoco-summary.md
```

Enforce the checked-in non-regression policy locally with:

```bash
python scripts/validate-jacoco-report.py \
  --policy .github/coverage/jacoco-baseline.json
```

Run all dependency-free policy-tool unit tests locally with:

```bash
python -m unittest discover -s scripts/tests -p 'test_*.py'
```

Hosted CI runs this suite after checkout and before Java setup and Maven verification. The unit tests exercise malformed policy/report inputs and exact-regression scenarios, while the later end-to-end steps exercise the real generated JaCoCo report against the checked-in policy. Both layers are necessary and neither replaces the other. Schema validation enforces an auditable shape for the policy's `source` provenance block without making a runtime GitHub API call to verify the referenced run.

The Maven `verify` lifecycle generates the reviewable HTML report at `target/site/jacoco/index.html`, machine-readable XML at `target/site/jacoco/jacoco.xml`, and CSV at `target/site/jacoco/jacoco.csv`. CI validates their identity and structure, prints deterministic line and branch totals to the workflow log and job summary, and publishes only these three files as the `jacoco-coverage-report` artifact for 14 days. The artifact upload precedes the blocking policy step, so after a gate failure a reviewer can download `jacoco-coverage-report` from the failed workflow run's **Artifacts** section and inspect all three reports.

`.github/coverage/jacoco-baseline.json` is the single authoritative, version-controlled source for the current LINE and BRANCH covered and missed counters and for their source pull request, workflow, workflow run number, and `master` commit SHA. Read the current exact baseline and provenance directly from that policy file; permanent narrative documentation does not duplicate these mutable values.

For each metric, the gate requires `current_covered / current_total >= baseline_covered / baseline_total`. It evaluates that fraction exactly as `current_covered * baseline_total >= baseline_covered * current_total`, using integer cross multiplication rather than binary floating point, rounded strings, or truncated basis points. The percentages shown in logs and summaries use deterministic `ROUND_HALF_UP` formatting and are display-only: two distinct exact fractions can display the same percentage, so a below-baseline fraction still fails even when both display identically to two decimals. The covered and missed counters in the JSON policy are authoritative.

Every intentional baseline ratchet remains a separately reviewed pull request backed by successful post-merge `master` CI evidence and green CI and CodeQL on the ratchet proposal. After a successful `CI` push run on the current `master` head, the dedicated `Propose JaCoCo baseline ratchet` workflow retrieves that run's HTML/XML/CSV artifact, validates the reports, resolves exactly one merged pull request for the squash SHA, and compares both exact fractions with the checked-in policy. It does nothing when both fractions are equal, fails closed if either fraction regresses or provenance is ambiguous, and creates or replaces the single `automation/jacoco-baseline-ratchet` proposal only when at least one fraction is strictly higher and neither is lower. Counter changes that preserve both exact ratios are therefore a no-op.

The proposal workflow is intentionally separate from ordinary CI. It is triggered through `workflow_run` only for a successful in-repository `push` run of `CI` on `master`; the workflow definition and proposal script come from the protected default branch, not from the triggering revision or a pull request. It re-fetches and revalidates the source run through the GitHub API, verifies the downloaded artifact ZIP against GitHub's advertised SHA-256 before extraction, and rechecks that the candidate is still the live `master` head before preparation, before commit, and before its lease-protected branch update. Its one job alone receives `actions: write`, `contents: write`, and `pull-requests: write`: those permissions create/update the dedicated non-protected branch and PR and explicitly dispatch the existing CI and CodeQL workflows on the proposal head.

GitHub's current `GITHUB_TOKEN` recursion rules distinguish event types. A token-authenticated ordinary push does not start another workflow, while `workflow_dispatch` and `repository_dispatch` always do. A token-authenticated PR open, synchronize, or reopen does create `pull_request` workflow runs, but leaves them approval-required until a writer approves them. The proposal therefore explicitly dispatches CI and CodeQL on its exact branch head so required checks start without waiting for approval. Approval-required PR-event runs may also be visible and can duplicate verification if a maintainer approves them; they are not relied upon for the required-check path. Avoiding that pending/duplicate possibility would require a different credential or weaker trigger design, so the automation retains the safer ephemeral `GITHUB_TOKEN` and explicit dispatch. Ordinary `pull_request` CI remains read-only, all checkouts keep persisted credentials disabled, no `pull_request_target` workflow is used, and no PAT or long-lived secret is introduced.

The repository must keep the GitHub Actions setting that permits `GITHUB_TOKEN` to create and approve pull requests enabled; approval is not used, but GitHub gates PR creation with that setting. The active `master` ruleset remains the enforcement boundary: the automation never pushes to `master`, never bypasses protection, never enables auto-merge, and cannot merge the proposal. The deterministic PR body records the source SHA and PR, CI run number/ID, artifact ID/digest, previous and candidate counters, and exact cross-product proof. The generated commit is constrained to `.github/coverage/jacoco-baseline.json`; the source run, rather than the proposal PR's later CI, remains baseline provenance. Maintainers still inspect this evidence and decide whether to squash merge. No project-specific exclusions, package thresholds, or external coverage service are introduced. Coverage remains supporting execution evidence; it does not prove assertion quality, behavior correctness, or adequate edge-case testing.

## Current test categories

| Category | Current coverage examples |
| --- | --- |
| Unit tests | Services, entities/domain invariants, validators, DTO validation, mappers/facade behavior where applicable. |
| WebMvc/security/contract tests | Controllers, auth/security behavior, global error response shape, request-id behavior, actuator access. |
| Repository/DataJpa tests | Repository behavior and persistence constraints. |
| Testcontainers PostgreSQL integration tests | Persistence integration paths using PostgreSQL rather than an in-memory substitute. |
| Migration verification tests | Flyway smoke checks and schema-hardening migrations including constraints, snapshots, outbox, and schema artifacts. |
| ArchUnit architecture rules | Package/layering rules in `ArchitectureRulesTest`. |
| Observability/config/security tests | Request correlation, OpenAPI smoke, actuator security, security filter behavior, config validation. |
| OpenAPI compatibility tests | Structural regression fixtures plus a PR-only comparison of all generated JSON contracts against documents independently generated from the exact protected-base SHA. |
| Outbox and notification tests | Focused component tests cover event recording, processing, retry/dead-letter behavior, polling/properties, notification handling, delivery, and claim fencing. Repository integration tests cover their PostgreSQL queries and constraints. `OrderNotificationPipelineIT` provides the full durable composition proof from committed checkout through the real outbox handler and delivery worker to `SENT`, including ordinary replay idempotency; only Stripe and the external notification transport are deterministic test doubles, so provider behavior remains outside its scope. |
| Payment/webhook tests | Payment intent creation, webhook processing, webhook controller contract, and Stripe webhook persistence/idempotency. |

## Recommended commands

Run from the repository root with Java 21. Prepare the [reviewed Ryuk candidate](../operations/local-development.md#maven-and-testcontainers-verification) before full verification.

```bash
./mvnw -B validate
./mvnw test
SPRING_PROFILES_ACTIVE=test ./mvnw -B clean verify
```

The CI `build` job checks tracked documentation and the technology table once. The existing Python policy suite discovers the [documentation validator regressions](../../scripts/tests/test_validate_documentation.py), which use temporary Git repositories and snapshot fixtures. See the [documentation policy](../documentation-policy.md#documentation-consistency) for check, refresh, and advisory impact commands. The impact report can reuse the [separate Maven dependency snapshot workflow](./maven-dependency-snapshots.md) when both exact-commit bundles are available.

## CodeQL source analysis

The dedicated `CodeQL` workflow analyzes the repository's Java/Kotlin production source separately from application CI and container supply-chain validation. It runs for pull requests targeting `master`, pushes to `master`, manual dispatches, and every Wednesday at `03:37 UTC` (`37 3 * * 3`). Per-PR/ref concurrency cancels only a superseded analysis of the same change. The workflow initializes CodeQL in manual build mode, compiles and tests with Temurin 21 and `./mvnw -B clean verify`, and uses the official `security-extended` Java query suite for security-relevant data-flow and code-quality findings.

The workflow defaults to `contents: read`; only its analysis job adds `security-events: write` for the code-scanning upload. It uses the ordinary `pull_request` event, including for fork contributions, so untrusted changes never run in the privileged `pull_request_target` context and receive no repository secrets or write-capable checkout credentials. GitHub downgrades write permissions for fork pull requests while supporting CodeQL result processing for the pull-request event.

CodeQL action releases are full-SHA pinned with adjacent exact-version comments. Maintain them through the existing weekly GitHub Actions Dependabot configuration and review each proposed official tag-to-commit mapping; updates are not auto-merged. Findings are available under the repository's **Security > Code scanning** view and as pull-request annotations when GitHub can associate a result with changed code.

CodeQL examines source-level data flow and code patterns. Maven tests verify application behavior, Trivy reports vulnerabilities in the built application and PostgreSQL container contents, and `govulncheck` verifies the narrowly reviewed gosu source exception. None substitutes for another. Run the local build inputs with:

```bash
./mvnw -B validate
SPRING_PROFILES_ACTIVE=test ./mvnw -B clean verify
```

The official CodeQL database extraction, query execution, GitHub code-scanning history, pull-request annotations, and SARIF upload require the GitHub-hosted workflow and cannot be reproduced fully by these Maven commands alone.

## Protected-master pull-request gates

The active `master` ruleset is the mechanical merge-enforcement boundary. A red workflow is evidence, but does not block a merge unless its check context is required by that ruleset. `Protect master` (`20755388`) must require exactly `build`, `docker-validation`, `container-security`, `Analyze Java/Kotlin`, `Analyze Python`, `dependency-review`, `restore-pr-scope`, and `restore-rehearsal`, each from GitHub Actions integration `15368`. Both independent CodeQL jobs are required; the previous seven-check configuration is rejected.

The required `build` job runs `scripts/validate-master-protection.py` on pull requests, protected-master pushes, scheduled runs, and manual dispatches. The step uses the runner token with the workflow's existing `contents: read` permission to obtain fresh repository-ruleset collection and `Protect master` detail evidence. Each request follows the [GitHub API evidence acquisition policy](../operations/container-security.md#github-api-evidence-acquisition). Local `--repository` checks can read these public endpoints without a token. The `--collection` and `--detail` options validate offline fixtures without network access.

The live check requires exactly one active repository ruleset, the reviewed ruleset identity and exact `refs/heads/master` target, no exclusions, pull-request enforcement, review-thread resolution, zero required approvals, the existing merge methods, strict status checks, branch-creation enforcement, and exactly the eight required checks with GitHub Actions integration ID `15368`. Acquisition, JSON, schema, and policy failures all block the check.

GitHub can omit `bypass_actors` from public or read-only responses. The validator reports an omission as unverified, confirms an empty array only when GitHub explicitly returns it, and rejects a visible non-empty or malformed field. A maintainer with repository-administration read access must verify the empty bypass list when intentionally changing the ruleset.

The live ruleset remains the enforcement source; the repository policy is a drift detector, not a second protection system. An intentional ruleset or required-job rename must update the live ruleset and this single repository-owned policy in one coordinated change, preserving the exact contexts and integration identity. The check can expose removal of another required context while `build` remains required. It cannot prevent an administrator from simultaneously removing or bypassing `build` itself, and increasing automation privilege would not remove that administrator trust boundary.

`restore-rehearsal` is selected by `restore-pr-scope` only when a pull request changes repository-owned restore inputs. The ruleset must require both checks: requiring the scope check fails closed when selection cannot complete, while GitHub treats the rehearsal's intentional `skipped` conclusion as satisfying a required check for an irrelevant pull request. A selected rehearsal failure remains unsatisfied and blocks the merge. This direct pair keeps the individual evidence visible and makes an aggregate gate unnecessary. Changes to the workflow job names or selection relationship must be coordinated with a live ruleset readback so the required contexts cannot silently drift.

## Pull-request dependency review

CI uses GitHub's first-party dependency review on ordinary pull requests to compare the dependency graph at the immutable pull-request head with `github.event.pull_request.base.sha`. Before the review, read-only checkouts prove that the event's base repository is this repository and that both worktrees resolve to the exact event SHAs. The job uses only the workflow's default `contents: read` permission, disables persisted checkout credentials, and fails closed if this provenance cannot be established.

The gate reports added, removed, and version-changed Maven components represented in GitHub's dependency graph, including transitive changes classified as runtime, development, or unknown. It blocks only newly introduced HIGH or CRITICAL advisories, matching the repository's container vulnerability threshold; vulnerabilities already present in the protected base are not newly introduced changes. The `dependency-review` context must be required by the active `master` ruleset; the CI workflow's overall red state is not a substitute for that mechanical enforcement. Dependabot remains responsible for proposing version updates, CodeQL remains source analysis, and final-image Trivy remains the authority for operating-system and packaged runtime contents. The Trivy CycloneDX artifacts inventory the built application and PostgreSQL images rather than the complete Maven build graph, so they do not replace dependency review for test-only components.

Maven build plugins and processors declared only inside plugin configuration are not guaranteed to appear in GitHub's dependency graph or the final runtime image. `hibernate-processor` is declared as a provided dependency as well as an annotation processor path; `mapstruct-processor` exists only as an annotation processor path. Actual graph visibility and Dependabot advisory coverage require current dependency-graph or submitted-snapshot evidence, not inference from either declaration or successful version-update proposals. The official Maven dependency-submission action collects the project dependency graph; its use alone does not establish coverage of plugin realms or compiler processor paths.

The [Hibernate processor packaging exclusions](./maven-dependency-snapshots.md#hibernate-processor-packaging) keep Hibernate Processor and Jandex out of the executable archive and the final application image. `PackagedApplicationIT` checks the actual repackaged JAR during Maven verification. The build-tool inventory retains advisory ownership for the resolved annotation processor paths, including MapStruct Processor and compiler-side versions that differ from application dependency management. The Docker builder invokes the managed Maven Dependency Plugin's `dependency:go-offline` goal in addition to the normal Maven lifecycle. Its plugin realm and the effective Maven Site Plugin override Commons BeanUtils to `1.11.0` to address `GHSA-wxr5-93ph-8wr9`, without changing application dependencies or plugin versions.

The existing pre-merge HIGH/CRITICAL gate covers dependency changes represented at its exact base/head graph comparison. Continuous Dependabot advisory alerting for build tools depends on their actual graph representation and repository alert settings; no additional build-tool advisory authority or write-capable submission workflow is introduced here. Automatic submission settings, detector provenance, manifest deduplication, and processor/plugin coordinates must be verified before claiming that submission closes this boundary. Any future write-capable submission must isolate protected-master inputs from untrusted pull-request execution, and post-merge submissions alone must not be described as pre-merge blocking coverage. The workflow policy regression prevents silent removal or narrowing of the dependency-review job, including its all-scope HIGH/CRITICAL policy.

The repository has no owner-approved dependency-license allowlist or denylist. Dependency review therefore disables license enforcement explicitly; adopting license governance remains a separate owner decision rather than an inferred security policy.

Incremental PR cost is two shallow, read-only source checkouts and one GitHub dependency-graph comparison. It does not run Maven or resolve either dependency graph again, and it does not add a second `clean verify` or vulnerability database.

Targeted examples:

```bash
./mvnw -Dtest=ArchitectureRulesTest test
./mvnw -Dtest=OutboxEventProcessorTest test
./mvnw -Dtest=SecurityConfigWebMvcTest test
```

## Maven build-tool security tests

CI collects build-tool execution evidence during its existing Java 21 `clean verify`, generates a separate CycloneDX SBOM, and scans it using the existing pinned Trivy authority. The same `build` job now runs on the weekly protected-master scan schedule. The reviewed graph includes plugin resolution and filtered realms, both annotation processor paths, dynamic test providers/booters, explicit agents, and Maven distribution libraries. See [container-security validation](../operations/container-security.md#maven-build-tool-advisory-boundary) for the ownership contract, failure policy, reproduction commands, and review procedure.

Dependency-free parser/policy and workflow regressions run with the existing Python policy suite:

```bash
python -m unittest discover -s scripts/tests -p 'test_*.py'
```

The additional tests cover effective/direct roots, processor roots/transitives, BeanUtils remediation, graph drift, incomplete/truncated resolution, authoritative path identities, classifiers, distribution bytes, deterministic/incomplete CycloneDX, complete package readback, scanner errors, and stale evidence. Execution-boundary fixtures prove HIGH blocking for executed plugins, processors, providers/booters, agents, distribution, and Docker's direct realm; resolved-only HIGH preservation; automatic full-realm promotion from lifecycle binding or direct invocation; shared executable ownership; missing/conflicting starts/successes/realms/plans; tampered subset rejection; command discovery across workflows/Docker/shell scripts; automatic observation of newly required goals; descriptor-backed prefixes; coverage checks; unsupported profile/dynamic-goal failure; and stale observation output removal. The tests use general ownership rules rather than a safe-plugin or CVE allowlist. The real pinned-container fixtures separately prove vulnerable BeanUtils HIGH detection, patched success, malformed SBOM rejection, and missing-database failure; unit tests do not require network access.

The EventSpy is stored as `BuildToolEvidence.java.source` and compiled from a temporary directory with Java 21 `-Xlint:all -Werror`. It has a separate strict tooling compilation boundary; it neither changes nor bypasses the application/test source inventory in `RepositoryCompilerWarningPolicyTest`. Generated Java and class files stay outside that source inventory. The Java/Kotlin CodeQL workflow builds the reviewed local Ryuk candidate before analyzing the normal repository build; its success is not a claim that Python tooling or the collector source asset was separately analyzed.

## Docker builder security policy tests

The existing `container-security` job builds the root Dockerfile's `builder` target with fresh linux/amd64 bases, generates raw Trivy and CycloneDX evidence, records builder/JRE identities and installed dpkg packages, and applies an independent HIGH/CRITICAL gate. A measured Temurin JDK identity is checked against Adoptium's vendor VDR because pinned Trivy does not recognize the tar-installed JDK distribution. See [the builder security boundary](../operations/container-security.md#docker-builder-os-native-package-and-jdk-boundary) for scanner/vendor ownership, evidence retention, inventory-versus-execution limits, and local reproduction.

Run the narrow offline fixtures with `python -m unittest discover -s scripts/tests -p 'test_builder_security.py'`. They cover stage identity and additional-stage review; fresh base/platform/image provenance; raw/SBOM/installed-unzip agreement; HIGH/CRITICAL blocking; scanner/database/SBOM failures; missing, malformed and stale evidence; runtime/gosu exception isolation; exact PR-head and protected-master schedule configuration; vendor checksums, affected-version semantics, duplicate advisory normalization and JDK severity. The complete Python policy suite includes these tests; complete Java 21 verification, PostgreSQL/Testcontainers, compiler-warning, JaCoCo and CodeQL checks remain separate requirements. These Docker evidence checks do not attest the hosted runner JDK's bytes or advisory state.

## Practical guidance

`LocalAdministratorRecoveryIT` uses real PostgreSQL 18 for owner-only current-password enrollment, private verifier
isolation, reset-only privilege rejection, PostgreSQL's exact ten-minute deadline, supersession, both password-change
race orders, eligibility races, observed advisory locks, one-use contention, rollback/overflow/deadlock, uncertain commit,
session/capability revocation and same-name restore invalidation with retained historical receipts. Unit/launcher tests
cover canonical proof parsing, terminal/argument boundaries, validation, safe parameter binding and secret-free errors.
ArchUnit and application-context checks prevent application/public activation. Synthetic dump files are deleted, not
uploaded; these tests do not establish external custody, independently durable rejected-attempt auditing or production
readiness. The [local administrator credential contract](../architecture/local-administrator-credential-recovery.md)
defines those approved limits.

- Prefer the narrowest useful test for the changed behavior.
- Use WebMvc tests for endpoint contracts and security expectations.
- Use service/unit tests for business rules and orchestration.
- Use repository or PostgreSQL integration tests for persistence constraints and query behavior.
- Use migration verification tests for new Flyway schema objects, constraints, or data backfills.
- Keep tests focused; avoid broad fixture frameworks unless repeated duplication justifies them.
