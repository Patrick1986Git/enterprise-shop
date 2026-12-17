# Container supply-chain security validation

## Repository-owned CodeQL source analysis

[CodeQL](../../.github/workflows/codeql.yml) owns two independent jobs with the same
reviewed SHA-pinned action and `security-extended` query policy. `Analyze Java/Kotlin`
retains Java 21, manual database population through the reviewed Ryuk preparation
and full `./mvnw -B clean verify`, and its existing Code Scanning category. `Analyze
Python` uses `build-mode: none` on a separate hosted runner. It extracts the clean
checkout without executing candidate scripts, installing dependencies, building
Java, or using Docker. Its explicit `/language:python` category keeps its processed
SARIF upload separate from the existing Java analysis.

Both jobs run for pull requests targeting master, protected-master pushes, the
existing weekly schedule, and explicit dispatch. Checkout disables persisted
credentials and selects protected master for the schedule, the immutable PR HEAD
for pull requests, and the selected ref for push/dispatch. The workflow defaults to
`contents: read`; each analysis job alone adds `security-events: write`. There is
no `pull_request_target`, additional secret, job dependency, container, or service.

The Python source boundary includes every Git-tracked `*.py` file, including all
policy tests. New repository directories are covered without an allowlist update.
The security-sensitive tooling currently has these responsibilities:

| Sources under `scripts/` | Security responsibility |
| --- | --- |
| `validate-auxiliary-containers.py`, `validate-build-tool-vulnerabilities.py`, `validate-container-vulnerability-policy.py`, `scan-build-tools.py` | Fail-closed advisory policy, Trivy/CycloneDX identity and execution ownership; subprocess and environment inputs. |
| `build-ryuk-candidate.py`, `ryuk_candidate_evidence.py`, `ryuk_client_tests.py`, `check-ryuk-cleanup.py` | Verified source/archive inputs, deterministic builds, source/binary govulncheck, reviewed executable and test identities, real cleanup evidence. |
| `auxiliary_binary_evidence.py`, `scan-auxiliary-containers.py`, `verify-trivy-provenance.py` | External artifact downloads, tar-member readback, OCI/executable/SBOM identities, scanner provenance and Docker subprocess boundaries. |
| `build-tool-inventory.py`, `validate-builder-security.py` | Maven collector/classpath/execution evidence, ZIP readback, external JDK advisory downloads and checksum verification. |
| `validate-github-actions-policy.py`, `validate-master-protection.py`, `validate-maven-wrapper.py`, `restore_pr_scope.py` | Pinned Actions and permissions, live protected-master policy, distribution integrity, immutable changed-file detection and restore decisions. |
| `github_api.py` | GitHub API origin and credentials, fresh JSON reads, and bounded acquisition retries. |
| `prepare-jacoco-ratchet.py`, `validate-jacoco-report.py` | Downloaded artifact integrity and provenance, untrusted coverage XML/JSON, exact non-regression and ratchet decisions. |
| `openapi_compatibility.py`, `validate_migration_compatibility.py`, `validate-production-configuration.py` | Untrusted contract/schema/configuration inputs, compatibility decisions and operational safety. |
| `validate-codeql-python-coverage.py` and `tests/*.py` | Actual extracted-source/query/SARIF evidence, archive readback and deterministic offline regressions for these boundaries. |

The job places CodeQL databases and SARIF under `runner.temp`, outside the source
checkout. It creates no Maven output, downloaded third-party source, dependency
cache or generated Python inputs there. It deliberately uses no source filters.
Committed Python files are repository-owned inputs; adding vendored/generated
sources requires review rather than silently excluding a tracked file.

After successful analysis and processed SARIF upload, the job decodes CodeQL's
built-in `Diagnostics/ExtractedFiles` query. The offline coverage verifier requires
every tracked Python path to appear in the actual database query and its archived
source bytes to match the checkout. Missing/empty/partial extraction, changed
bytes, linked sources or unsuccessful query execution fail the job. The
`python-codeql-evidence` artifact retains the exact HEAD, per-file SHA-256 inventory,
decoded query results and Python SARIF for 14 days. A green analysis or a nonempty
archive alone is insufficient. The verifier runs after extraction; it does not
execute scripts to populate the database. Findings remain visible in SARIF and
Code Scanning for investigation, with no suppression or severity downgrade.

Expect one additional short Python runner job per CodeQL event, generally about
one minute for this repository, subject to runner startup, bundle/cache and query
cost. No additional complete Maven build is added. Offline policy regressions
complement this source analysis; advisory scanning, provenance and actual runtime
tests retain their separate ownership. Static extraction without installing
dependencies has limited visibility into dynamically imported/generated code and
external modules. CodeQL does not establish absence of vulnerabilities or complete
coverage for shell/Windows Wrapper, workflow expression semantics, downloaded Go
tools, native Haskell/C++ binaries, registries, compilers or hosted runner/daemon
infrastructure. Maven, Trivy, govulncheck and existing integrity policies continue
to cover their reviewed supply-chain boundaries.

### Required protected-master checks

Ruleset `Protect master` (`20755388`) requires exactly eight contexts: `build`,
`docker-validation`, `container-security`, `Analyze Java/Kotlin`, `Analyze Python`,
`dependency-review`, `restore-pr-scope` and `restore-rehearsal`. Every context must
come from GitHub Actions integration `15368`. Both independent CodeQL analyses are
required merge gates, alongside the existing application, security and restore
checks.

`scripts/validate-master-protection.py` enforces this permanent exact-eight
contract against the live ruleset. The previous seven-check set is rejected,
including omission of `Analyze Python`. Additional, renamed or duplicated
contexts and incorrect integration IDs fail closed. Strict up-to-date status
checks, exact `refs/heads/master` targeting without exclusions, active enforcement,
pull-request requirements, review-thread resolution and the empty bypass policy
remain unchanged. Missing bypass data in the credential-free API representation
does not prove an empty bypass list; explicit maintainer readback is required
when changing the ruleset.

Offline regressions enumerate all 256 subsets and accept only the complete eight,
with independent literal fixture expectations and negative cases for every
context's integration, rename and duplication. There is no temporary acceptance
of seven checks. Intentional future changes must coordinate the live ruleset,
validator, fixtures and documentation while preserving successful protected-master
validation. CI reads administration evidence; it does not modify administration.

### OCI provenance finding and tested trust boundary

`py/incomplete-url-substring-sanitization` identified a broad boundary in
`auxiliary_binary_evidence.provenance`: a direct caller could inject token query
parameters through a Docker-prefixed repository string. The reviewed collector's
inventory constrained that input, but the helper now enforces the official Ryuk
contract independently, before authentication or registry access.

The helper parses only `docker.io/testcontainers/ryuk:<numeric-version>@sha256:<64-lowercase-hex>`
and requires exact agreement with `comparisons.official_ryuk` in the repository-owned
auxiliary inventory. Provenance manifest, statement, resolved-image and source
identities must agree with that policy; request digests must be complete SHA-256
values. The retained OCI index bytes must match the reviewed image digest and
contain the pinned provenance manifest. Token service/scope and HTTPS request hosts
and repository paths are constants, independent of caller strings. The inventory
uses the same identity validation. Future official versions require deliberate
updates to the reviewed comparison policy and all corresponding evidence, while
the Docker registry and `testcontainers/ryuk` repository boundary stays fixed.

Deterministic offline regressions reject misleading prefixes, other repositories,
credentials, traversal, encoded/query/fragment delimiters, controls, unsupported
versions and malformed or unreviewed digests before network access. Response-byte
drift and incorrect provenance subjects remain blocking. Existing source, layer,
UPX, executable, package and HIGH/CRITICAL evidence checks remain mandatory. Hosted
Python CodeQL must verify complete source extraction and report the actual finding
disposition; no suppression or dismissal is authorized. Repository policy changes,
upstream HTTPS redirects and external registry compromise remain separate trust
boundaries. Digest-bound BuildKit metadata remains unsigned and does not authenticate
its claimed signer or builder.

## Auxiliary execution images

The authoritative [auxiliary inventory](../../.github/security/auxiliary-container-scope.json) records exact tags/digests, registries, linux/amd64, executable byte/version identities, commands, mounts, Docker-socket/network capabilities, inputs, code execution, update/advisory owners, SBOM coverage and classifications. Whole-source SHA-256 receipts cover workflow, Docker/Compose, shell/Python Docker orchestration and Java Testcontainers image surfaces. New surfaces and changes to existing ones fail inventory validation until the image census/classification and source receipts are deliberately reviewed. This is a review boundary for those sources, not a complete interpreter of arbitrary downloaded or dynamically generated code.

| Image | Capability and owned advisory boundary |
| --- | --- |
| Hadolint v2.14.0 scratch | Parses candidate Dockerfiles with repository read-only access and networking disabled. No OS packages. Its static Haskell executable/dependency graph is not represented by Trivy; upstream Hadolint/Haskell advisory review remains necessary. |
| Trivy 0.75.0 | Security authority with Docker-socket access in existing image scans and writable evidence/cache. Auxiliary scans use read-only exported archives without a socket. OS/Go-package self-scan is advisory visibility, not independent scanner integrity proof. |
| Go 1.26.12 Alpine 3.25 | Rebuilds gosu from checksum-bound source and reviewed module locks; runs govulncheck v1.1.4 against patched source and installed binary. Analysis uses read-only inputs, per-process empty tmpfs cache, Go-service networking and no socket. OS/Go-toolchain package findings block at HIGH/CRITICAL. |
| Alpine 3.20 fixture | Immutable target for Trivy ignorefile/configuration regression plus release-identity probe; no analysis authority or candidate-code execution. End-of-life, with no current audit findings. It is mechanically excluded from trusted execution evidence and supplies no exception authority. Its role does not require deliberate vulnerabilities. |
| Go 1.27.5 Alpine 3.25 | Builds and analyzes the reviewed Trivy and Ryuk candidates with full OS and Go binary evidence under HIGH/CRITICAL policy. |
| Rebuilt Ryuk 0.14.0 candidate | Runner-local scratch reaper, exact release source plus reviewed Moby client/API migration, Go 1.27.5 and the reviewed cleanup algorithm. Content-addressed configuration, repeat executable builds, direct raw/SBOM, source/binary govulncheck, socket/execution/cleanup assertions. No CVE exceptions. |

Ryuk's [0.14.0 release](https://github.com/testcontainers/moby-ryuk/releases/tag/0.14.0), source commit `b3726afd6cc2c36628abcc08e9cabac43f587384`, introduced UPX compression. Its exact Linux Dockerfile uses Go 1.23/Alpine 3.22, `CGO_ENABLED=0`, `go build -a -installsuffix cgo -ldflags="-w -s" -trimpath`, then `upx --best --lzma`; scratch contains only the executable and CA certificates. The 0.13.0 comparison changes Dockerfiles only and does not justify a downgrade. Recovery measures Go **1.23.12**, main module `github.com/testcontainers/moby-ryuk` at `(devel)` with no embedded VCS revision, and **19 embedded dependencies**. Their versions and h1 sums must match exact upstream go.mod/go.sum; source files corroborate binary metadata rather than replacing it.

The inventory's schema 3 `evidence_transform` expresses a measured compressed Go path. The official comparison image remains `docker.io/testcontainers/ryuk:0.14.0@sha256:7c1a8a9a47c780ed0f983770a662f80deb115d95cce3e2daa3d12115b8cd28f0`, amd64 manifest `sha256:f0456560ea5b4acdbed0da0efc33b5f9dd6bc1e59f2337106826dcb5b0b0e981`, config `sha256:9a5f93e8f9300530b91866bcf41c0b8a5d72f0e5a7b4365167a48df9816cd36e`. Registry index/manifest bytes, saved configuration and every uncompressed scratch layer are hashed before reading the filesystem. Compressed `/bin/ryuk` SHA-256 is `5aa022d7dcdc90eb4072a44b6f54b9b62d5fbd126de320cd56e04db4938e4e38`; its marker identifies UPX **5.02**. Mandatory UPX `-t`, two independent `-d -o` outputs and Linux/amd64 ELF checks establish deterministic decompressed SHA-256 `54b194bbf7e39ffc7faf132ccf7dc694a409a4db3c1cfb9a889299827078fae8`. Original archived bytes remain available for comparison. Evidence collection never executes the recovered payload.

Official UPX **5.2.1** linux/amd64 release asset is pinned to archive SHA-256 `402162aad30af47e60dbd767fb2e64ca394ace9727ba1f40283641f1d1b91657` and executable SHA-256 `287b3dffe9dcafd8e366e162ac4ab41e5cf45a3c6768970256af0869288d84a1`. Published release checksum and reviewed bytes establish integrity; no signed UPX build provenance was established. This new tool has an explicit `isolated-evidence-transformer` census entry and manual maintainer ownership of upstream UPX NEWS/security issues. Trivy does not inventory its static C++ libraries, so complete native-library advisory coverage is not claimed. It runs in the existing governed Go image with no network/socket/secrets/repository mount, nonroot user, read-only rootfs/input/tool, only temporary payload output writable, dropped capabilities, no-new-privileges and resource limits. It does not become another vulnerability authority.

The decompressed file is mounted read-only as `/analysis/bin/ryuk` for the same pinned Trivy 0.75.0 `rootfs` authority. Raw `ArtifactType=filesystem` and SBOM `/analysis` identity distinguish it from a production container. Both executable identities, the reviewed transformation/tool/source receipts, raw/SBOM hashes and exact compiler/module readback are required at enforcement. The 21 recovered PURLs comprise 19 dependencies, stdlib and the unversioned `(devel)` root module. That root's absence of a release version is explicit binary evidence, not a package exception. The original compressed image's zero-package report is retained separately and cannot pass as clean. Initial measured analysis on 2026-10-08 finds **23 HIGH and 1 CRITICAL**; authoritative current hosted evidence decides the gate. There are zero exceptions. Comparison readback does not accept those advisories or become the rebuilt candidate’s security result.

Pinned govulncheck v1.1.4 also analyzes the exact recovered binary in binary mode with `GOVERSION=go1.23.12`. Its JSON, stderr and status are retained; analyzer/database errors block. Findings exit status 3 remains evidence, not an exemption. Binary analysis of a stripped executable cannot prove source-level call-path reachability, configuration, or applicability. Package/version HIGH/CRITICAL findings remain authoritative even if govulncheck reports fewer reachable symbols.

The pinned OCI index includes an unsigned SLSA v0.2 BuildKit statement, layer `sha256:e101a7504012f07ce2375a5d18ebc748525019bd013d42830db9c62dbb2bb4e5`, under attestation manifest `sha256:df604959c6dcf62c3e5d87ed85ec9cfae1ca0c3a846c143f5919ad564ae14c73`. Its subject is the exact amd64 digest, VCS metadata names the reviewed source commit/repository, and builder claims [official release run 18032732627](https://github.com/testcontainers/moby-ryuk/actions/runs/18032732627), independently observed successful at that commit. Collector retains and verifies digest/subject/source relationships. This strengthens source corroboration but does not verify a signed workflow/builder identity; the statement declares incomplete materials and `reproducible=false`. No controlled rebuild is needed to recover package identities, and byte-identical source-to-binary reproduction is not claimed.

### Reviewed unpublished Ryuk rebuild

The [candidate receipt](../../.github/security/ryuk/candidate.json) and [production patch](../../.github/security/ryuk/moby-client.patch) select the exact official 0.14.0 commit and SHA-256-verified codeload archive. The upstream main snapshot evaluated at `84f4ff002cee21da147748b986d393f2e5d79345` used legacy Docker `v28.5.2+incompatible`. Its merged Go change `cefd12788475f37b4dcfc0866708a224a29fabe5` supported the Go 1.26 build line. The selected rebuild keeps release application logic and applies a focused dependency/API migration to interfaces, client calls, and dependency files. Repository PostgreSQL/Testcontainers integration tests validate candidate execution and cleanup.

Candidate validation selects upstream `Test_loadConfig` and all fourteen mocked `Test_newReaper_Run` scenarios into an isolated test overlay, adapting only Moby API types, result wrappers and negotiated Ping expectations. This covers session-label filters, all four resource list/remove paths, changed-resource waiting, not-found handling and list/remove failures. Four focused contract cases additionally check negotiated Ping failure, filter order/deduplication, cleanup sequencing/options and transient removal retry. Tests use the same immutable Go builder, reviewed release go.sum checksums and readonly module resolution, with no external network or Docker socket during execution. Test source hashes, exact passed test names and JSON output/status are required evidence. Test-only module additions do not change production source, embedded dependencies or image bytes.

Upstream daemon-backed `Test_newReaper`, `TestReapContainer`, `TestReapNetwork`, `TestReapVolume` and `TestReapImage` are not ported: they require the removed legacy API, arbitrary Alpine pulls and Docker image-build/archive APIs outside Ryuk's execution contract. Abort/shutdown timing tests are outside this focused migration subset. The mocked scenarios and repository's actual PostgreSQL/Testcontainers/post-JVM cleanup checks remain complementary; complete upstream Docker-resource integration coverage is not claimed. Local preparation and validated reuse are documented in [local development](local-development.md#maven-and-testcontainers-verification).

All starting Trivy advisory IDs, severities and published fixed versions are recorded in [comparison advisories](../../.github/security/ryuk/official-0.14.0-advisories.json); the separate binary govulncheck advisory inventory records module ranges. The 21 HIGH stdlib findings require at least Go 1.26.6; CRITICAL CVE-2025-68121 was already fixed on the 1.26 release line. The selected immutable `golang:1.27.5-alpine3.25` builder is governed for OS/compiler advisories. `CGO_ENABLED=0`, linux/amd64/v1, `-a -installsuffix cgo -ldflags="-w -s" -trimpath` remain; `-mod=readonly -buildvcs=false` prevents graph changes and location-dependent VCS metadata. Two builds must produce identical bytes.

Protected-master verification after PR #460 encountered standard-library advisories from the Go database dated `2026-10-08T22:31:09Z`. The retained [Go 1.26.8 advisory evidence](../../.github/security/ryuk/go-1.26.8-advisories.json) records CI #1158's authenticated artifact, 13 distinct source IDs across 410 findings, and 12 binary IDs across 17,860 findings. Each affected range and CVE alias was independently checked against the official Go vulnerability records. [Go 1.26.9, released October 8, 2026](https://go.dev/doc/devel/release#go1.26.9), fixes that historical set. That upgrade changed the compiler and executable/image identities while retaining the reviewed Ryuk production source, Moby migration patch and module checksums. The patch's `go 1.26.8` directive remains the minimum source language/toolchain requirement; current compiler, analyzer and executable readback must match the reviewed 1.27.5 contract. Package-level findings still block without a reachable-symbol exception.

[GO-2026-6809 / CVE-2026-111943](https://vuln.go.dev/ID/GO-2026-6809.json)
was published at `2026-10-21T00:27:29Z`, after the earlier successful verification.
Fresh checks for PR #490 at `5193d8315b933965d349e2dd96af27cfe8d5e67f`
then failed the Ryuk advisory gate. Independent source and binary analysis of
the unchanged Go 1.26.9 executable reproduced the finding; source analysis
reaches `crypto/x509.Certificate.Verify` through TLS. The Go fix distrusts known
compromised intermediate certificates. Earlier green results describe the
database revision used then and cannot authorize this newly affected build.

[GO-2026-7038 / CVE-2026-97050](https://vuln.go.dev/ID/GO-2026-7038.json) appeared in
both govulncheck modes for the Go 1.26.12 rebuild against the database dated
`2026-12-10T21:46:02Z`. The source results were module-level. The qualification
gate requires zero findings, and Go 1.27.5 is the first published fix. The
rebuild uses the reviewed Go 1.27.5 Alpine 3.25 image and its independently
verified official SDK with the same Ryuk release and Moby module locks.

Gosu construction, gosu analysis and the official compressed Ryuk comparison
use the governed Go 1.26.12 Alpine 3.25 image recorded in the [gosu candidate receipt](../../.github/security/gosu/candidate.json).
The historical Go 1.26.11 Docker 29 run produced four matching binaries and four zero-finding
advisory streams at `2026-11-24T15:56:00Z`. The Ryuk and BuildKit phases passed.
The run failed overall on the earlier Trivy readonly lock. The retained Ryuk
streams replay with the original acquisition receipts. Every reviewed HEAD
requires fresh repeat-build, advisory, scanner/SBOM, provenance, Testcontainers,
CodeQL and restore evidence.
[Historical Ryuk artifact](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/45471276927/artifacts/14958725226)

Current public legacy versions end at Docker 28.5.2. Reviewed Go advisories [GO-2026-5746](https://pkg.go.dev/vuln/GO-2026-5746) / CVE-2026-41567 and [GO-2026-5617](https://pkg.go.dev/vuln/GO-2026-5617) / CVE-2026-42306 have no fixed legacy module version. Their daemon functions are `Daemon.containerExtractToDir` (archive upload/host execution) and `Daemon.openContainerFS` (docker-cp bind-mount redirection). The engine module `github.com/moby/moby/v2` is fixed from `v2.0.0-beta.14`, but Ryuk requires neither that engine nor its daemon. The supported split modules `github.com/moby/moby/client v0.6.1` and `github.com/moby/moby/api v1.56.1` replace the monolithic dependency; both require Go 1.24 or newer. These are current public module releases, not a private replacement of Docker.

The migration preserves session-label filter JSON, list/remove routes, container force/volume removal, image prune-child options and error handling. List response wrappers expose Items; client option types replace API option types; negotiated Ping handles API negotiation. The supported client’s minimum API is 1.40, compatible with the repository’s maintained Docker runners. The 21 embedded module versions and h1 checksums, 275 compiled packages and 61 selected dependencies are inventoried, including updated docker/go-connections, image-spec and OpenTelemetry dependencies. The source dependency graph must match every embedded dependency and must contain no legacy Docker or Moby daemon module/package. Current govulncheck v1.8.0 analyzes the exact patched production main in source mode and the resulting binary; both must have zero findings, correct Go/module identity, tool version/checksum and retained statuses. No non-applicability mechanism is installed: every HIGH/CRITICAL still blocks, and any attempt to add applicability decisions fails closed.

The candidate omits UPX to reduce parser and evidence complexity. Its scratch layer contains only the executable and CA material copied from the immutable builder. No shell, package manager or runner proxy CA is introduced. Canonical configuration and tar headers bind all contents to a reproducible local reference: `local/enterprise-shop-ryuk:sha256-7366181549fb6472f3fa1d4b0b7b44c728c3062690c816dc668877345b4e15e8`. This suffix is the **image configuration** digest, not a registry manifest digest. Binary SHA-256 is `bd7deaf0d75995dad8ed140c31815ae5ddbab6e18b7187b174eb9a157f325cb0`. No private image is published; each CI/CodeQL checkout builds and loads its own exact candidate. Missing local build or any source, dependency, executable, CA, archive/configuration drift fails. The official compressed image’s entire OCI/UPX/decompression/source/binary chain remains collected and validated under `official-ryuk-comparison`, with no execution authority.

Historical Go 1.26.9 [hosted proof at 8176b025](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/37881363846/artifacts/11594881209) independently matched both local executable/packaging builds and returned zero source/binary findings against the Go service revision available then. Compressed offline fixtures retain those authentic reports and their artifact/hash provenance; tests wrap authentic analyzer bytes in explicitly synthetic acquisition envelopes. They do not authorize the current compiler or runtime retrieval. Every final-head hosted workflow repeats the full build and advisory validation. Earlier Go 1.26.8 [build proof at 48e91592](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/37772549705/artifacts/11548487975) likewise matched local repeat executable/configuration/archive identities and returned zero findings at that time. The compiler repair retains upstream’s original test-only testify version; every final-head build rechecks the resulting exact source receipt. Testcontainers properties select only the fully identified candidate. RyukExecutionIT proves the running local reference, expected configuration ID and writable `/var/run/docker.sock` mount; after the Maven JVM exits, cleanup verification requires removal of the observed reaper and PostgreSQL resources. The socket remains a privileged execution boundary: this remediation does not patch or attest the external Docker daemon, and arbitrary socket access would still permit host-level Docker operations.

Ryuk and Trivy candidate Go advisory evidence uses the shared `go_advisory_acquisition.py` contract. Each pinned govulncheck v1.8.0 source/binary process explicitly selects `https://vuln.go.dev`; its HTTP client retrieves indexes and advisory bodies without a persistent advisory cache, and retrieval errors block. Verified HTTPS GETs to the fixed `/index/db.json` endpoint bracket each process, request cache revalidation and reject redirects or non-200 responses. Retained response bytes, ordered UTC acquisition/analysis timestamps, exit status and complete analyzer output are hash-bound to the build receipt. Both responses must identify the same database revision as the analyzer. Acquisition must be less than 48 hours old at validation; missing, malformed, future, contradictory, altered or replayed stale acquisition evidence blocks. A revision change during analysis requires a fresh collection. The [Go API contract](https://go.dev/doc/security/vuln/database) treats `modified` as database revision metadata, not acquisition age: an unchanged authoritative database remains valid after 48 hours. This relies on the pinned analyzer, trusted runner clock, TLS/service and receipt/artifact integrity; hashes do not authenticate a compromised collector or establish that the service has published every vulnerability. Existing analyzer/source/binary identities, coverage and finding policies remain required.

Strict Trivy schema/UpdatedAt/NextUpdate freshness is unchanged. Source/binary repair never rewrites DB timestamps, ignores unfixed findings, suppresses scanner errors or converts the upstream publication outage into an exception. If final-head builds/tests pass but authoritative DB NextUpdate is expired, the draft remains `UPSTREAM_DB_BLOCKED` and is not merge-ready.

The advisory-driven changes preserve other boundaries. Hadolint changes to upstream scratch with the **identical** v2.14.0 executable SHA-256, removing 19 HIGH and 2 CRITICAL inherited OS-package findings without upgrading the linter. Trivy 0.72.0 had 41 HIGH findings; the original 0.75.0 observation predates the four HIGH findings recorded on October 10, 2026. Go 1.25.7 Bookworm had affected Go binaries and 790 blocking OS findings. Same-line 1.25.14 Bookworm repaired Go but retained 419 OS findings, including 301 without a published fix; its Alpine variant still had two OpenSSL HIGH findings. The earlier 1.26.9 Alpine review found no HIGH/CRITICAL OS/toolchain findings and retained a MEDIUM zlib finding. These counts describe the database revisions used then; they do not supersede the newly published advisory or current gates.

`run-gosu-govulncheck.sh` measures the installed PostgreSQL gosu compiler version using Go binary metadata and forwards that version as GOVERSION to the unchanged upstream reachability/filtering wrapper. Upgrading the analysis compiler therefore does not erase installed-binary advisories by analyzing only a newer standard-library version. Ryuk candidate, gosu and compressed-Ryuk comparison analyzers use a new empty `/tmp` tmpfs for each installation or analysis process, with `GOENV=off`, the HTTPS Go proxy, `GOSUMDB=sum.golang.org` and `GOTOOLCHAIN=local`. This prevents reuse of modified extracted module directories or compiler caches, which `go install` can otherwise trust while still embedding the original module checksum. Native Go module authentication remains the authority; no second checksum database or dependency lock is added. Ryuk executes its retained, hash-measured `/evidence/govulncheck` copy for both modes. Trivy retains its existing private cold cache and reviewed analyzer executable hash. Upstream module authors, the authenticated proxy/checksum service, compiler and runner remain trust boundaries; the Go image SBOM does not cover subsequent analyzer downloads.

`scan-auxiliary-containers.py` records the source/index/amd64 manifest and matching image configuration, reads installed apk packages and executable hashes from exported archives, and requires executable version identity. It reuses the builder's successful database refresh/cache. One unfiltered `--list-all-pkgs --ignorefile /dev/null` image report supplies both policy and converted CycloneDX 1.7 evidence. It does not rescan to generate the SBOM. Raw package PURLs must match the SBOM, installed OS packages must read back, and required Go binaries/compiler versions must appear. Scanner/database/conversion failure, stale database provenance, missing evidence, or wrong source/platform/version/image identity fails closed. Explicitly empty static Hadolint package coverage, bound to its reviewed binary hash, cannot authorize Ryuk's missing Go readback.

The existing container-security job uploads `auxiliary-container-evidence` with always() before the auxiliary gate, then `auxiliary-container-policy-result`, both for fourteen days. Evidence retains source SHA, exact reference/amd64 resolution, registry/Docker metadata, raw reports, SBOMs, statuses, timestamp/database provenance, executable identity and decision. Transient external-image exports are deleted; the deterministic candidate archive and layer are retained for verification. Every recognized HIGH/CRITICAL finding blocks, including unfixed findings. There are no inherited exceptions, wildcard packages, severity reductions, image exclusions or CI-only exemptions. Fixture evidence cannot enter this gate. Monday 04:23 UTC scans use protected master; PR execution uses exact head with contents: read and disabled persisted checkout credentials. No repository secrets or privileged PR event are introduced.

### Scanner source, compiler and executable trust

No patched official stable Trivy image was available on October 10, 2026. The latest stable release at that review, v0.75.0, embeds Go 1.27.1 and x/net v0.59.0. Its attested binary SHA-256 is `93f9da8e4ba5e0c1c76d8234ed2494cf9afb0a96fd21953e424bb795f3299b8e`; both GHCR and Docker Hub resolve to index `sha256:af6acf9a6b85dfe389a1941505c0ce9efef52a4719635e1a962f022a3d855daa`. The October 10 protected-master CI and isolated positive fixture recorded four HIGH findings covering three distinct CVEs. With the authoritative database revision `2026-10-21T07:13:45Z`, the same upstream executable recorded the five HIGH findings below, covering four distinct CVEs.

| CVE | Actual component | Fixed version | Go advisory |
| --- | --- | --- | --- |
| CVE-2026-78669 | x/net v0.59.0 | v0.60.0 | [GO-2026-6611](https://pkg.go.dev/vuln/GO-2026-6611) |
| CVE-2026-78667 | stdlib v1.27.1 | 1.27.2 | [GO-2026-6609](https://pkg.go.dev/vuln/GO-2026-6609) |
| CVE-2026-78669 | stdlib v1.27.1 | 1.27.2 | [GO-2026-6611](https://pkg.go.dev/vuln/GO-2026-6611) |
| CVE-2026-97031 | stdlib v1.27.1 | 1.27.2 | [GO-2026-6607](https://pkg.go.dev/vuln/GO-2026-6607) |
| CVE-2026-111943 | stdlib v1.27.1 | 1.26.10 / 1.27.3 | [GO-2026-6809](https://pkg.go.dev/vuln/GO-2026-6809) |

The [reviewed scanner contract](../../.github/security/trivy/candidate.json) selects upstream v0.75.0 source commit `591e9799316a602e703f0b484f6c6d7b234ec8f3`, archive SHA-256 `4a5bb1c16ccc55368843eb95ee9a25519a0bfef26609a8b4295f2060af43077e`. The [dependency patch](../../.github/security/trivy/x-net.patch) selects x/net v0.64.0 for GO-2026-7051 and GO-2026-7052. The v0.77.0 upstream Linux/amd64 release embeds x/net v0.62.0 and Go 1.27.4, both within affected ranges. [GO-2026-7051](https://vuln.go.dev/ID/GO-2026-7051.json) · [GO-2026-7052](https://vuln.go.dev/ID/GO-2026-7052.json) · [Trivy v0.77.0](https://github.com/aquasecurity/trivy/releases/tag/v0.77.0)

The resolved 992-module graph selects x/crypto v0.60.0, x/sys v0.50.0, x/term v0.48.0 and x/text v0.44.0 through x/net. The new x/text and x/tools requirements select x/mod v0.42.0, x/sync v0.25.0, x/tools v0.52.0 and x/telemetry `v0.0.0-20261009151841-97e8ea77aa2a`. The reviewed patch also selects go-jose v4.1.6 for CVE-2026-116587, containerd/v2 v2.4.2 for CVE-2026-95839 and klauspost/compress v1.20.2 for CVE-2026-116591. The patch changes only `go.mod` and `go.sum`. Source extraction, both manifests, every source byte, embedded module checksums and the complete compiled package graph are verified. The build uses `GOSUMDB=sum.golang.org`, HTTPS proxy.golang.org, `-mod=readonly` and `GOTOOLCHAIN=local`.

`build-trivy-candidate.py` uses the Go 1.27.5 Alpine 3.25 index `sha256:0b07b382df676c9676f48b3a675e0bf1b7fdd9b99d359351f2358fe9244d6eeb`, checks its amd64 manifest and image configuration, and compares the actual go, gofmt, compile and link bytes with the independently downloaded official Go 1.27.5 SDK archive. The measured graph has 991 selected dependencies plus the root, 378 embedded dependencies, 3,149 compiled packages and 203,724 compiled functions. Two builds use separate initially empty module and compiler caches, read-only source and rootfs, nonroot UID, dropped capabilities, no socket/secrets and resource limits. Both must produce binary SHA-256 `93c2b133fdd98d74614b055b4200f1d0fd3120d9642fe58cb1a29bb5acc32679`.

Canonical scratch packaging contains that binary, the builder's CA bundle, unchanged upstream report templates and an empty mode-1777 temporary directory. The selected reference is `local/enterprise-shop-trivy:sha256-8c27121a1573764e7a6c7812e650f1ffe911cbef2f8dea68c5fa05263cf55af7`. Its suffix is the image **configuration** digest, not a published registry manifest. The exact layer and archive hashes, configuration and filesystem census are mandatory. No private image is published.

The 8 December 2026 auxiliary builder update moved Go 1.26.12 and Go 1.27.5 to Alpine 3.25. Both pinned amd64 images contain BusyBox, busybox-binsh and ssl_client at `1.38.0-r9` and libcrypto3 and libssl3 at `3.5.10-r0`. These revisions meet Alpine 3.25 fixes for CVE-2026-140044, CVE-2026-124709 and CVE-2026-107494. [Alpine 3.25 security database](https://secdb.alpinelinux.org/v3.25/main.json)

The December 8 Trivy compiler and image identities were measured in a dedicated GitHub-hosted run. The existing reviewed-contract check rejected the new executable and the job uploaded diagnostic-only evidence. The production workflow requires successful exact-HEAD collection and compatibility verification. [Hosted diagnostic run](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/48147143673)

The replacement integrity method is `verified-upstream-source-reproducible-build-and-independent-govulncheck`. Runner-provided gh verifies Aqua's original archive attestation, constrained to repository, v0.75.0 source ref, exact source commit, signer workflow and archive subject. The original image binary must match its published archive. The runner token authenticates the GitHub API release metadata request and is available to gh on the host. The archive download and tool containers are credential-free. The rebuilt binary gets its own qualifications through reviewed source, compiler and checksum identities, repeated actual bytes, the current-HEAD hosted build and independent analysis.

Pinned govulncheck v1.8.0 analyzes the exact production command source twice with independent caches and analyzes the rebuilt ELF against fresh official Go vulnerability data. Every embedded module must appear in each analyzer SBOM. The previous x/crypto v0.58.0 graph produced the reviewed GO-2026-5932 OpenPGP module notice. Its affected packages and symbols were absent from the complete compiled graph and the independent ELF/PCLN readback. The v0.60.0 graph is beyond the affected range for the parent module and both source analyses and the binary analysis reported zero findings. The separately named OpenPGP module is outside the selected graph. The current notice inventory is empty. Source analysis, function readback and the exclusion of legacy github.com/docker/docker code still apply. The independent analyzer's checksum-pinned executable and build information are retained. [GO-2026-5932](https://vuln.go.dev/ID/GO-2026-5932.json)

The governed scanner requires zero HIGH/CRITICAL findings and exact raw/CycloneDX readback for all 380 Go module, root and stdlib PURLs. Self-scan records explicitly deny independent integrity authority. No scanner CVE exceptions or applicability waivers are allowed. The two rebuilt candidates and their builders have separate governed entries.

The read-only `trivy-candidate` CI job verifies upstream provenance, repeats the builds, performs independent analysis and exercises pinned BeanUtils vulnerable/patched/malformed fixtures, original and rebuilt rootfs, image scans, raw JSON, conversion, package/PURL readback and missing-database/severity failures. All comparison scans run offline without a Docker socket after an authoritative database refresh. The known vulnerable upstream scanner is an isolated comparison fixture with no repository scan authority. The container-security job also compares both scanners against exports of the actual application, PostgreSQL and Docker builder images. Package identities, all findings and configured failure statuses must agree. The original scanner rootfs must match the [reviewed set of seventeen tuples](../../scripts/verify-trivy-candidate-compatibility.py) by CVE, package, installed version and severity. The patched candidate must produce zero HIGH or CRITICAL findings. Empty package reports cannot establish a clean scan. A build identity or binary-only advisory result cannot admit a candidate with incomplete source analysis. Final-head hosted verification must independently complete these checks and the resource diagnostics before acceptance.

On December 16, 2026 the database revision `2026-12-16T01:11:48.179131099Z` recorded nine HIGH findings for the pinned reference rootfs, including CVE-2026-116591 in klauspost/compress v1.20.0. Revision `2026-12-16T07:07:06.149302015Z` raised seven existing entries from UNKNOWN to HIGH using Amazon vendor severity. Both retained collections identify the same Aqua database mirror, reference executable, 379 package URLs and 36 findings by CVE, package and version. CVE-2026-97044 and CVE-2026-97047 each contribute a standard-library and an x/net entry. CVE-2026-97048, CVE-2026-97049 and CVE-2026-97053 contribute one standard-library entry each. The Go advisories identify Go 1.27.5 as the fix on the 1.27 branch and x/net v0.64.0 as the fix for the two x/net entries. The governed candidate already uses both fixed versions. [Protected CI #1443 collection](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/49747302251/artifacts/16975554456) · [CI #1445 attempt 5 collection](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/49760113761/artifacts/17003323395) · [CVE-2026-116591](https://github.com/advisories/GHSA-fpmh-frq8-7rj8) · [GO-2026-7051](https://vuln.go.dev/ID/GO-2026-7051.json) · [GO-2026-7052](https://vuln.go.dev/ID/GO-2026-7052.json) · [GO-2026-7037](https://vuln.go.dev/ID/GO-2026-7037.json) · [GO-2026-7039](https://vuln.go.dev/ID/GO-2026-7039.json) · [GO-2026-7049](https://vuln.go.dev/ID/GO-2026-7049.json)

On December 17, 2026 Aqua database revision `2026-12-17T01:08:52.705384824Z` reclassified `CVE-2026-97050 / stdlib / v1.27.1` from UNKNOWN to HIGH and recorded an Oracle OVAL HIGH vendor severity. Revision `2026-12-17T13:12:33.173774472Z` reproduced the same exact blocking set on protected master and PR #560. The 36 advisory/package/version identities and 379 package URLs matched the December 16 collection. Go fixes this advisory in 1.27.5, the compiler already used by the governed candidate. The reference scanner reported zero findings for the rebuilt rootfs and image, and both retained source analyses and the binary analysis independently reported zero govulncheck findings. [CI #1453, attempt 2](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/49965977055/artifacts/17079425346) · [CI #1453, attempt 10](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/49965977055/artifacts/17130205980) · [CI #1454, attempt 9](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/49979623833/artifacts/17130270877) · [GO-2026-7038](https://vuln.go.dev/ID/GO-2026-7038.json)

Both compatibility paths mount a new, exclusively created mode-0700 runner-owned
`temporary` directory at `/tmp`, separate from read-only inputs, the fresh private
cache and retained evidence. The container runs as that owner's UID/GID with the
existing read-only rootfs, capability drop, no-new-privileges and CPU/memory/PID
limits. Trivy stages the OCI archive before go-getter makes another compressed
copy and extracts into the cache: a 128.03 MiB archive already needs more than
256 MiB scratch. The former reference-only tmpfs limit therefore failed even
though the first download completed. The existing actual-image disk-backed
boundary also accommodates the Java index blob exceeding 900 MiB.

Before downloading, `scratch-storage.json` records available runner-disk bytes
and the required free-space floor: 2 GiB for ordinary vulnerability DB staging
and extraction, 8 GiB when Java DB and actual-image analysis are needed. These
are headroom checks, not reservations or filesystem quotas; concurrent runner
usage and future DB growth can still exhaust disk. The finite runner filesystem
and existing job timeout bound this disposable allocation. Low space or any
download failure blocks compatibility, retaining a safe diagnostic and log;
there is no stale-cache fallback. Inputs, cache and scratch are removed on both
success and failure, existing output directories are rejected, and all three
are excluded from uploaded evidence and the Docker build context. No host
temporary root, checkout, socket or secrets are exposed through `/tmp`.

Both `build` and `container-security` take the successful `trivy-candidate` job's handoff through `needs`. The handoff identifies the repository, workflow run, producer attempt, candidate HEAD, and exact artifact IDs for the collection and required chunks. Each upload name includes the producer attempt. The pinned download action verifies ZIP digests and the loader checks the complete set of attempt-scoped directories, ordered chunk hashes and reconstructed payload hash. The producer and consumers check out the immutable event SHA, using the PR head SHA for pull requests. Scheduled runs use the SHA of protected master recorded by the schedule event.

Loaded source, SDK and binary evidence lives at `$RUNNER_TEMP/enterprise-shop-trivy` (locally, the system temporary directory), outside the checkout. The dedicated producer collects in `.tmp/trivy-candidate`. The loader reconstructs the original source and actual binary and image bytes and replays the independent trust and behavior checks against the checkout HEAD before loading the local image. Successful producers must upload the collection and every required chunk. Partial evidence from failed jobs is retained for fourteen days when present and cannot be selected through a successful producer handoff.

GitHub preserves outputs for jobs it skips during a rerun. A consumer-only retry can therefore reuse a successful earlier producer in the same run while its evidence is fresh. The archived database must use schema 2, have ordered timestamps, be younger than 48 hours, have an update interval of at most 48 hours and satisfy `now < NextUpdate`. Artifact retention and database validity have separate deadlines.

If the loader reports expiration, start a fresh CI run on the intended SHA or open the original run and rerun `trivy-candidate` with its dependents. From the CLI, use `gh run rerun "$run_id" --job "$producer_job_id"`, where the job ID is the numeric ID of `trivy-candidate` from the original run. This reruns the producer and its dependents on the original SHA. [GitHub Actions reruns](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs)

#### GitHub API evidence acquisition

`github_api.py` serves Trivy and Temurin VDR release metadata and live protected-master ruleset reads. The Trivy and ruleset steps use `GH_TOKEN` from the existing read-only runner context. The Temurin step receives the same runner token through `TEMURIN_VDR_GITHUB_TOKEN`. The client sends these credentials only to `https://api.github.com`, rejects API redirects, and requests revalidation of HTTP caches. Metadata must be valid JSON with unique keys, standard numeric constants, and a response size of at most 1 MiB. The public Trivy archive uses a separate credential-free download. It still has to match the SHA-256 digest in the release metadata before official attestation verification.

Each API GET gets at most three attempts within a 90-second wall-clock budget, including waits and network activity. Socket timeouts are capped at 15 seconds and at the remaining budget. Transient connection failures, timeouts, HTTP 500, 502, 503 and 504 use 1- and 2-second backoff. HTTP 429 and explicitly identified GitHub rate-limit responses are also eligible. The client honors valid `Retry-After` delay seconds or HTTP dates and uses the later of that delay and the primary limit reset when both apply. A primary limit requires a usable `X-RateLimit-Reset` and permits one post-reset retry. Secondary throttling without a usable delay waits at least one minute and backs off exponentially. If the next delay would exhaust the budget, the request fails immediately. [GitHub REST API rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api#exceeding-the-rate-limit)

Authentication failures, ordinary permission denials, missing resources, unexpected redirects, malformed evidence and policy violations fail immediately. Exhausted retries also fail the check. There is no fallback to cached evidence or anonymous requests after authenticated failure. Acquisition errors include a status or reason without request headers or response contents.

Normal CI collects Trivy resource evidence on its dedicated disposable GitHub-hosted
runner. To verify and use that evidence locally, download the exact collection and
payload artifacts from one successful producer on the current checkout SHA into
`.tmp/trivy-downloads/<artifact-name>/`. Substitute its producer attempt below.

```bash
python scripts/load-trivy-candidate.py --producer-attempt "$producer_attempt"
export TRIVY_IMAGE=local/enterprise-shop-trivy:sha256-8c27121a1573764e7a6c7812e650f1ffe911cbef2f8dea68c5fa05263cf55af7
```

An unavailable official dependency or advisory service blocks collection. Updating
source, SDK, module, analyzer or package identities requires a reviewed contract
change, repeated build and complete hosted verification. An officially patched
stable image would require independent measurement and its own executable
attestation contract.

Runner/gh/compiler publication compromise, defects in parsers/scanners and omitted upstream advisories remain trust limits. Reproducibility is linux/amd64 with two separate caches on the same hosted runner and pinned compiler, not diverse-compiler reproducibility. Scratch OS absence is explicit; Haskell/JDK/downloaded-tool coverage limits elsewhere in this document remain unchanged.

### Docker configuration and descriptor identities

Actual-image scanner comparisons retain the original inspected descriptor and a
metadata proof for each exported application, PostgreSQL and builder image. The
existing verifier checks the descriptor/configuration/layer chain; both exports
use the inspected immutable ID. Trivy's reported configuration digest must match
the independently verified configuration, including on Docker 29. The proof is
retained with the archive-byte receipt and revalidated before accepting results.

Docker's classic image store reports the configuration digest as `image inspect`
`Id`. The Docker 29 containerd store reports the target index or manifest digest.
These are different objects. The Ubuntu 24.04 to 26.04 hosted-runner transition
exposed this distinction on unchanged protected master; configuration bytes in
the reproduced deterministic archive survived load/save unchanged.

`auxiliary_binary_evidence.saved_configuration` verifies the full unfiltered
Docker export against the inspected immutable ID. A descriptor ID must resolve
through original, hash- and size-checked OCI blobs to exactly one linux/amd64
manifest, the exact configuration bytes, and every layer's compressed digest and
uncompressed diff ID. A configuration ID must hash the exact configuration and
bind every exported layer. Missing, ambiguous, linked, malformed, changed or
unsupported evidence fails closed. Platform-filtered exports can rewrite the
index and must not substitute for the inspected original index.

Reviewed configuration digests, deterministic archives, source/SDK/executable
hashes and vulnerability/provenance policy remain unchanged. Native Docker IDs
are retained separately in collection and running-Ryuk evidence; they do not
replace the reviewed configuration identity. The real Ryuk integration test
verifies its running immutable Docker ID through the same archive verifier,
then retains the existing socket and post-JVM cleanup checks. PostgreSQL
inspection remains read-only and still checks the effective gosu bytes and mode.
Builder/runtime collection additionally retains the original descriptor and
configuration bytes in small metadata archives after validating the full export.
Offline JDK provenance checks bind those bytes to the recorded native Docker ID,
BuildKit publisher identity, raw scanner report and SBOM. Layer/package and
vulnerability evidence remains separately required; metadata alone cannot pass it.
Exports need temporary disk space; concurrent changes and a compromised Docker
daemon/runner remain outside this verification boundary. No runner downgrade,
digest exception, tag-based authority or configuration normalization is used.

BuildKit's Docker 29 metadata can publish `containerimage.descriptor` and
`containerimage.digest` without `containerimage.config.digest`. The original OCI
proof must bind that exact descriptor digest and media type, plus its size when
published, through the unique linux/amd64 manifest to the actual configuration.
The reviewed descriptor profile contains only digest, media type and optional
size. An explicit configuration field remains mandatory to verify when present;
dual evidence must agree. `containerimage.digest` is a consistency check against
the verified native ID and cannot authorize an absent configuration/descriptor
publication on its own. Missing, conflicting or unprovable publisher evidence
fails closed. Docker-mode raw reports and SBOMs identify that verified native ID;
the configuration identity is retained separately. Original #1290 publisher and
OCI bytes are retained in the regression fixture without normalization.

Identity metadata rejects duplicate fields, non-finite JSON values, noninteger
OCI schema versions and malformed layer descriptors even in metadata-only proofs.
Layer hashing uses bounded buffers. This reviewed image profile permits at most
16 MiB per metadata member, 16,384 archive members, 8 GiB per decoded layer and
16 GiB per image/export. Inspection preflights temporary free space and limits
inspect/save commands to 15/90 seconds. Failure removes stale proofs; successful
proof publication is atomic and follows full layer and expected-config validation.

Reviewed Ryuk preparation records its running Python interpreter's absolute real
path and SHA-256, bound to the reviewed image config and verifier source bytes.
The integration test verifies that fixed preparation receipt and launches the
absolute interpreter with `-I`; it accepts no interpreter environment override
and performs no PATH search. Trusted preparation, runtime libraries and the
workspace remain boundaries; these fingerprints do not attest a compromised
runner or prevent concurrent modification by the same privileged actor.
Java SARIF is retained using the existing pinned artifact action so the actual
relative-command query result can be reviewed without changing queries or permissions.

Trivy source analysis retains bounded `source-termination.json` evidence beside
the unchanged fresh Go advisory acquisition. The uniquely named container is
bound to the repository HEAD and observed image; selected final state, effective
limits and OOM/kill/die/stop events distinguish termination from analyzer output.
Five-second samples retain private-cache free bytes/inodes, host memory availability,
and the owned cgroup's memory/PID counters and peak where the namespace permits
readback. A memory-event watcher capped at 20 reads/second retains counters before task cgroup removal;
unavailable counters are explicit. No environment or unrelated container/kernel logs
are collected. Sampling is capped at 400 records, the report at 1 MiB, and Docker
probes at five seconds. The original analyzer still has a 1,800-second timeout,
10 GiB memory, two CPUs and 512 PIDs. Final inspection precedes removal of the exact
owned container; its analysis cache is removed after both original analyses.
Diagnostic failures or missing/stale/unrelated evidence cannot authorize a successful
source analysis. Exit 137 and incomplete acquisition remain failures even when their
termination diagnostics are complete. Diagnose the cause from retained state/events
and resource counters; exit 137 alone does not establish OOM.

The source analyzer receives `GOMEMLIMIT=7GiB` inside the 10 GiB cgroup
with default Go concurrency. This target is soft. Earlier trials with
`GOMAXPROCS=1` reached the same RAM ceiling more slowly and charged
approximately 1.5 GiB of owned swap. The collector measures cgroup and
host headroom against the reviewed thresholds. Resource environment overrides
and changed hard limits are rejected. Filtered runtime settings are
read back from the owned container and bound into its diagnostic evidence.
Validation compares the exact reviewed key/value mapping without relying on
Docker's entry order. Identical or conflicting duplicate keys, missing/extra
settings, malformed entries and wrong values are rejected before constructing
an accepted mapping; the trailing JSON sentinel is required exactly once.
The report also records host CPU/affinity and disk/inode capacity, plus selected
owned-cgroup anonymous/file/kernel and available swap counters to assess actual headroom.
Accept this resource profile only with full valid source output, status zero,
fresh authoritative acquisition, complete compiled-module evidence and no OOM;
lower RSS alone does not establish completion or vulnerability acceptance.

Each of two independent complete source runs must finish below 900 seconds.
The analyzer retains the 10 GiB hard limit, 2 CPUs and 512 PIDs. Acceptance
requires a terminal RAM peak of at most 9 GiB, zero owned swap peak, zero
hard-limit and OOM events, and sampled host headroom of at least 3 GiB available
RAM and 2 GiB free swap. Both runs must complete with the full source graph,
verified analyzer and fresh official advisory acquisition.

The Docker task cgroup disappears on exit. Normal CI gives each source run a
unique systemd parent slice on a disposable Docker 29, Linux cgroup v2 runner.
The collector binds the running task to the exact container ID and its cgroup.
After exit and exact-container cleanup, it reads the hierarchical parent’s
kernel `memory.peak`, `memory.swap.peak` and `memory.events` twice before removing
the slice. The parent must be empty with the same device and inode and stable
counters. The terminal record is bound to the full analyzer exit, source output
and acquisition evidence. A late-allocation fixture and a small, bounded OOM
fixture demonstrate that the parent retains terminal peak and events after the
child disappears. Unavailable, conflicting or stale evidence blocks admission.

The job may provision one temporary 4 GiB swap file when free host swap is
below 2 GiB. Production collection requires the dedicated GitHub-hosted job
and passwordless sudo. Cleanup verifies the file’s identity, removes only that
file and preserves existing devices. The receipt covers provision, activation
and cleanup. The recovery step checks every provisioning journal, including when
the first cleanup wrote a failure record. It writes a separate recovery receipt
and preserves the original outcome. Host swap headroom and owned cgroup swap use
are measured separately.

The earlier CI #1287 and #1289 collections completed in 49.255 and 39.613 seconds.
Their retained peaks of 7,824,543,744 and 7,620,218,880 bytes were live samples.
The last observations preceded exit by about 0.36 and 1.81 seconds, and Docker
removed both task cgroups. The isolated Docker 29 run recorded these terminal
values at qualified source `8663f7dfddaddd58d238727e7198538f8c651ecf`:

| Source run | Duration | Terminal RAM peak | Min. available host RAM | Min. free host swap |
| --- | --- | --- | --- | --- |
| First | 31.77047 s | 8,810,778,624 B | 11,239,178,240 B | 4,294,868,992 B |
| Repeat | 31.470939 s | 8,637,120,512 B | 10,906,451,968 B | 4,294,868,992 B |

Both isolated runs exited zero, recorded zero owned swap and hard-limit/OOM
events, and cleaned the exact container and accounting slice. Normal CI must
generate its own terminal and compatibility records for the exact production
HEAD. [Historical Trivy artifact](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/45546055472/artifacts/14992246442)

CI #1377 ran the previous x/net v0.62.0 build against the December 10 Go advisory
database. The imported affected packages required govulncheck to wait for the
whole-program call graph. The completed source process exited zero but peaked at
10,737,426,432 B RAM and 1,028,165,632 B swap, and recorded 1,701 hard-limit
events. The collector skipped the independent run after the first exceeded
its budget. [CI #1377 collection](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/48692420449/artifacts/16477678459)

CI #1378 collected the x/net v0.64.0 rebuild and both cold-cache source runs under
the same budget. Their terminal peaks were 7,643,889,664 B and 7,150,051,328 B.
Both recorded zero swap use and zero limit or OOM events. The source and binary
reports used the same Go database revision as CI #1377 and had zero findings.
The diagnostic run retained these measurements when the old source manifest
rejected the new build identity. Production CI verifies the updated manifest
and repeats the full compatibility checks. [CI #1378 collection](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/48816295604/artifacts/16540453047)

### Update authority and infrastructure boundaries

Dependabot Docker directories are root and docker/postgres. The inspected [GitHub Actions parser](https://github.com/dependabot/dependabot-core/blob/3b68008e805baffb205e066abc61522083cb3f8b/github_actions/lib/dependabot/github_actions/file_parser.rb) reads uses declarations and excludes Docker references. Workflow env image strings and Ryuk's properties entry therefore lack automated update coverage. No repository workflow submits these image packages to GitHub's dependency graph; scanning does not imply Dependency Review coverage.

Maintainers own manual upstream release/advisory review; existing weekly rescans refresh recognized-package advisories without rewriting digests. No silent updater exists. Version/digest changes require normal PR review, amd64 resolution, executable/version checks, raw advisory/SBOM evidence and hosted regression compatibility. Receipt updates must review any new image's classification and ownership. Successful package scans do not automate advisory review for static/opaque binaries.

Application/JRE, PostgreSQL/base/bootstrap/test images, builder OS/JDK and Maven executable tooling keep separate ownership policies. Production PostgreSQL scans do not attest every test-base byte. GitHub runner provisioning, runner Docker daemon/BuildKit/default Dockerfile frontend/docker-init, downloaded analyzer modules, vendor/database completeness and sources outside the census remain distinct trust limits. Ryuk remediation requires fresh authoritative final-head package evidence; UPX comparison-tool native-library coverage, authenticated upstream image/source provenance and downloaded analyzer provenance remain separate limits. This policy does not claim all CI tools or the entire supply chain are covered.

CI validates the repository Dockerfiles, the application Docker builder stage, and the final local images used for the Enterprise Shop application and custom PostgreSQL database. These checks add supply-chain visibility without publishing images or changing runtime application/database behavior.

## CI architecture

The `container-security` job is separate from Maven verification and functional Docker validation so failures are easy to classify:

- Hadolint checks the root `Dockerfile` and `docker/postgres/Dockerfile`.
- Docker builds CI-local images from fresh bases with `--pull`, tagged `enterprise-shop/builder:ci`, `enterprise-shop/app:ci` and `enterprise-shop/postgres:ci`. Builder/runtime exports preserve BuildKit base and image provenance.
- Trivy `0.75.0` scans each final image for operating-system and application/library vulnerabilities and reuses a GitHub Actions cache for the scanner database.
- Raw Trivy JSON reports are generated without policy filtering before any blocking vulnerability gate runs.
- Trivy generates separate CycloneDX JSON SBOMs for the builder, application and PostgreSQL images before policy enforcement. The tar-installed Temurin JDK has a separate vendor advisory gate because Trivy does not recognize that distribution.
- JSON vulnerability reports and SBOM files are uploaded as temporary GitHub Actions artifacts.
- Component-aware HIGH validation and final blocking policy scans run after evidence upload.

The existing `docker-validation` job remains responsible for Compose configuration checks, PostgreSQL/bootstrap behavior, the full Compose stack, and the health endpoint smoke check. A passing Compose healthcheck proves the services started successfully; it does not prove the images have no known vulnerabilities.


The workflow event matrix is intentionally narrow:

| Event | `build` | `docker-validation` | `container-security` | `deploy-pages` |
| --- | --- | --- | --- | --- |
| Pull request | Yes | Yes | Yes | No |
| Push to `master` | Yes | Yes | Yes | Yes, after `build` |
| Weekly schedule | Yes | No | Yes | No |
| Manual `workflow_dispatch` | Yes | Yes | Yes | No |

`dependency-review` and `restore-pr-scope` run on pull requests. The restore job follows the scope decision on pull
requests and runs on protected-master pushes, the weekly schedule, and manual dispatch. [CI workflow](../../.github/workflows/ci.yml)

The scheduled run starts every Monday at `04:23 UTC` (`23 4 * * 1`). Maintainers can also select **CI** under the repository's **Actions** tab and use **Run workflow**; the scheduled container job explicitly checks out `master`; manual dispatch retains its selected workflow ref. These runs rebuild all three CI-local images with `--pull` and never publish them. Recurring scans matter because vulnerability intelligence and upstream base images change without a repository commit: a new policy-violating HIGH or CRITICAL finding is therefore detected by the next run.

Scheduled CI also regenerates Maven build-tool evidence against protected `master` and refreshes its advisory scan in the existing `build` job. Manual CI uses its selected workflow ref, allowing exact-head verification of an existing proposal; its container-security job uses the same selected workflow ref. Both build modes perform one verification lifecycle before generating build-tool evidence.

The external container tools and scan input are immutable while retaining readable source versions:

- Docker Hub, Hadolint `v2.14.0` scratch: `docker.io/hadolint/hadolint:v2.14.0@sha256:27086352fd5e1907ea2b934eb1023f217c5ae087992eb59fde121dce9c9ff21e` (`linux/amd64`; resolved child retained in auxiliary evidence)
- Reviewed source rebuild, Trivy `0.75.0`: `local/enterprise-shop-trivy:sha256-8c27121a1573764e7a6c7812e650f1ffe911cbef2f8dea68c5fa05263cf55af7` (`linux/amd64`)
- Docker Hub, Go `1.26.12-alpine3.25`: `docker.io/library/golang:1.26.12-alpine3.25@sha256:f815394e802e54d6f26564a4294d7da9a196f00c78b7029996f146e333bf6526` (`linux/amd64`; resolved child retained in auxiliary evidence)
- Docker Hub, Alpine `3.20`: `docker.io/library/alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc` (`linux/amd64`)

The supplied Docker Hub references are multi-platform OCI index digests, and CI explicitly pulls and inspects their `linux/amd64` images. OCI digests are registry- and repository-scoped, so changing only the registry while reusing a digest does not produce a valid reference. Before linting or scanning, CI verifies manifest availability, the locally resolved platform, and each tool's version or release identity. For gosu source, tag `1.19` is the human-readable upstream release identity and full commit `6456aaa0f3c854d199d0f037f068eb97515b7513` (`Update to 1.19`) is the immutable security identity. CI shallow-clones the tag, verifies its peeled commit and `HEAD`, and fails before govulncheck and policy enforcement if either differs.

Dependabot checks Docker dependencies weekly in `/` and `/docker/postgres`. This covers both Eclipse Temurin stages in the application Dockerfile and the PostgreSQL 18 Alpine base in the PostgreSQL Dockerfile. Updates are proposed for review with the `build(deps)` prefix and are never merged automatically. The root Docker configuration ignores only semantic-major updates of `eclipse-temurin`; it does not affect the separate PostgreSQL image, Maven dependencies, or GitHub Actions.

## Maven build-bootstrap integrity

Maven Wrapper 3.3.4 in `only-script` mode acquires `apache-maven-3.10.3-bin.zip` from the reviewed Maven Central HTTPS URL. The wrapper properties pin SHA-256 `2de8fb0ea3128cf57d070602a2aa05821647943e1e09bd36f29eb1f7b2bd935d`. Both launchers verify the digest before extracting a newly downloaded distribution. The Unix launcher also checks the configured pins before using its installed cache and bounds retries to the ZIP transfer. It publishes only a completed installation to the existing cache key. The application builder provides `curl` in the reviewed Temurin base and installs `unzip` before invoking the wrapper. The owning qualification records timeout and retry classifications, standalone and Docker probes, and cache provenance assumptions. [Maven ZIP acquisition and recovery](../testing/maven-3.10.3-qualification.md#maven-zip-acquisition-and-recovery)

The SHA-256 pin comes from the independently verified ASF release bytes. The qualification records the signer authority, detached OpenPGP verification, official SHA-512, and byte equality with the exact Maven Central ZIP. Repeat this verification and update the wrapper, policy checks, build-tool inventory, and evidence together for future Maven upgrades. [3.10.3 qualification](../testing/maven-3.10.3-qualification.md)

Maven Enforcer separately requires Java in `[21,22)` and Maven in `[3.9.15,)`; it checks build-tool compatibility after Maven starts, while the wrapper checksum protects the downloaded Maven archive before execution. This checksum is an integrity pin for the expected Maven distribution, not package signing or end-to-end provenance. It does not establish Apache account or release-process integrity, Maven plugin or dependency integrity, Maven Central availability, reproducible application bytecode, or vulnerability safety. Dependency and container vulnerability controls remain separate concerns.

## Maven build-tool advisory boundary

The `build` job owns a dedicated build-tool scan using the same pinned Trivy image and database authority as the image scans. It runs on ordinary pull requests, protected-master pushes, the weekly CI schedule, and manual CI dispatch. Pull-request checkout uses the event's exact head SHA; scheduled checkout uses `master`. Workflow permissions remain `contents: read`, with no dependency submission, privileged pull-request event, secrets, or persisted checkout credentials.

`scripts/build-tool-inventory.py` compiles a repository-owned Maven EventSpy and attaches it to the job's existing `clean verify`. The collector writes effective-model roots, authoritative Maven resolver identities, configured plugin descriptors, filtered classloader URLs, and successful goal executions. Its `observe-commands` operation discovers Maven goals in repository workflows, Dockerfile commands, and shell scripts, then observes goals whose complete plugin realms have not already executed. This currently adds only Docker's `dependency:go-offline`, without another verification lifecycle. Plugin goal prefixes come from matching embedded descriptors, never filenames. Collection also checks discovered commands against actual realm receipts; an added command cannot silently pass on old evidence. Dynamic goals and additional profiles fail closed pending separate authoritative evidence. The actual compiler and test-fork logs establish annotation processor paths, selected providers, booter artifacts, and Java agents. No Maven coordinate is derived from a filename.

The reviewed schema-2 contract is `.github/security/build-tool-inventory.json`. Boundary A retains twelve effective plugin roots, the directly invoked Dependency Plugin, and every resolved descriptor dependency. Install, Deploy, and Site currently have available realms without executed goals. All available realm members enter the complete SBOM; dependencies excluded in favor of Maven's own API retain inventory provenance, require reviewed distribution group/artifact authority, and are represented by the actual distribution versions in the SBOM. Configured, resolved, realm-available, and goal-executed are distinct states.

Boundary B blocks HIGH/CRITICAL findings in the mechanically proven authoritative execution set. `execution-scope.json` derives ownership from matching `MojoStarted`/`MojoSucceeded` records, complete actual realms, and the independent Maven debug goal plan, plus actual processor/provider/booter/agent paths and Maven distribution ownership. Fresh receipts partition the full reviewed inventory into executable and resolved-only PURLs. The ephemeral scope records both counts. Nine plugin roots execute during verification and the Dependency Plugin executes in Docker's direct command. The scanner re-collects the raw receipts and requires exact agreement with the generated scope before evaluating advisories. A manually reduced or stale subset fails.

The contract reviews dependency graphs, not a frozen execution allowlist. Binding or directly invoking an already inventoried plugin automatically promotes its entire observed realm into blocking ownership; no contract edit or package/CVE exception is needed. A shared package blocks if any authoritative executed owner uses it. New dependency graphs still require inventory review. The collector's deliberate `setupPluginRealm` resolves/registers available components without invoking their goals; only actual goal receipts grant plugin execution ownership. This is goal-level evidence, not bytecode-level reachability analysis or a claim about every class initializer.

The ownership boundary also includes both explicit processor paths, the actual Surefire/Failsafe JUnit Platform providers and booters, JaCoCo's runtime-classifier agent, and Mockito's explicit agent. Ordinary application/test classpaths remain under Dependency Review and existing application evidence. All 51 Maven distribution JARs must byte-match the reviewed artifacts resolved from Apache's published distribution POM, including JARs lacking embedded metadata. Unknown artifacts fail validation. The aggregate `pkg:maven/org.apache.maven/apache-maven@3.10.3?type=pom` PURL covers advisories attached to the Maven distribution.

The ephemeral CycloneDX 1.5 JSON artifact is `enterprise-shop-build-tools.cdx.json`, with root identity `enterprise-shop-build-tools`. Its complete, deterministic component list is checked against the contract before scanning. Material classifiers are encoded in Maven PURLs. Generated inventories, SBOMs, reports, effective models, and raw execution logs are uploaded as `build-tool-security-evidence`, including on failure; they are not committed. The versioned contract is a reviewed expectation, not a substitute for fresh execution evidence.

The scanner first requires a successful database update and then runs:

```bash
trivy sbom --skip-db-update --ignorefile /dev/null --list-all-pkgs \
  --exit-code 0 --format json --output enterprise-shop-build-tools.trivy.json \
  enterprise-shop-build-tools.cdx.json
```

The actual invocation runs inside the immutable Trivy image documented above. Exit status zero produces raw evidence; scanner/database errors still fail. `scripts/validate-build-tool-vulnerabilities.py` requires every input PURL and exact name/version in Trivy's readback and partitions HIGH/CRITICAL matches by validated execution ownership. `policy-result.json` preserves both `blocked` and `resolved_only` findings. Only `blocked` determines the advisory gate status. There are no CVE/package exceptions or inherited image/gosu exceptions. Unknown/omitted packages, malformed/truncated evidence, graph changes, missing starts/successes/plans/realms, and stale results fail before policy success. Isolated BeanUtils fixtures prove vulnerable HIGH detection, patched success, malformed input failure, and missing-database failure using the real pinned scanner.

Current Jetty HIGH findings remain visible in the full raw report and `resolved_only` evidence because the current Site realm has no authoritative executed goal. Success means **no blocking HIGH/CRITICAL findings in the authoritative execution set**, rather than no vulnerabilities. An isolated local `dependency:go-offline site:help` probe with the same contract promoted all Site realm members and blocked both Jetty findings; it is not a required repository command or a permanent Site exception.

CI #1289 blocked CVE-2026-102554 in Guava 33.7.1-jre bundled inside
the pinned Maven 3.10.0 distribution. Apache's distribution POM resolves Maven
Core and Embedder, which declare Guava directly; their parent manages that version.
The reviewed bootstrap JAR is `lib/guava-33.7.1-jre.jar`, SHA-256
`796d8e28ac64e83a47c4c5935a8fecc4682650a04bbdead738ef0f5a3a0e6c46`.
The affected JAR is absent from the Spring Boot plugin realm; that plugin's
Jackson overrides and PRs #496/#498 cannot replace Maven's bootstrap copy.
The verified Maven 3.10.3 distribution contains Guava 33.8.0-jre, above the
official fix at 33.7.2. The distribution, plugin-realm and execution inventories
must pass on the combined revision under the existing HIGH/CRITICAL gate.
The Maven qualification records the official ZIP and the executed class origin.
[Distribution qualification](../testing/maven-3.10.3-qualification.md)

Local reproduction requires a complete Java 21 JDK and Docker. From the repository root:

```bash
mkdir -p .tmp/build-tool-security
./mvnw -v > .tmp/build-tool-security/maven-version.txt
python scripts/build-tool-inventory.py prepare
./mvnw -B -X \
  -Dmaven.ext.class.path="$PWD/.tmp/build-tool-security/collector.jar" \
  -Dbuildtools.evidence="$PWD/.tmp/build-tool-security/verify.tsv" \
  -Dbuildtools.mode=verify clean verify > .tmp/build-tool-security/verify.log 2>&1
python scripts/build-tool-inventory.py observe-commands
python scripts/build-tool-inventory.py collect
python scripts/build-tool-inventory.py validate-bom
python scripts/scan-build-tools.py
```

Run these in a shell with `set -euo pipefail`; any failed command stops the gate. A managed environment may supply `BUILD_TOOL_SCAN_CA_BUNDLE` for a public CA trust bundle and `TRIVY_DB_REPOSITORY=ghcr.io/aquasecurity/trivy-db:2` for Trivy's standard database when its default mirror is unavailable. Neither changes the vulnerability authority or disables TLS validation.

When changing a plugin, processor, provider, or other reviewed dependency graph, collect fresh successful execution evidence and run `collect --review-contract .tmp/build-tool-security/candidate-contract.json`. This writes a candidate expectation for explicit comparison and review, removes previous scan-ready output, and does not emit a production SBOM. Review roots, every transitive, realm filtering, classifier identities, advisories, and compatibility before updating the maintained contract and rerunning normal collection. CI never accepts candidates automatically. Pure execution changes within an unchanged reviewed graph derive a new scope directly from receipts. New required Maven goals from those repository sources are automatically observed when their realm has not executed, and must supply complete collector/debug-plan evidence; resolving an available realm alone cannot substitute for an executed-goal receipt. A Maven distribution change additionally requires the authoritative archive verification described above and a new POM-resolution/byte-match inventory.

This boundary covers the current candidate's reviewed Maven-package categories for the observed single-project Linux Java 21 verification and direct Docker Maven commands. Docker/restore `package`, protected-base OpenAPI comparison, CodeQL `clean verify`, and the development Spring Boot command were audited separately for additional plugin roots; they introduce no Site/Install/Deploy execution. Different project inputs and profiles require separate evidence. Discovery covers literal commands in the root Dockerfile, workflow YAML, and repository shell scripts; commands constructed dynamically or introduced through other languages/external tooling require extending discovery and instrumentation. Declared goals alone never establish execution ownership. Changed bootstrap configuration, build extensions, Maven versions, fork topology, or log formats require review and otherwise fail. Builder OS/JDK/native-package advisory coverage is maintained separately below. Wrapper shell logic, arbitrary external downloads, class-initializer reachability, and other execution graphs remain distinct limits of the Maven build-tool control. Wrapper integrity, dependency review, final-image Trivy, Actions pins, CodeQL, and behavioral tests retain separate ownership. Advisory matches establish affected versions, not goal-specific exploitability. Current findings and proof are recorded in [the build-tool audit](../testing/build-tool-advisory-audit.md).

## Docker builder OS, native-package, and JDK boundary

The root Dockerfile has two reviewed security boundaries: `eclipse-temurin:21-jdk-jammy AS builder` and `eclipse-temurin:21-jre-jammy AS runtime`. The builder installs `unzip`, runs the checksum-pinned Maven Wrapper, and executes `dependency:go-offline` and `package` with the existing Maven cache mount. The runtime copies the packaged application into a separate JRE image. A clean final runtime scan cannot establish builder security.

The existing `container-security` job exports an ephemeral `enterprise-shop/builder:ci` using:

```bash
mkdir -p .tmp/container-security/builder
export BUILDX_METADATA_PROVENANCE=max
docker buildx build --pull --platform linux/amd64 --target builder --load \
  --tag enterprise-shop/builder:ci \
  --metadata-file .tmp/container-security/builder/builder-build.json .
```

It then exports the normal runtime image using the same BuildKit builder and local cache. This requires an additional target export and image load, not a deliberately separate full Maven build: unchanged builder instructions and the Maven cache are reused for the runtime export. Both exports resolve bases with `--pull`. Maximum BuildKit metadata preserves the actual base material digests, platform, target, and published configuration or original OCI descriptor identity; the policy binds the publisher to the original image bytes, checks the recorded base `image.resolvemode` is `pull` and that both exports used the same JDK base. Separate tags and artifacts keep the builder out of production output. Additional root Dockerfile stages or changed stage identities fail pending an explicit policy decision, including new artifact-producing stages.

PR checkout uses the exact event head SHA; scheduled checkout uses protected `master`; manual dispatch uses its selected ref. A recorded source SHA must match checkout and the event SHA. The same Monday `04:23 UTC` schedule rebuilds and rescans the builder alongside existing final-image checks. Before this change reaches protected master, the schedule is established by workflow/ref/provenance regression tests, not a claim that a scheduled builder run has already executed. Permissions remain read-only, checkout credentials are not persisted, and no secrets or privileged pull-request event are used.

`scripts/record-docker-builder.sh` records image IDs, JDK/JRE release files, Java properties, builder `javac`, Ubuntu identities, complete installed dpkg inventories, and JDK file paths for both application stages. `scripts/scan-docker-builder.sh` uses the existing pinned Trivy `0.75.0` digest and shared reviewed database/cache directory. It refreshes the vulnerability database, scans the builder with `--list-all-pkgs`, `--ignorefile /dev/null`, and no severity filter, and generates a separate CycloneDX 1.7 SBOM. Database, raw-scan, and SBOM exit statuses are retained independently. Scanner failures cannot be converted to empty clean reports.

The `docker-builder-security-evidence` artifact is uploaded with `always()` before policy enforcement and retained for fourteen days, including on vulnerability failure. It contains raw Trivy JSON, `builder.cdx.json`, build/image metadata, source/platform/Java/OS/dpkg comparison evidence, scanner statuses, and the JDK advisory input/provenance described below. A second `docker-builder-policy-result` artifact preserves the policy decision when valid evidence produces one. Missing or malformed evidence fails rather than synthesizing a success artifact.

`scripts/validate-builder-security.py evidence` requires the raw report and SBOM to identify the same built builder image and to represent every installed dpkg package, including the exact `unzip` version. Debian epochs and releases are retained when comparing Trivy's split version fields with dpkg and CycloneDX. Every HIGH or CRITICAL finding in the builder's recognized OS/library contents blocks, including unfixed findings. There are no builder exceptions, package wildcards, severity reductions, image-wide exclusions, or inherited runtime/PostgreSQL/gosu suppressions. Lower-severity findings remain in the unfiltered raw evidence.

### Tar-installed Temurin JDK advisory authority

The pinned Trivy image demonstrably does not inventory the Temurin JDK itself: this JDK is installed from an upstream tar archive under `/opt/java/openjdk`, rather than dpkg. The live builder raw report has Ubuntu and Java JAR results but no Temurin/OpenJDK distribution package; its CycloneDX likewise omits that distribution. Trivy's [v0.72.0 Java analyzer](https://github.com/aquasecurity/trivy/blob/v0.72.0/pkg/fanal/analyzer/language/java/jar/jar.go) recognizes JAR/WAR/EAR/PAR artifacts, not the JDK release file or JMOD/native runtime. Trivy's Java index is a JAR identity index, not JDK advisory coverage. The raw Trivy-generated SBOM is preserved without inventing a scanner-recognized JDK package.

`fetch-jdk` retrieves the latest published Eclipse Adoptium Temurin Vulnerability Disclosure Report on every run. The vendor aggregates OpenJDK Vulnerability Group advisories with NVD ratings into CycloneDX 1.4. The gate requires a published, non-draft, non-prerelease tag and the exact JSON and SHA-256 assets from that tag in `adoptium/temurin-vdr-generator`. The provenance records the tag, release and VDR asset IDs, publication timestamp, exact VDR SHA-256, canonical source URL and upstream immutability flag. The vendor manifest binds the VDR bytes to the selected filename, and each asset's GitHub SHA-256 is checked when GitHub supplies one. These checks establish byte integrity. Vendor publication remains the trust authority. [Adoptium Temurin VDR releases](https://github.com/adoptium/temurin-vdr-generator#releases)

Previously, release metadata and both assets each used a single `urllib` transfer with a 60-second socket timeout. CI #1359, attempt 1, ended the Temurin acquisition step with `HTTP Error 403: rate limit exceeded`. That log did not record the failing URL, response body or rate-limit headers, so it leaves the exact request and primary versus secondary classification unresolved. The observed throttling justifies using the existing read-only runner token for the shared GitHub API client. Local `fetch-jdk` runs anonymously when `TEMURIN_VDR_GITHUB_TOKEN` is unset. `GH_TOKEN` and `GITHUB_TOKEN` are ignored by this command. [CI #1359 container-security log](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/47246710312/job/144760433092)

Only the latest-release metadata GET uses the [bounded GitHub API acquisition policy](#github-api-evidence-acquisition), including its three-attempt maximum, 90-second deadline, 15-second socket timeout and classified rate-limit recovery. The two assets each use a single credential-free transfer with a 60-second socket timeout. They start at the verified `github.com` release URL and can follow one HTTPS redirect to `release-assets.githubusercontent.com`, using normal certificate verification. HTTP errors, unexpected redirects, TLS failures, timeouts, incomplete transfers and integrity errors end the asset acquisition. The asset timeout applies to socket operations. The container-security job retains its overall time limit.

Each acquisition clears the prior policy result, provenance, report and vendor manifest before contacting GitHub. Both assets and provenance are staged after checksum verification, then published with provenance last. Interrupted publication can leave incomplete files if the process is killed, but evaluation requires the matching provenance and VDR, and a previous policy result has already been removed. Scanner diagnostics can still be uploaded on failure. Use a separate evidence directory for each local verification run. A failed latest-release request fails the step without falling back to an older report.

Run the `test_builder_security.py` and `test_github_api.py` fixtures with `python -m unittest discover -s scripts/tests -p '<filename>'`. For a live local acquisition, run `python scripts/validate-builder-security.py fetch-jdk --directory <new-evidence-directory>`. The hosted `container-security` job exercises the authenticated acquisition, retains the original assets and provenance in `docker-builder-security-evidence`, then evaluates the VDR against the observed builder JDK. The full Python policy suite, Maven verification and hosted source and image gates remain part of qualification.

The gate binds the observed Eclipse Adoptium `JAVA_VERSION` to actual builder `javac`, compares affected versions within the Java 21 feature line, and applies HIGH/CRITICAL thresholds using the maximum published CVSS score (7.0/9.0). Adoptium's `vers:generic` entries encode OJVG's affected version and earlier within each feature line; they are not interpreted as exact-version-only matches. Repeated CVE records combine their published bounds and ratings; an incomplete duplicate requires a complete record with the same advisory description, and cannot remove its applicability or severity. Unknown version semantics, missing complete applicability, malformed scores, changed vendor, missing/tampered evidence, or failed retrieval fail closed. No CVE-specific JDK exception or reachability exclusion exists. This authority depends on the vendor's advisory completeness and publication cadence; a successfully fetched latest report does not independently prove that the vendor has published every new advisory.

Numeric affected versions and the observed `JAVA_VERSION` follow JEP 322's stable numeric grammar, including fifth and later downstream components. Comparison preserves every component, pads missing positions with zero for comparison only, and still partitions applicability by feature version. `+BUILD` and pre-release suffixes are not numeric bounds. Non-ASCII digits, leading zeros, trailing zero components, and malformed components fail. Inputs exceeding 256 characters, 32 components, or nine digits per component fail before integer conversion; affected ranges are limited to 4,096 characters and 32 bounds. Legacy `7u`/`8u` update bounds retain their feature exclusion with at most nine ASCII update digits. These limits bound parsing rather than truncate versions. Valid historical canonical bounds retain their ordering. Supporting this syntax does not resolve a generic CRITICAL finding for a distribution with a different fix lineage.

Observed Temurin identity retains the existing requirement for feature 21 and at least one additional numeric component. A bare `JAVA_VERSION="21"` is insufficient observed release identity, even though a feature-only numeric advisory bound remains valid. Five and later components remain supported without weakening this distinction.

The existing recorder does not measure effective trust-store bytes or certificate inventories. The standalone [exact-image certificate evidence collector](jdk-certificate-evidence-design.md) adds a Java 21 probe and independent store replay for a separately authorized collection. It is not wired into workflow acceptance or vulnerability enforcement. It supports only the reviewed default image/JVM context and rejects custom stores or overrides without proof. Every output remains **UNQUALIFIED**, with TLS-chain, signed-code and alternate-encoding behavior explicitly `NOT_TESTED`. No vendor announcement, version string, successful inventory or historical partial mitigation alone can clear a VDR finding.

The JDK release/Java/compiler files and vendor VDR are distinct from Trivy's recognized-package SBOM. The builder/runtime file comparison identifies compiler tools, JMODs and native libraries absent from the JRE, without claiming each is executed. The JDK gate evaluates the Docker builder distribution as a whole; it does not exempt a vulnerable component merely because a particular Maven goal appears unlikely to call it.

### Inventory and execution ownership

The maintained container policy scans installed recognized packages. Its scope is package inventory. Source audit shows Docker RUN instructions invoke the shell, `apt-get`, `rm`, `chmod`, and the Maven Wrapper. Cold wrapper provisioning uses curl, a SHA-256 utility, and `unzip`. A validated warm cache entry skips download and extraction. Inherited Wget, binutils, JDK utilities, and shared libraries remain in the image package census. The inventory-wide vulnerability threshold applies to those packages.

The Maven distribution and resolved plugin/processor/test tooling primarily reside in the `/root/.m2` BuildKit cache mount, which is not exported as builder image filesystem contents. The builder still contains the packaged application and recognized Java libraries, so some package identities overlap PR #458's independent build-tool evidence. The earlier audited scan overlapped 22 PURLs in its 266-component Maven inventory, including the packaged Hibernate processor and shared dependencies; it does not duplicate or replace the complete build-tool inventory or its execution-derived ownership. The build-tool policy and its resolved-only advisories remain unchanged.

| Environment/component | Repository evidence and ownership |
| --- | --- |
| GitHub-hosted Temurin 21 Maven and CodeQL builds | Java feature/version setup, Maven Wrapper integrity, build-tool execution/advisory evidence, tests and coverage; hosted runner OS/JDK provisioning is a GitHub/Adoptium trust boundary. Docker evidence does not attest those JDK bytes. |
| Application Docker builder | Fresh-base BuildKit provenance, installed OS/native packages and recognized Java libraries through Trivy, separate measured Temurin JDK identity and vendor advisory policy. |
| Final application runtime | Existing independent JRE-image Trivy HIGH/CRITICAL policy and CycloneDX; runtime user, image identity and application behavior remain unchanged. |
| Custom PostgreSQL image | A governed, immutable Go stage rebuilds gosu from the reviewed source and module locks; only its verified executable enters the PostgreSQL runtime stage. The Go image has separate OS/compiler advisory coverage. Final-image policy, SBOM, source/binary gosu analysis, dictionaries and targeted runtime package repairs remain required. |
| Compose database-role bootstrap | Executes the repository shell script inside the same custom PostgreSQL image, not a new image or application builder boundary. |
| Immutable Trivy/Hadolint tool images | Separate auxiliary policy below; builder evidence does not establish scanner integrity or Haskell executable advisory coverage. |
| Immutable Go govulncheck image | Separate auxiliary OS/Go policy below; installed gosu compiler identity remains distinct from the analysis compiler. |
| Immutable Alpine policy-test image | Scanner-policy fixture, not an application artifact-producing builder. |
| Dockerfile frontend, BuildKit and Docker daemon | Build execution infrastructure; recorded frontend/base materials do not constitute vulnerability or source-analysis coverage for all build infrastructure. |

Hosted runners, arbitrary downloads, vendor/scanner publication completeness, and dynamically constructed external commands remain separate limits. Auxiliary ownership is described below. This policy does not claim complete software-supply-chain coverage.

### Builder OpenSSL remediation

The first fresh builder scan found HIGH `CVE-2026-84782` in `libssl3 3.0.2-0ubuntu1.29`; the runtime stage's existing targeted installation already resolves the fixed `3.0.2-0ubuntu1.30`. The builder now adds only `libssl3` alongside its required `unzip` installation. It receives the maintained Jammy candidate during fresh builds without a blanket OS upgrade, base/JDK change, package-version freeze, or exception. The Wrapper policy's reviewed installation line is adjusted only for this compatible addition; Maven archive/version/checksum expectations are unchanged.

Focused offline regression coverage:

```bash
python -m unittest discover -s scripts/tests -p 'test_builder_security.py'
```

Local reproduction requires Docker and the pinned scanner variable above. Create the builder/runtime images with maximum BuildKit metadata using the workflow commands, set `EXPECTED_SOURCE_SHA` to the checkout SHA, then run `record-docker-builder.sh`, `scan-docker-builder.sh`, `validate-builder-security.py fetch-jdk`, and `validate-builder-security.py evidence`. The pipeline intentionally uploads collected evidence before the final gate; local users should retain that directory on failure. Ordinary Maven/CodeQL/PostgreSQL verification remains mandatory independently of these image checks.

## Java platform baseline

Java 21 LTS is the application compilation and runtime baseline. Maven compiles Java 21 source to Java 21 bytecode, GitHub Actions installs Temurin 21, and the application Dockerfile uses a Temurin 21 JDK builder and Temurin 21 JRE runtime. Maven Enforcer admits only JDK versions in `[21,22)`, so a build fails early if any build environment drifts to another Java feature release. After the security job builds the final application image, CI also runs `java` inside that image, prints its version information, and requires `java.specification.version` to equal `21` before scanning it.

Dependabot semantic-major updates for the root `eclipse-temurin` dependency are ignored to prevent an automated Docker-only change from breaking this deliberately aligned platform. This rule does not freeze the image: fresh builds still pull the current Java 21 tags, supported updates within the Java 21 line remain eligible for Dependabot, and the existing Trivy pipeline continues to inspect the resulting runtime image.

A future Java feature-release upgrade, including Java 25, is not permanently rejected. It must instead be proposed in an ADR or dedicated migration pull request that updates the whole platform coherently. Before adoption, that change must demonstrate application and dependency compatibility, run the full automated test and container-security suites, evaluate performance against the Java 21 baseline, and document a rollback to the previous Java 21 build and runtime images. A Java migration must not be accepted as an automatic two-line base-image update.

## Dockerfile linting policy

Hadolint enforces Dockerfile correctness and maintainability rules for both Dockerfiles. The CI command ignores only `DL3008` because the application runtime image intentionally receives security fixes from the maintained Ubuntu package repositories during image rebuilds instead of pinning a stale exact `apt` package version in source.

Local reproduction:

```bash
docker run --rm --platform linux/amd64 \
  -v "${PWD}:/workspace:ro" \
  -w /workspace \
  docker.io/hadolint/hadolint:v2.14.0@sha256:27086352fd5e1907ea2b934eb1023f217c5ae087992eb59fde121dce9c9ff21e \
  hadolint --ignore DL3008 Dockerfile docker/postgres/Dockerfile
```

Validate that Trivy itself can load the repository ignore policy before expensive image builds:

```bash
mkdir -p .tmp/container-security/trivy-cache

docker run --rm \
  -v "${PWD}/.trivyignore.yaml:/workspace/.trivyignore.yaml:ro" \
  -v "${PWD}/.tmp/container-security/trivy-cache:/root/.cache/trivy" \
  -w /workspace \
  local/enterprise-shop-trivy:sha256-8c27121a1573764e7a6c7812e650f1ffe911cbef2f8dea68c5fa05263cf55af7 image --scanners vuln --severity CRITICAL --exit-code 0 --format table --ignorefile .trivyignore.yaml docker.io/library/alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc
```

## Vulnerability scanning policy

Trivy scans both final images with the `vuln` scanner. The policy is:

- Every application-image `HIGH` or `CRITICAL` vulnerability fails CI after raw reports and SBOMs are uploaded. The application gate also requires a raw Trivy Java inventory with packaged application libraries and the same Maven PURLs, names and versions as the separately generated application CycloneDX SBOM. Both reports must identify the inspected application image.
- PostgreSQL-image `HIGH` findings pass only when every finding is the `stdlib` component at `usr/local/bin/gosu`. Any HIGH in Alpine, PostgreSQL, another package, or another target fails CI.
- The gosu source identity and upstream `govulncheck` steps are blocking and run before the component-aware PostgreSQL check. The path/package allowance is therefore valid only while that reachability check succeeds.
- PostgreSQL `CRITICAL` vulnerabilities remain subject to the exact, time-bounded `.trivyignore.yaml` exception described below; all other CRITICAL findings fail CI.
- Unfixed vulnerabilities are not ignored by default.
- Individual CVEs must not be silently suppressed.
- The raw application report retains all severities and uses an empty ignore file. Trivy's `UNKNOWN` severity remains visible in this evidence. An unrecognized severity, missing Java inventory or inconsistent application evidence fails validation.
- Exceptions are not vulnerability fixes. An expired exception must be removed, renewed with fresh evidence, or replaced by a remediation before the expiry date. Trivy `0.75.0` requires `expired_at` in `.trivyignore.yaml` to be an RFC 3339 timestamp, so the configuration uses the end of the UTC calendar day.

Local reproduction:

```bash
mkdir -p .tmp/container-security/trivy-cache .tmp/container-security/reports .tmp/container-security/sbom

docker build --pull --tag enterprise-shop/app:ci .
docker build --pull --tag enterprise-shop/postgres:ci docker/postgres

docker image inspect enterprise-shop/postgres:ci --format '{{json .Id}} {{json .RepoTags}} {{json .RepoDigests}} {{json .Created}}'
docker run --rm --entrypoint gosu enterprise-shop/postgres:ci --version
```

Generate the raw application report and the PostgreSQL HIGH/CRITICAL report:

```bash
docker run --rm \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "${PWD}/.tmp/container-security/trivy-cache:/root/.cache/trivy" \
  -v "${PWD}/.tmp/container-security/reports:/reports" \
  local/enterprise-shop-trivy:sha256-8c27121a1573764e7a6c7812e650f1ffe911cbef2f8dea68c5fa05263cf55af7 image --scanners vuln --list-all-pkgs --ignorefile /dev/null --exit-code 0 --format json --output /reports/enterprise-shop-app-trivy-raw.json enterprise-shop/app:ci

docker run --rm \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "${PWD}/.tmp/container-security/trivy-cache:/root/.cache/trivy" \
  -v "${PWD}/.tmp/container-security/reports:/reports" \
  local/enterprise-shop-trivy:sha256-8c27121a1573764e7a6c7812e650f1ffe911cbef2f8dea68c5fa05263cf55af7 image --scanners vuln --severity HIGH,CRITICAL --exit-code 0 --format json --output /reports/enterprise-shop-postgres-trivy-raw.json enterprise-shop/postgres:ci
```

Generate the application CycloneDX report using the [SBOM commands below](#sbom-artifacts), then validate the JSON evidence and run the final policy scans.

```bash
python -m unittest discover -s scripts/tests -p 'test_*.py'
python scripts/validate-container-vulnerability-policy.py application .tmp/container-security/reports/enterprise-shop-app-trivy-raw.json \
  --sbom .tmp/container-security/sbom/enterprise-shop-app.cdx.json \
  --image-id "$(docker image inspect --format '{{.Id}}' enterprise-shop/app:ci)"
python scripts/validate-container-vulnerability-policy.py postgres .tmp/container-security/reports/enterprise-shop-postgres-trivy-raw.json

docker run --rm \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "${PWD}/.tmp/container-security/trivy-cache:/root/.cache/trivy" \
  local/enterprise-shop-trivy:sha256-8c27121a1573764e7a6c7812e650f1ffe911cbef2f8dea68c5fa05263cf55af7 image --scanners vuln --severity HIGH,CRITICAL --exit-code 1 --format table enterprise-shop/app:ci

docker run --rm \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "${PWD}/.tmp/container-security/trivy-cache:/root/.cache/trivy" \
  -v "${PWD}/.trivyignore.yaml:/workspace/.trivyignore.yaml:ro" \
  -w /workspace \
  local/enterprise-shop-trivy:sha256-8c27121a1573764e7a6c7812e650f1ffe911cbef2f8dea68c5fa05263cf55af7 image --scanners vuln --severity CRITICAL --exit-code 1 --format table --ignorefile .trivyignore.yaml --show-suppressed enterprise-shop/postgres:ci
```

Use `--show-suppressed` on the PostgreSQL policy scan so reviewers can see when the scoped gosu exception was applied.

### Application Maven advisory coverage

Trivy evaluates the vulnerability records available in its database revision. It uses the global GitHub Advisory Database for Maven publisher advisories. Database freshness verifies the age and acquisition of that revision. The application gate verifies image and package readback. A publisher advisory can still be absent from the source database, as the retained unfiltered application scans demonstrated for CVE-2026-110879. Dependency Review evaluates GitHub's dependency graph, which can omit runtime transitives present in the image. [Trivy advisory sources](https://trivy.dev/latest/docs/scanner/vulnerability/#data-sources) · [C60.1 baseline scanner evidence](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/46355908906/artifacts/15350045987)

The repository owner or reviewer reconciles known publisher advisories when reviewing a dependency update, before a release with a changed Maven inventory, and when a publisher or upstream database changes an open coverage gap. Use the retained application SBOM to check the exact group, artifact and resolved version against the publisher or CNA ranges. Verify qualifier or range ambiguities against Maven ordering and ask the publisher for clarification where needed. Record the publisher and global advisory identifiers, affected and fixed versions, severity, retrieval and review dates, source links, exact image/SBOM identity, affected PURLs and scanner/database evidence in the corresponding security review. Record unavailable or contradictory evidence explicitly. Close the upstream coverage item after the mapped record and scanner recognition are verified with affected and patched identities. Close an application exposure after a reviewed patch or dependency removal is verified in the packaged inventory.

- CVE-2026-110879 affects the original Jackson 2 and Jackson 3 Databind identities. PR #518 installed the respective `2.21.9` and `3.1.9` application releases. Keep upstream ingestion under review while the publisher record is absent from the global feed. [FasterXML advisory](https://github.com/FasterXML/jackson-databind/security/advisories/GHSA-m8xf-2cr7-77ph) · [PR #518](https://github.com/Patrick1986Git/enterprise-shop/pull/518)
- CVE-2026-115876 affected the Jackson 2 YAML library previously packaged through Springdoc and Swagger. Springdoc 3.2.1 and Swagger Core 3.0.0 use Jackson 3. The application resolves `tools.jackson.dataformat:jackson-dataformat-yaml:3.1.9`, which includes the publisher's 3.1.1 fix. Spring MVC disables its generic YAML converter at the application HTTP boundary. Springdoc serializes generated YAML through its own writer, and production disables its documentation endpoints. Spring Boot configuration loading uses SnakeYAML directly. Reassess the parser and input boundary when adding a YAML mapper, converter or input feature. [FasterXML advisory](https://github.com/FasterXML/jackson-dataformats-text/security/advisories/GHSA-255r-36wv-4qpr) · [Springdoc 3.2.1](https://github.com/springdoc/springdoc-openapi/releases/tag/v3.2.1)

## pgJDBC CVE-2026-54291 remediation

CI run #490 detected `CVE-2026-54291` in `postgresql-42.7.11.jar`. The pgJDBC advisory identifies 42.7.11 as affected and 42.7.12 as the first fixed release for the SCRAM-SHA-256-PLUS channel-binding downgrade when `channelBinding=require` is used. Enterprise Shop's repository-controlled JDBC URLs do not set `channelBinding=require` (or another explicit channel-binding mode), so the vulnerable option is not enabled by the checked-in runtime configuration. Deployment operators can supply `DATABASE_URL`, however, and version-only scanners cannot establish the effective runtime connection options. The driver is therefore updated rather than suppressed.

Spring Boot 4.1.0 dependency management supplied pgJDBC 42.7.11 through its `postgresql.version` property. Enterprise Shop overrides that supported property to 42.7.12; it retains the existing runtime dependency declaration and does not add a duplicate dependency or change the Spring Boot line. This patch-only remediation does not change JDBC URLs, database identities, PostgreSQL server behavior, Flyway, or persistence mappings.

## Application OpenSSL CVE-2026-84782 remediation

Protected-master CI run #1075 found HIGH `CVE-2026-84782` in `libssl3` and `openssl` version `3.0.2-0ubuntu1.29`, inherited from the current `eclipse-temurin:21-jre-jammy` runtime image. Ubuntu Jammy security repositories provide fixed version `3.0.2-0ubuntu1.30`, so the runtime package-install layer explicitly includes `libssl3` and `openssl` alongside `curl`. This updates only the affected packages to the current maintained Jammy candidates during image rebuilds; it does not pin a version that would prevent later security updates or perform a broad operating-system upgrade.

## Application glibc CVE-2026-136270 remediation

CI run #1370 found HIGH CVE-2026-136270 in `libc-bin`, `libc6`, and `locales` at
`2.35-0ubuntu3.18`. Both Java 21 Jammy bases and the prior master build contained
these revisions. Canonical published the Jammy source fix at `2.35-0ubuntu3.19`.
Both application stages request the three installed binaries in their existing
authenticated APT transaction. The transaction uses current Jammy candidates and
fails if the index refresh fails or APT needs to remove a package.

The builder-security gate validates the reviewed APT commands and reads back
installed binary versions and source package names from both images. It requires
all three binaries and checks every installed binary from the `glibc` source against
the fixed revision with `dpkg --compare-versions`. The existing Trivy and SBOM
gates continue to inspect both images. [Ubuntu security notice USN-9730-1](https://ubuntu.com/security/notices/USN-9730-1)

## PostgreSQL c-ares CVE-2026-33630 remediation

CI run #496 found HIGH `CVE-2026-33630` in `c-ares 1.34.5-r0`, inherited by the PostgreSQL 18 Alpine image. Because Alpine provided the fixed `1.34.6-r0` package, the PostgreSQL Dockerfile applies a targeted `apk upgrade --no-cache c-ares` to the final image. No policy exception was added; CI rebuilds and rescans the final image through the existing raw-report, SBOM, and blocking-policy workflow.

## PostgreSQL libxml2 CVE-2026-86144 remediation

CI #1303 attempt 2 reported HIGH `CVE-2026-86144` in `libxml2 2.13.9-r2` in the
PostgreSQL 18 image based on Alpine 3.24.4. The signed Alpine v3.24 main
repository publishes the stable-branch security backport as `2.13.9-r3` for
x86-64. The final Docker stage adds `libxml2` to the existing selective upgrade.
It logs the installed version and uses Alpine's installed-package check to require
`2.13.9-r3` or later. The version check allows subsequent Alpine security
updates. The existing raw-report, SBOM, and vulnerability policy gates verify the
rebuilt image. [Alpine backport](https://github.com/alpinelinux/aports/commit/c7ab030c13f6ad20df0913a5f24c00734f214de8)

## PostgreSQL BusyBox CVE-2026-140044 remediation

CI #1362 reported HIGH `CVE-2026-140044` for `busybox`, `busybox-binsh`, and
`ssl_client` at `1.37.0-r31` in the PostgreSQL 18 image on Alpine 3.24.4.
The advisory concerns Alpine's `busybox-extras-openrc` HTTP service defaults.
The PostgreSQL image uses its database entrypoint and has no OpenRC HTTP service
installed. Alpine tracks the backport under the BusyBox source package, so all
three installed packages receive the fixed revision through the existing
targeted upgrade. The build logs their installed revisions and requires
`1.37.0-r32` or later for each. The existing PostgreSQL vulnerability gates
continue to evaluate the rebuilt image. [CVE record](https://www.cve.org/CVERecord?id=CVE-2026-140044) · [Alpine 3.24 backport](https://github.com/alpinelinux/aports/commit/b52cea3aa8201f39769a614bd1a3d422eafc8a1c)

## gosu GO-2026-6686 remediation

[GO-2026-6686](https://vuln.go.dev/ID/GO-2026-6686.json), also
[CVE-2026-61801 / GHSA-mjcv-p78q-w5fw](https://github.com/moby/sys/security/advisories/GHSA-mjcv-p78q-w5fw),
affects `github.com/moby/sys/user` before v0.4.1. Official gosu 1.19 contains
v0.1.0. Source govulncheck confirms `main -> SetupUser -> GetExecUserPath`;
binary analysis also reports the finding. Malicious account files can exhaust
memory while resolving users and groups. This is a reachable dependency finding.

The PostgreSQL entrypoint invokes `gosu postgres` before initialization and
server startup when launched as root. Compose mounts the database data directory,
not `/etc/passwd` or `/etc/group`; SQL role names do not select the OS user.
No checked-in application input supplies account-file bytes. The database
container nevertheless has a writable root filesystem. Deployment overrides and
compromised account files remain environmental risks, so constrained exposure
does not justify suppressing the finding.

Until a suitable official release is reviewed, the Dockerfile rebuilds the exact
gosu 1.19 commit with only `moby/sys/user` updated to v0.4.1. The
[receipt](../../.github/security/gosu/candidate.json) binds the source archive
checksum, immutable governed Go 1.26.12 image, module versions/checksums, patched
lockfiles and executable digest. Two builds use independent empty compiler caches
and must match each other and the reviewed digest. Builds retain symbols, disable
CGO and automatic toolchain downloads, and require linux/amd64. The executable
honestly records an unversioned `(devel)` main module; it is a repository rebuild.
The earlier Go 1.26.11 transition replaced the auxiliary Go 1.26.10 image after CI
#1304 attempt 2 blocked CVE-2026-107891 in musl and musl-utils and
CVE-2026-85091 in zlib. The reviewed Alpine 3.24.4 image contains the fixes
in musl and musl-utils `1.2.6-r3` and zlib `1.3.2-r1`. That executable
SHA-256 is `2ffe72a22a20f896e744d6298cf7465911f83f26e8d9b00ccd66fc45beb04f4c`.
The previous Go 1.26.10 build had SHA-256
`077de39980df05ec3897fbadf39a3105ddbd430e8fb714e9eb97b5bc57a8f094`.
[Alpine musl backport](https://github.com/alpinelinux/aports/commit/8f79d39391b46d6dbf1800fb68b8212a21d5ee2e) ·
[Alpine zlib backport](https://github.com/alpinelinux/aports/commit/0afa2da0e8c8051c6f8f64a7a388e5a259904245)
Only this executable enters the existing PostgreSQL 18 runtime stage. Optional
`proxy_ca` BuildKit secret mounts support trusted build proxies without adding
session certificates to the final image.

CI verifies the source tag/commit, overlays the two reviewed lockfiles and checks
every remaining source byte against the immutable Git tree. Installed ELF bytes,
compiler, dependency checksums and build settings must match the receipt before
the unchanged upstream source applicability wrapper runs. An additional binary
govulncheck is blocking. Text, JSON, installed bytes and runtime evidence are
retained in `auxiliary-container-policy-result`. Raw Trivy reports, CycloneDX
SBOMs and existing HIGH/CRITICAL gates remain mandatory. No exception or threshold
change is introduced; this executable does not need the earlier CVE-2025-68121
exception described below.

`scripts/test-gosu-runtime.py --image enterprise-shop/postgres:ci` exercises the
actual image: named/numeric UID/GID, supplementary groups, HOME, PID 1, exec status
and signals; bounded malicious account-file parsing; PostgreSQL 18 startup,
restart, dictionary loading, logical restore and ownership. It uses uniquely
labeled disposable containers and volumes. Ordinary Java Testcontainers tests
remain required; their upstream image alone cannot validate the rebuilt gosu.

The account-file fixtures use synthetic records with `x` credential placeholders.
The writer checks both record sets before creating files and permits only the
exact malformed account line needed by the parser-limit regression. Guard tests
preserve every parser input byte and reject unexpected credential fields.

A newer PostgreSQL tag alone does not demonstrate a fix while its gosu is still
affected. Switching privilege-transition tools, accepting a package waiver or
using an unverified binary does not preserve the reviewed security boundary.
A future official replacement requires the same provenance and runtime checks.

## gosu CVE-2025-68121 triage

CI run #481 failed only at PostgreSQL CRITICAL policy enforcement because Trivy detected `CVE-2025-68121` in the Go standard library metadata for `usr/local/bin/gosu`, inherited from the official PostgreSQL Alpine image then in use. The Enterprise Shop PostgreSQL Dockerfile only copies Polish full-text-search dictionary files into that base image.

The official gosu security policy says generic binary scanners can report Go CVEs for packages that gosu never invokes and asks reporters to validate reachability with `govulncheck-with-excludes.sh`. gosu `1.19` source imports `os`, `os/exec`, `runtime`, `syscall`, `github.com/moby/sys/user`, and `golang.org/x/sys/unix`; it does not import or call `crypto/tls`. The CI job therefore runs the upstream gosu `1.19` govulncheck wrapper before applying the exception.

The repository-level `.trivyignore.yaml` contains one path-scoped exception:

- ID: `CVE-2025-68121`
- Path: `usr/local/bin/gosu`
- Expiry: `2026-10-31` (`expired_at: "2026-10-31T23:59:59Z"`)
- Reason: upstream gosu govulncheck analysis classifies the affected `crypto/tls` TLS session-resumption certificate-validation path as unreachable from gosu `1.19`.

No package-wide, image-wide, wildcard, unfixed, or blanket Go standard-library suppression is configured. A different CRITICAL finding in gosu, PostgreSQL, Alpine, the Java runtime, or the application remains outside this exception and fails CI. Scheduled scans keep the CVE visible in the unfiltered raw report, and the policy gate fails once the exception expires. The `2026-10-31` deadline is not automatically extended; changing it requires a reviewed source change supported by fresh evidence.

The same evidence-first rule applies to gosu HIGH findings: Trivy reports vulnerabilities from the Go version and package metadata embedded in the inherited binary, while `govulncheck` analyzes whether vulnerable symbols are reachable from gosu. The raw findings remain visible because a successful reachability analysis is contextual risk evidence, not a patched binary. A newly reachable result, changed source identity, non-`stdlib` package, or target other than `usr/local/bin/gosu` fails the workflow instead of being ignored.

To reproduce the upstream gosu applicability check locally:

```bash
rm -rf .tmp/gosu-source

GOSU_SOURCE_TAG=1.19
GOSU_SOURCE_COMMIT=6456aaa0f3c854d199d0f037f068eb97515b7513

git clone \
  --depth 1 \
  --branch "${GOSU_SOURCE_TAG}" \
  --single-branch \
  https://github.com/tianon/gosu.git \
  .tmp/gosu-source
cd .tmp/gosu-source

resolved_tag_commit="$(git rev-parse "refs/tags/${GOSU_SOURCE_TAG}^{commit}")"
test "${resolved_tag_commit}" = "${GOSU_SOURCE_COMMIT}"
test "$(git rev-parse HEAD)" = "${GOSU_SOURCE_COMMIT}"
test -x govulncheck-with-excludes.sh
test -f version.go
grep -F 'const Version = "1.19"' version.go

cd ../..
cp docker/postgres/gosu/go.mod docker/postgres/gosu/go.sum .tmp/gosu-source/
GOSU_GOVULNCHECK_IMAGE=docker.io/library/golang:1.26.12-alpine3.25@sha256:f815394e802e54d6f26564a4294d7da9a196f00c78b7029996f146e333bf6526 bash scripts/run-gosu-govulncheck.sh
```

## SBOM artifacts

An SBOM is a machine-readable inventory of image operating-system packages and application components. CI generates CycloneDX JSON SBOMs and uploads them as GitHub Actions artifacts:

| Image | SBOM artifact | File |
| --- | --- | --- |
| `enterprise-shop/app:ci` | `enterprise-shop-app-sbom` | `enterprise-shop-app.cdx.json` |
| `enterprise-shop/postgres:ci` | `enterprise-shop-postgres-sbom` | `enterprise-shop-postgres.cdx.json` |

Raw vulnerability scan JSON reports are uploaded as the `container-vulnerability-reports` artifact. Artifacts are retained for 14 days and can be downloaded from the **Artifacts** section of the completed pull request, push, scheduled, or manual workflow run page. Generated SBOMs and scan reports are temporary evidence and must not be committed.

Local SBOM generation and validation:

```bash
docker run --rm \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "${PWD}/.tmp/container-security/trivy-cache:/root/.cache/trivy" \
  -v "${PWD}/.tmp/container-security/sbom:/sbom" \
  local/enterprise-shop-trivy:sha256-8c27121a1573764e7a6c7812e650f1ffe911cbef2f8dea68c5fa05263cf55af7 image --format cyclonedx --output /sbom/enterprise-shop-app.cdx.json enterprise-shop/app:ci

docker run --rm \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "${PWD}/.tmp/container-security/trivy-cache:/root/.cache/trivy" \
  -v "${PWD}/.tmp/container-security/sbom:/sbom" \
  local/enterprise-shop-trivy:sha256-8c27121a1573764e7a6c7812e650f1ffe911cbef2f8dea68c5fa05263cf55af7 image --format cyclonedx --output /sbom/enterprise-shop-postgres.cdx.json enterprise-shop/postgres:ci

python -m json.tool .tmp/container-security/sbom/enterprise-shop-app.cdx.json >/dev/null
python -m json.tool .tmp/container-security/sbom/enterprise-shop-postgres.cdx.json >/dev/null
```

## GitHub Actions provenance

GitHub Action release tags and major-version aliases can be moved by their repository owner, so CI executes external actions by their immutable full commit SHA. An adjacent release-version comment keeps each dependency reviewable and gives Dependabot's existing `github-actions` updater the release identity it needs to propose SHA and comment updates; updates remain subject to normal review and are not auto-merged.

All repository checkouts are read-only and explicitly set `persist-credentials: false`, preventing the workflow token from remaining in Git configuration after checkout. The Pages deployment continues to use only its narrowly scoped job permissions and does not require a Git push.

Run the provenance policy and its tests locally before changing a workflow:

```bash
python scripts/validate-github-actions-policy.py
python -m unittest scripts.tests.test_validate_github_actions_policy
```

The local validator enforces reference shape, checkout policy and the reviewed CI/CodeQL configuration boundaries; it cannot prove that a commit exists in the named repository or matches the adjacent release comment. Verify the official tag-to-commit mapping separately. Successful GitHub job preparation confirms that the repository can resolve the referenced commit, but does not independently validate the version comment.

Before accepting an action update, resolve the intended release in the official repository and verify both the tag and commit object, for example:

```bash
git ls-remote https://github.com/actions/checkout.git refs/tags/v7.0.0
# Clone the official repository when the tag is annotated, then compare its peeled commit:
git rev-parse 'refs/tags/v7.0.0^{commit}'
```

Use the resulting 40-character lowercase commit SHA in `uses:` and retain the exact release tag in the comment. Never copy a commit from a fork.
