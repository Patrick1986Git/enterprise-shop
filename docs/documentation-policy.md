# Documentation policy

This policy defines how project documentation is maintained. It is the repository rule set for contributors and Codex sessions until a later task explicitly changes it.

## Current policy

### API documentation source of truth

API behavior must be described by the application code and verified behavior, not by manually maintained endpoint inventories. The stable source of API behavior is:

- Spring MVC controller mappings
- request and response DTOs
- Bean Validation and custom validation annotations
- centralized exception and error contracts
- security configuration and method-level authorization
- OpenAPI annotations where present
- automated tests that verify API behavior

Generated API documentation is the source of truth for endpoint contracts. Manual Markdown files must not duplicate endpoint lists, request/response tables, field catalogs, status-code matrices, or other API contract details unless a task explicitly requests a temporary or exceptional manual document.

When an endpoint is added or changed, contributors and Codex must update the relevant controllers, DTOs, validation annotations, exception/error contracts, security rules, OpenAPI annotations, and tests so future generated documentation remains correct.

### Generated documentation artifacts

Generated artifacts are build outputs for now and must not be committed unless a later project decision explicitly changes this rule. This includes, but is not limited to:

- `openapi.json`
- `openapi.yaml`
- generated Swagger UI bundles
- `target/generated-docs`
- other generated static API documentation outputs

SpringDoc exposes generated documentation locally, and the production profile disables both runtime OpenAPI and Swagger UI. `OpenApiDocsSmokeTest` generates and checks the contracts and public site in the Maven test lifecycle. CI uploads the generated outputs as build artifacts. See the [API documentation overview](./api/overview.md) for generation, compatibility checks, artifact retention, and publication.

### Public Pages and complete CI artifact boundary

GitHub Pages is the project's intentionally narrow public documentation product surface. It may publish only the generated `public-api` group, which is intended for unauthenticated external consumers. The aggregate OpenAPI document and the customer, ADMIN, webhook, and system groups remain in the complete, non-Pages `openapi-docs` CI artifact for build validation and review.

Because this repository is public, neither the CI artifact nor the source code is a confidentiality or authorization boundary, and ADMIN endpoint existence is not secret. Limiting Pages reduces direct publication through stable URLs and machine-readable discoverability; runtime authentication and authorization remain the protection for privileged operations.

The Pages bundle is generated fail closed: its file set and index links are restricted to the approved public group, and semantic validation must reject ADMIN, actuator, customer-only, and webhook paths even if they are introduced under an unexpected filename. New or reclassified OpenAPI groups must not be added to Pages until this policy explicitly identifies them as public and regression coverage proves the resulting contract is public-safe.

All generated JSON contracts—the default aggregate document plus `all-api`, `public-api`, `customer-api`, `admin-api`, `webhooks-api`, and `system-api`—are backward-compatibility surfaces. Pull-request CI generates their baseline from the exact protected-base commit and validates its provenance; it does not commit generated documents or depend on artifact retention. The structural policy and local reproduction procedure are documented in `docs/api/overview.md`. A compatibility failure detects a client-visible change but does not decide whether that change is desirable. No intentional-break bypass is authorized until repository owners define a reviewed approval policy; compatibility checking must not be globally or silently skipped.

Both the public Pages specifications and the complete CI specifications remain uncommitted build outputs.

## Manual documentation scope

Manual documentation under `docs/` should capture durable knowledge that is not safely or usefully generated from code. Appropriate manual documentation includes:

- architecture and cross-cutting design
- module responsibilities and boundaries
- operational procedures and runbooks
- setup and local development workflows
- database migration strategy and conventions
- testing strategy and quality gates
- ADRs and design decisions
- security model explanations

Manual documents may link to generated API documentation locations or explain how generated documentation is produced, but they should not restate generated endpoint contracts.

## What must not be duplicated manually

Do not manually maintain Markdown copies of:

- complete endpoint inventories
- request and response schemas
- DTO field tables
- validation constraint tables
- authentication and authorization matrices for every endpoint
- status-code matrices for every endpoint
- example payload catalogs that are intended to be contract references

If this information is needed, it should come from generated OpenAPI documentation, tests, or focused examples in executable or generated form.

## Guidance for future Codex API changes

For future tasks that add or modify API behavior, Codex should:

1. Update the code-level API contract first: controllers, DTOs, validation annotations, security rules, error handling, and OpenAPI annotations where applicable.
2. Add or update automated tests that prove the contract and protect generated documentation accuracy.
3. Avoid adding manual endpoint tables or duplicated request/response documentation to Markdown.
4. Update manual docs only when the change affects architecture, module responsibilities, operations, setup, migrations, testing strategy, security model explanations, or recorded design decisions.
5. Leave generated OpenAPI/static documentation artifacts uncommitted unless the task explicitly changes the repository policy.

## Manual documentation review

Use the [documentation index](./README.md) to locate maintained guidance. Keep current operating instructions, architectural decisions, future designs, and historical qualification evidence identifiable. Review behavior claims against their owning implementation, configuration contracts, workflows, and tests. CI's OpenAPI generation and compatibility checks cover generated API contracts.

### Documentation consistency

From the repository root, run the offline check with Python 3 and Git. Add new documents to Git's index so the check can see them.

```bash
python3 scripts/validate-documentation.py
```

The required CI `build` job runs the same read-only check. The workflow policy requires that step to run unconditionally. The validator requires a direct link from [the index](./README.md) to each other tracked `.md` file under `docs/`. It checks links in those documents and tracked top-level Markdown. Use ordinary inline links for concrete runbook references to scripts, test files, configuration, and the [Flyway migration directory](../src/main/resources/db/migration/).

The check supports single-line inline links to tracked files and directories, including repository-root paths, percent escapes, angle-bracket destinations, and Markdown punctuation escapes. For Markdown fragments, it checks GitHub-style slugs for ATX headings (`#` through `######`), including duplicate suffixes. It skips fenced and indented code blocks, single-line code spans, HTML comments, and external URLs. Reference-style or multiline links, custom HTML anchors, complex heading markup, non-Markdown fragments, shell commands, and bare prose references require review.

The [technology pins table](./architecture/overview.md#technology-pins) is the validator's only managed text. It reads the declared Spring Boot parent and `java.version` from [the POM](../pom.xml), the Maven distribution from [Wrapper properties](../.mvn/wrapper/maven-wrapper.properties), the literal final PostgreSQL `FROM` reference from [its Dockerfile](../docker/postgres/Dockerfile), and the distinct compiler versions from the reviewed [Ryuk receipt](../.github/security/ryuk/candidate.json) and [gosu receipt](../.github/security/gosu/candidate.json). Link to these pins or the owning [Dockerfile](../Dockerfile), [Compose file](../docker-compose.yml), or workflow when a reader needs the current setting.

When an upgrade changes one of these facts, the check identifies the expected value and source for each differing row. Update the source first, refresh explicitly, review the table diff, and rerun the check. Refresh writes only between the table markers.

```bash
python3 scripts/validate-documentation.py --write
```

Use the [Maven dependency snapshot](./testing/maven-dependency-snapshots.md) for resolved project versions and scopes, including Hibernate ORM and application Jackson. Use [build-tool evidence](./operations/container-security.md#maven-build-tool-advisory-boundary) for plugin realms, compiler processor paths, and Maven distribution libraries. Use the actual executable archive or final-image evidence to establish what shipped. Security qualifications depend on their reviewed receipts and evidence.

### Dependency impact review

For a Dependabot or toolchain update, use the PR base commit for `base_sha` and check out its candidate as `HEAD`. The report compares those committed trees. The offline consistency check uses working-tree files.

```bash
python3 scripts/validate-documentation.py --impact "$base_sha"
python3 scripts/validate-documentation.py --impact "$base_sha" --snapshots "$base_snapshot" "$head_snapshot"
```

The first command compares the six source facts and explicitly reports that resolved evidence is unavailable. For the second, pass directories with complete [Maven snapshot bundles](./testing/maven-dependency-snapshots.md#collection-and-reconciliation). The report reconciles their Maven inputs and normalized graphs, checks receipt digests, and binds each checkout SHA and POM digest to the corresponding Git commit. Obtain hosted bundles from the matching workflow run and attempt. The local receipt checks establish internal consistency and commit binding. GitHub run and artifact metadata establish hosted origin.

The report names changed values or selected Maven coordinates and scopes, then lists the maintained pages that may need review. Use the owning source and tests to recheck default behavior, configuration semantics, and operational or compatibility guidance. Update prose and audit versions only when that review supports a change. The advisory report permits a dependency update with no documentation edits when the guidance still applies.

Impact coverage is limited to the six facts and selected coordinates in [the validator](../scripts/validate-documentation.py). Use the existing build-tool and packaging evidence for changes in those areas. Historical qualification and advisory records remain manually owned because their versions record what was tested at the time. The ordinary link checks still apply to those records.
