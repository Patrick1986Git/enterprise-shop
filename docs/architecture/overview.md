# Architecture overview

The implemented financial lifecycle, including reserved legacy status values and reconciliation invariants, is
defined in [Order and payment state-machine contract](./order-payment-state-machine.md).

## Runtime stack

Enterprise Shop is a modular monolith built with Spring Boot. The [dependency snapshot guide](../testing/maven-dependency-snapshots.md) explains how to verify resolved project dependencies and packaged components.

- Spring Web MVC
- Spring Security with stateless JWT authentication
- Spring Data JPA / Hibernate
- Flyway-managed PostgreSQL schema evolution
- PostgreSQL
- SpringDoc/OpenAPI
- Spring Boot Actuator with Prometheus registry
- Micrometer application metrics
- Stripe integration for payment intent creation and webhook processing

### Technology pins

These six values come from repository declarations and reviewed receipts. Use the [documentation policy](../documentation-policy.md#documentation-consistency) for refresh instructions and [dependency impact review](../documentation-policy.md#dependency-impact-review) for upgrades that may affect the surrounding guidance.

<!-- BEGIN MANAGED TECHNOLOGY PINS -->

| Fact | Value | Source |
| --- | --- | --- |
| Spring Boot parent | `4.2.0` | [`pom.xml`](../../pom.xml) |
| Java build version | `21` | [`pom.xml`](../../pom.xml) |
| Maven Wrapper distribution | `3.10.3` | [`maven-wrapper.properties`](../../.mvn/wrapper/maven-wrapper.properties) |
| PostgreSQL runtime base image reference | `postgres:18-alpine` | [`Dockerfile`](../../docker/postgres/Dockerfile) |
| Reviewed Ryuk compiler | `Go 1.27.5` | [`candidate.json`](../../.github/security/ryuk/candidate.json) |
| Reviewed gosu compiler | `Go 1.26.12` | [`candidate.json`](../../.github/security/gosu/candidate.json) |

<!-- END MANAGED TECHNOLOGY PINS -->

## Application model

The application is deployed as one Spring Boot service. Business capabilities are separated by package and layer rather than by independently deployed services. This keeps transactional boundaries local while preserving clear module ownership.

`ShopApplication` enables component scanning and `@ConfigurationPropertiesScan`, which binds settings for outbox processing, notification delivery, and reservation expiration. `SchedulingConfig` enables these three pollers. The outbox and notification delivery switches and their production defaults are described in the [production configuration contract](../operations/production-configuration.md).

## Package layout

Root package: `com.company.shop`

| Area | Purpose |
| --- | --- |
| `module.cart` | Authenticated shopper cart lifecycle and checkout cart snapshot facade. |
| `module.category` | Category tree/catalog classification. |
| `module.order` | Checkout, orders, payments, Stripe webhook handling, and order outbox. |
| `module.product` | Product catalog, search, stock reservation facade, and reviews. |
| `module.system` | Root/status API probes. |
| `module.user` | User profile, admin user management, and current-user facade. |
| `module.notification` | Notification records, delivery processing, configurable sender adapters, and admin observability/requeue functionality. |
| `common` | Shared exceptions, API error model, base entities, i18n support, and request correlation filter. |
| `config` | Spring configuration for security, OpenAPI, auditing, scheduling, i18n, and SQL functions. |
| `security` | Authentication endpoints/services, JWT filter/provider, roles, and current-user resolution. |
| `validation` | Custom Bean Validation annotations and validators. |

## Layering model

Most business modules use the same package pattern when applicable:

- `controller` — HTTP boundary and request validation delegation.
- `dto` — request/response API contracts.
- `service` — business orchestration and transactional behavior.
- `repository` — persistence access.
- `entity` — JPA persistence model and domain invariants.
- `mapper` — DTO/entity transformation.
- `exception` — module-specific `BusinessException` types.
- `api.internal` — narrow internal facades used by other modules.
- `specification` — dynamic query logic where justified; currently used by product search.

## Cross-cutting patterns

- **API contracts:** controllers return DTOs rather than exposing JPA entities directly.
- **Error handling:** `GlobalExceptionHandler` maps framework and `BusinessException` failures to `ApiError`.
- **Security:** global filter chain plus method-level `@PreAuthorize` guards.
- **Persistence:** Flyway migrations under `src/main/resources/db/migration`; historical migrations are not edited.
- **Observability:** `X-Request-Id` correlation is stored in MDC as `requestId`, returned to clients, and included in the console log pattern.
- **Metrics:** Micrometer counters cover synchronous business outcomes and reservation-expiration processing; database-backed gauges expose current reservation, outbox, and notification failure/backlog state.
