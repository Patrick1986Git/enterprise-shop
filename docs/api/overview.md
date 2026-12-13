# API documentation overview

API contract documentation is generated from the Spring MVC controllers, DTOs, validation annotations, exception/error contracts, security configuration, OpenAPI annotations, and automated tests. Generated API documentation is the source of truth for endpoint contracts.

The [documentation policy](../documentation-policy.md) governs generated contracts, manual guidance, and the publication boundary.

## Runtime documentation entry points

When the application is running locally, SpringDoc exposes API documentation through the configured OpenAPI and Swagger UI endpoints:

- OpenAPI JSON: `http://localhost:8080/api-docs`
- Grouped OpenAPI JSON: `http://localhost:8080/api-docs/{group}` for stable SpringDoc groups such as `all-api`, `public-api`, `customer-api`, `admin-api`, `webhooks-api`, and `system-api`
- Swagger UI: `http://localhost:8080/swagger-ui/index.html`

The `prod` profile disables the runtime OpenAPI endpoints and Swagger UI; local development and CI documentation generation remain enabled. These runtime endpoints are generated from the application. Generated files such as `openapi.json`, `openapi.yaml`, Swagger UI bundles, and `target/generated-docs` are build artifacts and must not be committed under the current policy.

## CI-generated OpenAPI artifacts

`OpenApiDocsSmokeTest` generates and validates JSON and YAML from the SpringDoc runtime contracts during the Maven test phase. The `openapi-docs` GitHub Actions artifact contains the default OpenAPI document and all configured groups.

CI also packages a lightweight public documentation site as the `api-docs-site-<build attempt>` GitHub Actions artifact. The site contains an `index.html` page linking only to the public API JSON/YAML files. The separate `openapi-docs` build/review artifact retains the aggregate document and the customer, ADMIN, webhook, and system groups. In this public repository, that artifact and the source code are not confidentiality boundaries; restricting Pages reduces direct publication and machine-readable discoverability rather than making privileged routes secret. Runtime authentication and authorization remain the protection for privileged operations. Pull request builds are validation-only: they run the documentation generation checks and upload both artifacts for review, but they do not publish GitHub Pages.

The two build uploads use the repository's Actions artifact retention settings. The Pages deployment upload uses the Pages action's short staging retention. Publication of an Actions artifact and deployment of the public site are separate steps. The OpenAPI compatibility job regenerates its baseline on each pull request, so it remains independent of artifact expiration.

The repository has public GitHub Pages configured with GitHub Actions as the publishing source. The [CI workflow](../../.github/workflows/ci.yml) deploys the public-only site from `target/generated-docs/site/` after a successful build on a push to `master`. The bundle contains `index.html`, `public-api.json`, and `public-api.yaml`. Semantic generation tests reject ADMIN, actuator, customer-only, and webhook paths. The workflow uses the `github-pages` deployment environment and GitHub's built-in Pages permissions. [Public API documentation](https://patrick1986git.github.io/enterprise-shop/)

The deploy job downloads and digest-checks the exact artifact ID from its successful build dependency. A failed-job rerun can reuse that ID from an earlier build attempt of the same run. Each execution of the deploy job uploads and selects `github-pages-<deploy attempt>` so artifacts retained from earlier attempts cannot collide. The official deployment action fails if its exact name lookup returns zero or multiple matches. For a confirmed lookup failure before deployment creation, use **Re-run failed jobs** to preserve the successful build and give the deploy job a new attempt name. Manual dispatch does not exercise this master-push deployment path.

Generated OpenAPI files are written under `target/generated-docs/openapi/`, and the static site is written under `target/generated-docs/site/` during the build. These directories are build output only and must not be committed.

## Backward-compatibility gate

Pull requests compare all seven JSON contracts (`openapi`, `all-api`, `public-api`, `customer-api`, `admin-api`, `webhooks-api`, and `system-api`) with documents generated independently from the pull request's exact protected-base SHA. The aggregate document protects the complete API, while the audience documents also detect accidental movement between consumer groups. Duplicate findings are consolidated and list every affected document. YAML remains a generated review format, but JSON is the canonical machine-comparison format because each pair is produced from the same runtime model.

The baseline is not committed and is not downloaded from a retained artifact. CI checks out `github.event.pull_request.base.repo.full_name` at `github.event.pull_request.base.sha` into an isolated directory with persisted credentials disabled, verifies the checkout SHA and repository identity, runs that revision's `OpenApiDocsSmokeTest` under the same canonical `SPRING_PROFILES_ACTIVE=test` generation profile as the candidate, and writes an exact repository/SHA provenance manifest. Missing, malformed, incomplete, externally referenced, or incorrectly provenanced baseline input fails the comparison closed. This avoids generated-source duplication and artifact-retention or moving-branch races. It costs one focused Spring test execution per pull request; unlike running the candidate's generator against old source, it uses the trusted base revision's own pinned Maven build definition.

The repository-owned `scripts/openapi_compatibility.py` checker uses only the Python standard library and understands OpenAPI 3.x structure; it is not a textual JSON diff and adds no application dependency or external CI action. Request compatibility is contravariant: the new server must keep accepting the old input set, so new enum restrictions, removed enum values, tighter numeric/string/array/object bounds, nullable-to-non-nullable changes, and newly required properties are rejected. Response compatibility is covariant: the new server must stay within the old output set, so enum widening or removal, relaxed/removed bounds, non-nullable-to-nullable changes, and required-to-optional properties are rejected. Type or format changes, removed paths/operations/parameters/responses/media types/properties, operation ID changes, required parameters/bodies, and every documented security-requirement change are also rejected. Security detection is deliberately symmetric: both adding and removing requirements require review even when one direction is security-positive. Additive endpoints, optional request properties, additive response properties, and response constraints that only narrow possible output are allowed.

The checker resolves local schema, response, parameter, request-body, and path-item references in their corresponding OpenAPI locations. OpenAPI 3.1 schema-reference siblings are applied over the referenced schema. External references, references to a wrong component kind, unresolved or cyclic references, non-object targets, sibling fields on non-schema Reference Objects, and the currently unused parameter `content` form fail closed. Arbitrary regular-expression subset relationships cannot be proved safely, so every `pattern` change requires review. Changes to `allOf`, `oneOf`, or `anyOf` structure likewise fail conservatively; unchanged compositions are traversed so changes in their referenced schemas are still checked. Existing semantic tests remain responsible for project-specific meaning that a structural checker cannot infer.

There is intentionally no wildcard, label, commit-message, or permanent allowlist bypass. The repository does not yet define who may approve a deliberate breaking change or a major-version policy. When a break is intentional, the gate reports the exact change and the owner must establish a separately reviewed, narrowly scoped approval policy before changing the detector; contributors must not disable the check or weaken the production contract to make it pass.

To reproduce locally, generate both candidate and separate-base-worktree documents with `SPRING_PROFILES_ACTIVE=test ./mvnw -B -Dtest=OpenApiDocsSmokeTest test`, place `{"repository":"Patrick1986Git/enterprise-shop","sha":"<base-sha>"}` in the base worktree's OpenAPI output as `baseline-provenance.json`, then run:

```bash
python scripts/openapi_compatibility.py \
  --baseline <base-worktree>/target/generated-docs/openapi \
  --candidate target/generated-docs/openapi \
  --baseline-sha <base-sha>
```

Exit code `1` means a detected incompatible contract change; exit code `2` means baseline/candidate provenance or input could not be established and is also a CI failure. Review the consolidated finding and its audience-document list rather than treating arbitrary generated-text changes as breaking.
