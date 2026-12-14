# Release checklist

Use this lightweight checklist before merging larger changes into `master`.

## 1) Repository hygiene

- [ ] The pull request is based on current protected `master`.
- [ ] `git status` is clean except for intended changes before committing.
- [ ] Commit history is reviewable and does not contain accidental debug/WIP commits.

## 2) Toolchain

- [ ] Use the [pinned Java build version](../architecture/overview.md#technology-pins) and the checksum-verified Maven Wrapper (`./mvnw`).
- [ ] Prepare Docker and the [reviewed local Ryuk candidate](./local-development.md#maven-and-testcontainers-verification) for PostgreSQL integration tests.

## 3) Mandatory verification

Run from repository root:

```bash
python3 -m unittest discover -s scripts/tests -p 'test_*.py'
python3 scripts/validate-github-actions-policy.py
python3 scripts/validate-maven-wrapper.py
SPRING_PROFILES_ACTIVE=test ./mvnw -B clean verify
python3 scripts/check-ryuk-cleanup.py
```

- [ ] Record local results for the final candidate, including Enforcer in the Maven lifecycle.
- [ ] Verify the [live protected-master checks](../testing/strategy.md#protected-master-pull-request-gates) for the final PR head. `build` also checks OpenAPI compatibility, migration policy, and JaCoCo. The required `restore-pr-scope` check records whether the restore rehearsal runs.
- [ ] Resolve review threads and satisfy the protected branch's pull request rules. Record any intentionally skipped check separately from executed checks.

## 4) DB/Flyway safety when persistence changes

- Verify a fresh least-privilege runtime session has finite effective `statement_timeout`, `lock_timeout`, and
  `idle_in_transaction_session_timeout`, with `lock_timeout` shorter than `statement_timeout`, plus a positive pgJDBC
  `socketTimeout`. Verify Hikari rejects a later physical runtime connection if those server-side defaults drift and
  recovers after policy repair. Keep Flyway, administrative, backup/restore, and reviewed maintenance identities under
  separate operational policy.

- [ ] Schema changes are represented by a new migration under `src/main/resources/db/migration`.
- [ ] Historical migrations were not edited.
- [ ] Entity mappings and migrations remain aligned with Hibernate validation.
- [ ] Relevant persistence/migration tests were added or updated.

Mark this section N/A when persistence is not touched.

## 5) Security/configuration/secrets

- [ ] No credentials, tokens, API keys, webhook secrets, or passwords were committed.
- [ ] Authentication/authorization rules were not weakened unintentionally.
- [ ] Production-required values remain externalized and explicit.
- [ ] CSRF/CORS/webhook exposure changes, if any, were intentionally reviewed.

## 6) Docs consistency

Follow the [documentation policy](../documentation-policy.md#documentation-consistency) to check navigation, links, and the managed technology table.

- [ ] Update affected architecture and operational guidance. Refresh the technology table if its authoritative inputs changed and review the resulting diff.
- [ ] For dependency or toolchain changes, use the [advisory impact report](../documentation-policy.md#dependency-impact-review) and verify affected behavioral audits against their owning sources and tests.
- [ ] If API behavior changed, verify contracts against generated OpenAPI and their code-level sources.

## 7) Observability sanity check

- [ ] `X-Request-Id` response behavior still works.
- [ ] Logs still include `requestId=%X{requestId}`.
- [ ] New metrics, if any, avoid high-cardinality tags and sensitive data.

## Suggested PR comment snippet

```text
Record Java and Wrapper verification, hosted check results for the final head,
and applicable database, security, documentation, and observability review.
```
