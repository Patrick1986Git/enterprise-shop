# Production configuration contract

This is the operator-facing inventory for every environment placeholder used by
`src/main/resources/application-prod.yml`. That Spring configuration remains authoritative for binding; this document
records deployment ownership, meaning, and validation. A repository policy check compares the table to the file on every
normal CI run. `.env.example` is a local-development convenience and is not a production manifest.

A deployment may inject these environment variables directly or have a secret manager inject them. The repository does
not prescribe an orchestrator or store production values. **Secret** rows must come from deployment-controlled secret
storage and must not be committed or logged. **Sensitive** rows are operational details that may reveal infrastructure or
policy but are not credentials. **Non-secret** rows need normal configuration integrity, not secret handling.

The `Placeholder syntax` column is machine checked: `required` means `${VAR}`, `defaulted` means `${VAR:value}` (including
a nested fallback), and `empty-default` means `${VAR:}`. The `Runtime requirement` column adds binding and custom-validator
semantics. Missing required placeholders stop Spring startup. Invalid numbers, booleans, durations, URLs, or validated
relationships also stop startup unless a row explicitly describes a later operational failure.

## Repository-owned fixed policy

The canonical inventory below intentionally contains only production `${...}` placeholders. The production access-token
lifetime is instead repository-owned security policy: `security.jwt.expiration` is fixed at `3600000` milliseconds (one
hour) in `application-prod.yml`. Spring's relaxed binding and property-source precedence can technically replace that
literal through a higher-precedence source such as `SECURITY_JWT_EXPIRATION`, so a production-only startup validator
requires the effective bound value to remain exactly one hour. An attempted override away from one hour fails startup;
there is deliberately no deployment tuning placeholder. Changing this lifetime is a reviewed security and deployment
decision because every previous signing key must remain available for verification until all tokens signed by it expire.

## Canonical inventory

Keep exactly one row per variable. For a variable used by multiple properties, list its property paths in source order,
separated by `, `. Do not add production values to this table.

| Variable | Spring property | Placeholder syntax | Runtime requirement | Classification | Format / repository fallback | Owner, validation, and deeper guidance |
| --- | --- | --- | --- | --- | --- | --- |
| `DATABASE_URL` | `spring.datasource.url, spring.flyway.url` | required | Required; also the effective Flyway URL when `FLYWAY_URL` is absent. | Sensitive | PostgreSQL JDBC URL; no repository default. | Database/platform; connectivity and driver parsing fail startup. See [database operations](./database.md). |
| `DATABASE_USERNAME` | `spring.datasource.username` | required | Required and non-blank; must differ from the Flyway user. | Sensitive | Runtime PostgreSQL role name; no default. | Database/platform; the production Flyway identity validator and database ownership validator fail startup on unsafe identity/ownership. See [database operations](./database.md). |
| `DATABASE_PASSWORD` | `spring.datasource.password` | required | Required by placeholder; authentication is proven when the datasource starts. | Secret | Runtime PostgreSQL credential; no default. | Secret store/database owner; missing, invalid, or rejected credentials fail startup without being documented here. See [database operations](./database.md). |
| `DATABASE_MAXIMUM_POOL_SIZE` | `spring.datasource.hikari.maximum-pool-size` | required | Required. Must be positive and at least `DATABASE_MINIMUM_IDLE`. | Sensitive | Integer connections per replica; no default. | Platform/database capacity; custom production Hikari validator. See [HTTP and downstream capacity](./http-capacity.md) and [database operations](./database.md). |
| `DATABASE_MINIMUM_IDLE` | `spring.datasource.hikari.minimum-idle` | required | Required. Must be non-negative and no greater than the maximum pool size. | Sensitive | Integer idle connections per replica; no default. | Platform/database capacity; custom production Hikari validator. See [HTTP and downstream capacity](./http-capacity.md). |
| `DATABASE_CONNECTION_TIMEOUT_MILLISECONDS` | `spring.datasource.hikari.connection-timeout` | required | Required. Accepts 250 through 2,147,483,647,499 ms, excluding Hikari's 2,147,483,647 ms sentinel. | Sensitive | Whole milliseconds; no default. | Platform/database acquisition policy. The upper endpoint protects Hikari's derived JDBC login setting. See [database operations](./database.md). |
| `DATABASE_SOCKET_TIMEOUT_SECONDS` | `spring.datasource.hikari.data-source-properties.socketTimeout` | required | Required. Accepts 1 through 2,147,483 whole decimal seconds for pgJDBC socket reads. | Sensitive | Integer seconds; no default. | Platform/network latency policy. Configure this property for the runtime socket bound and account for pgJDBC's JDBC URL precedence. See [database operations](./database.md). |
| `FLYWAY_URL` | `spring.flyway.url` | defaulted | Optional override; falls back exactly to `${DATABASE_URL}`. | Sensitive | PostgreSQL JDBC URL; fallback is `DATABASE_URL`. | Database migration owner; connectivity and driver parsing fail startup. Both variables are inventoried because one selects the migration endpoint while the fallback remains a separately required runtime input. See [migrations](./migrations.md). |
| `FLYWAY_USER` | `spring.flyway.user` | required | Required and non-blank; must differ from `DATABASE_USERNAME`. | Sensitive | Migration PostgreSQL role name; no default. | Database migration owner; custom production Flyway identity validator. See [database operations](./database.md) and [migrations](./migrations.md). |
| `FLYWAY_PASSWORD` | `spring.flyway.password` | required | Required and non-blank. | Secret | Migration-role credential; no default. | Secret store/database migration owner; custom production Flyway identity validator and database authentication fail startup. See [migrations](./migrations.md). |
| `SERVER_TOMCAT_THREADS_MAX` | `server.tomcat.threads.max` | required | Required and positive. | Sensitive | Integer worker-pool threads per replica; no default. | Platform HTTP capacity; custom production Tomcat validator. See [HTTP capacity](./http-capacity.md). |
| `SERVER_TOMCAT_MAX_CONNECTIONS` | `server.tomcat.max-connections` | required | Required and positive. | Sensitive | Integer connections per replica; no default. | Platform HTTP admission capacity; custom production Tomcat validator. See [HTTP capacity](./http-capacity.md). |
| `SERVER_TOMCAT_ACCEPT_COUNT` | `server.tomcat.accept-count` | required | Required and positive. | Sensitive | Integer queued connections per replica; no default. | Platform HTTP admission capacity; custom production Tomcat validator. See [HTTP capacity](./http-capacity.md). |
| `SERVER_TOMCAT_CONNECTION_TIMEOUT` | `server.tomcat.connection-timeout` | required | Required. Must convert to 1 through 2,147,483,647 whole milliseconds. | Sensitive | Spring duration (for example ISO-8601); no default. | Platform slow-client policy. See [HTTP capacity](./http-capacity.md), [HTTP request bounds](./http-request-bounds.md), and [production edge](./production-edge.md). |
| `JWT_KEY_ID` | `security.jwt.key-id` | required | Required; 1–64 characters matching `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`. Must differ from a configured previous ID. | Non-secret | Stable active key identifier; no default. | Security/key lifecycle owner; JWT properties/provider validation fails startup. See [JWT rotation](./jwt-key-rotation.md). |
| `JWT_SECRET` | `security.jwt.secret` | required | Required, non-blank RFC 4648 Base64 encoding of at least 256 bits. | Secret | Active HMAC key material; no default. | Secret store/security owner; JWT properties/provider validation fails startup without exposing the value. See [JWT rotation](./jwt-key-rotation.md). |
| `JWT_PREVIOUS_KEY_ID` | `security.jwt.previous-key-id` | empty-default | Optional as a pair; conditionally required when `JWT_PREVIOUS_SECRET` is set. | Non-secret | Same identifier format as active ID; empty by default. | Security/key lifecycle owner; provider requires both previous values and distinct active/previous IDs. See [JWT rotation](./jwt-key-rotation.md). |
| `JWT_PREVIOUS_SECRET` | `security.jwt.previous-secret` | empty-default | Optional as a pair; conditionally required when `JWT_PREVIOUS_KEY_ID` is set. | Secret | Previous HMAC key material with active-secret encoding/strength; empty by default. | Secret store/security owner; provider requires both previous values and validates the key. See [JWT rotation](./jwt-key-rotation.md). |
| `STRIPE_SECRET_KEY` | `stripe.api-key` | required | Required by placeholder; rejected credentials fail Stripe operations. | Secret | Stripe server API credential; no default. | Secret store/payments owner; external Stripe connectivity and credential validity require deployment testing. See [Stripe network boundary](../architecture/stripe-network-boundary.md). |
| `STRIPE_WEBHOOK_SECRET` | `stripe.webhook-secret` | required | Required by placeholder; incorrect material rejects webhook signatures at runtime. | Secret | Stripe endpoint-signing secret; no default. | Secret store/payments owner; test against the configured external webhook endpoint. See [Stripe network boundary](../architecture/stripe-network-boundary.md). |
| `STRIPE_PUBLIC_KEY` | `stripe.public-key` | required | Required by placeholder. | Non-secret | Stripe publishable key; no default. | Payments/frontend release owner; public identifier, not secret material. See [Stripe network boundary](../architecture/stripe-network-boundary.md). |
| `STRIPE_CONNECT_TIMEOUT` | `stripe.network.connect-timeout` | required | Required. Must convert to 1 through 2,147,483,647 whole milliseconds. | Sensitive | Spring duration; no default. | Payments/platform connection establishment policy. See [Stripe network boundary](../architecture/stripe-network-boundary.md). |
| `STRIPE_READ_TIMEOUT` | `stripe.network.read-timeout` | required | Required. Must convert to 1 through 2,147,483,647 whole milliseconds. | Sensitive | Spring duration; no default. | Payments/platform read wait policy. See [Stripe network boundary](../architecture/stripe-network-boundary.md). |
| `STRIPE_MAX_NETWORK_RETRIES` | `stripe.network.max-network-retries` | required | Required and zero or positive. | Sensitive | Integer retry count; no default. | Payments/platform retry policy; `StripeNetworkProperties` validation. See [Stripe network boundary](../architecture/stripe-network-boundary.md). |
| `CORS_ALLOWED_ORIGINS` | `app.security.cors.allowed-origins` | empty-default | Optional; empty means cross-origin browser access is denied. | Sensitive | Comma-separated explicit HTTP(S) origins; empty by default. | Security/edge owner; `CorsProperties` rejects wildcards and origins with user info, paths, queries, or fragments. See [production edge](./production-edge.md) and [security architecture](../architecture/security-architecture.md). |
| `OUTBOX_PROCESSING_ENABLED` | `app.outbox.processing.enabled` | defaulted | Optional; `false` leaves durable events pending and actionable without invoking handlers. | Non-secret | Boolean; default `false`. | Order worker/platform owner; enablement is a deployment choice independent of notification delivery. See [outbox architecture](../architecture/outbox-and-notifications.md). |
| `OUTBOX_PROCESSING_BATCH_SIZE` | `app.outbox.processing.batch-size` | defaulted | Optional; must be positive. | Sensitive | Integer events per polling pass; default `25`. | Order/database capacity owner; configuration-properties setter validation. See [outbox architecture](../architecture/outbox-and-notifications.md). |
| `OUTBOX_PROCESSING_FIXED_DELAY` | `app.outbox.processing.fixed-delay` | defaulted | Optional. Must fit in 1 through 9,223,372,036,854,775,807 nanoseconds. | Non-secret | Spring duration, bare values in milliseconds. Default `PT10S`. | Order worker scheduling owner. Binding validates the scheduler representation. See [outbox architecture](../architecture/outbox-and-notifications.md#outbox-processing). |
| `OUTBOX_PROCESSING_RETRY_DELAY` | `app.outbox.processing.retry-delay` | defaulted | Optional. Must advance the database timestamp by at least one microsecond and yield a finite PostgreSQL deadline. | Non-secret | Spring duration, bare values in milliseconds. Default `PT1M`. | Order recovery owner. Binding validates the duration and the failure recorder checks the deadline. See [outbox architecture](../architecture/outbox-and-notifications.md#outbox-processing). |
| `OUTBOX_PROCESSING_MAX_ATTEMPTS` | `app.outbox.processing.max-attempts` | defaulted | Optional; must be positive. | Non-secret | Integer attempt count; default `3`. | Order recovery owner; configuration-properties setter validation. See [outbox architecture](../architecture/outbox-and-notifications.md). |
| `ORDER_RESERVATION_DURATION` | `app.order.reservation-expiration.duration` | defaulted | Optional; at least 500 ns, within the finite PostgreSQL timestamp span. | Non-secret | Spring duration; bare numbers are milliseconds; default `PT30M` from the PostgreSQL sample after idempotency serialization and before cart/inventory preparation. | Order worker owner; startup validation and finite deadline check before reservation. See [application lifecycle](./application-lifecycle.md#reservation-expiration). |
| `ORDER_RESERVATION_FIXED_DELAY` | `app.order.reservation-expiration.fixed-delay` | defaulted | Optional; 1 through 9,223,372,036,854,775,807 ns. | Non-secret | Spring duration; bare numbers are milliseconds; default `PT10S` after a poll finishes. | Order worker scheduling owner; startup validation. See [application lifecycle](./application-lifecycle.md#reservation-expiration). |
| `ORDER_RESERVATION_RETRY_DELAY` | `app.order.reservation-expiration.retry-delay` | defaulted | Optional; at least 500 ns, within the finite PostgreSQL timestamp span. | Non-secret | Spring duration; bare numbers are milliseconds; default `PT1M` from the post-lock failure sample. | Order recovery owner; startup validation and finite deadline check before finalization. See [application lifecycle](./application-lifecycle.md#reservation-expiration). |
| `ORDER_RESERVATION_CLAIM_LEASE` | `app.order.reservation-expiration.claim-lease` | defaulted | Optional; at least 500 ns, within the finite PostgreSQL timestamp span. | Non-secret | Spring duration; bare numbers are milliseconds; default `PT5M` from the post-lock claim sample. | Order recovery owner; startup validation and finite deadline check before claim assignment. See [application lifecycle](./application-lifecycle.md#reservation-expiration). |
| `ORDER_RESERVATION_BATCH_SIZE` | `app.order.reservation-expiration.batch-size` | defaulted | Optional; must be positive. | Sensitive | Integer reservations per polling pass; default `25`. | Order/database capacity owner; configuration-properties setter validation. See [application lifecycle](./application-lifecycle.md). |
| `ORDER_RESERVATION_MAX_ATTEMPTS` | `app.order.reservation-expiration.max-attempts` | defaulted | Optional; must be positive. | Non-secret | Integer attempt count; default `10`. | Order recovery owner; configuration-properties setter validation. See [application lifecycle](./application-lifecycle.md). |
| `NOTIFICATION_DELIVERY_ENABLED` | `app.notification.delivery.enabled` | defaulted | Optional; `false` preserves pending/actionable work without delivery, while `true` requires a real configured sender and fails startup if only the no-op sender is available. | Non-secret | Boolean; default `false`. | Notification/platform owner; enable only with a configured transport. See [notification architecture](../architecture/outbox-and-notifications.md). |
| `NOTIFICATION_DELIVERY_BATCH_SIZE` | `app.notification.delivery.batch-size` | defaulted | Optional; must be positive. | Sensitive | Integer notifications per polling pass; default `25`. | Notification/database capacity owner; configuration-properties setter validation. See [notification architecture](../architecture/outbox-and-notifications.md). |
| `NOTIFICATION_DELIVERY_FIXED_DELAY` | `app.notification.delivery.fixed-delay` | defaulted | Optional. Must fit in 1 through 9,223,372,036,854,775,807 nanoseconds. | Non-secret | Spring duration, bare values in milliseconds. Default `PT10S`. | Notification worker scheduling owner. Binding validates the scheduler representation. See [notification architecture](../architecture/outbox-and-notifications.md#notification-delivery-transaction-contract). |
| `NOTIFICATION_DELIVERY_MAX_ATTEMPTS` | `app.notification.delivery.max-attempts` | defaulted | Optional; must be positive. | Non-secret | Integer attempt count; default `3`. | Notification recovery owner; configuration-properties setter validation. See [notification architecture](../architecture/outbox-and-notifications.md). |
| `NOTIFICATION_DELIVERY_RETRY_DELAY` | `app.notification.delivery.retry-delay` | defaulted | Optional. Must advance the database timestamp by at least one microsecond and yield a finite PostgreSQL deadline. | Non-secret | Spring duration, bare values in milliseconds. Default `PT1M`. | Notification recovery owner. Binding validates the duration and the worker checks the deadline. See [notification architecture](../architecture/outbox-and-notifications.md#notification-delivery-transaction-contract). |
| `NOTIFICATION_DELIVERY_CLAIM_DURATION` | `app.notification.delivery.claim-duration` | defaulted | Optional. Must advance the database timestamp by at least one microsecond and yield a finite PostgreSQL deadline. The original duration must exceed each configured mail wait when repository SMTP or SMTPS is enabled. | Non-secret | Spring duration, bare values in milliseconds. Default `PT5M`. | Notification concurrency owner. Binding validates the duration, the worker checks the deadline, and mail configuration compares the transport waits. See [notification architecture](../architecture/outbox-and-notifications.md#notification-delivery-transaction-contract). |
| `NOTIFICATION_SMTP_ENABLED` | `app.notification.smtp.enabled` | defaulted | Optional; `false` selects the no-op sender, while `true` requires a non-blank `spring.mail.host`. | Non-secret | Boolean; default `false`. | Notification/platform owner; incomplete local transport configuration fails startup and transport access must be tested externally. See [notification architecture](../architecture/outbox-and-notifications.md). |
| `NOTIFICATION_SMTP_FROM` | `app.notification.smtp.from` | defaulted | Optional syntactically; operationally required to be a provider-accepted sender when SMTP is enabled. | Non-secret | Sender address; default `no-reply@enterprise-shop.local`. | Notification/mail owner; provider rejection occurs during delivery rather than repository startup validation. See [notification architecture](../architecture/outbox-and-notifications.md). |
| `NOTIFICATION_SMTP_CONNECTION_TIMEOUT` | `app.notification.smtp.connection-timeout` | defaulted | Optional. Must convert to 1 through 2,147,483,647 whole milliseconds. When SMTP is enabled, the configured duration must be shorter than the delivery claim. | Sensitive | Spring duration; default `PT30S`. | Notification/platform latency owner; SMTP properties and delivery configuration validate. See [notification architecture](../architecture/outbox-and-notifications.md). |
| `NOTIFICATION_SMTP_READ_TIMEOUT` | `app.notification.smtp.read-timeout` | defaulted | Optional. Must convert to 1 through 2,147,483,647 whole milliseconds. When SMTP is enabled, the configured duration must be shorter than the delivery claim. | Sensitive | Spring duration; default `PT30S`. | Notification/platform latency owner; SMTP properties and delivery configuration validate. See [notification architecture](../architecture/outbox-and-notifications.md). |
| `NOTIFICATION_SMTP_WRITE_TIMEOUT` | `app.notification.smtp.write-timeout` | defaulted | Optional. Must convert to 1 through 2,147,483,647 whole milliseconds. When SMTP is enabled, the configured duration must be shorter than the delivery claim. | Sensitive | Spring duration; default `PT30S`. | Notification/platform latency owner; SMTP properties and delivery configuration validate. See [notification architecture](../architecture/outbox-and-notifications.md). |

## Notification delivery safety boundary

Enabled delivery fails closed unless a real `NotificationSender` is configured. In the repository-owned SMTP configuration, that means `NOTIFICATION_DELIVERY_ENABLED=true` must be paired with `NOTIFICATION_SMTP_ENABLED=true` and a non-blank `SPRING_MAIL_HOST`. The disabled worker is a valid maintenance state: notifications remain pending/actionable and are not marked `SENT`. The no-op sender is allowed only in that disabled state and throws if invoked. A durable `SENT` row means the configured transport call returned successfully; for SMTP it does not prove recipient receipt, and provider delivery remains at-least-once.

Spring relaxed binding is an implementation capability, not the canonical production contract. Every repository-supported
outbox, reservation-expiration, and notification-delivery worker control is therefore represented by an explicit
placeholder in `application-prod.yml` and a row above. The repository fallbacks preserve safe, established behavior, but
they are not recommendations for production throughput or capacity. Enablement and tuning remain deployment decisions;
an intentionally disabled worker is valid, while actionable/backlog metrics provide runtime evidence when work is
unintentionally left disabled. Configuration binding rejects unsupported notification timing representations at startup.
The claim and retry transactions also check that the resulting deadline fits in PostgreSQL at the time of the transition.

## Conditional framework-bound SMTP configuration

The canonical inventory above remains limited to `${...}` placeholders explicitly present in
`application-prod.yml`. SMTP transport settings are instead owned by Spring Boot's standard `spring.mail.*` binding and
may be supplied through relaxed environment binding without appearing as placeholders in that file. They are therefore
listed separately and are not inputs to the placeholder drift validator.

When `NOTIFICATION_SMTP_ENABLED=true`, the built-in adapter requires a non-blank `SPRING_MAIL_HOST` (`spring.mail.host`),
a compatible `JavaMailSenderImpl`, and a supported protocol and provider. It validates local configuration without
connecting to the provider. Spring Boot's separate `spring.mail.test-connection` opt-in defaults to off. The following
settings remain deployment/provider choices.

| Environment binding | Spring property | Requirement | Classification |
| --- | --- | --- | --- |
| `SPRING_MAIL_HOST` | `spring.mail.host` | Required when notification SMTP is enabled. | Sensitive infrastructure configuration; not a credential. |
| `SPRING_MAIL_PORT` | `spring.mail.port` | Optional; if absent, SMTP uses its protocol default port. | Non-secret. |
| `SPRING_MAIL_USERNAME` | `spring.mail.username` | Optional; required only by the selected provider/relay policy. | Sensitive identity configuration; not necessarily secret. |
| `SPRING_MAIL_PASSWORD` | `spring.mail.password` | Optional; required only by the selected provider/relay policy. | Secret; inject from deployment-controlled secret storage. |
| `SPRING_MAIL_PROTOCOL` | `spring.mail.protocol` | Optional. Spring Boot defaults to `smtp`. The built-in adapter supports `smtp` and `smtps`. | Non-secret. |
| `SPRING_MAIL_SSL_ENABLED` | `spring.mail.ssl.enabled` | Optional; deployment-owned transport-security policy. | Sensitive operational security configuration. |
| `SPRING_MAIL_PROPERTIES_MAIL_SMTP_AUTH` | `spring.mail.properties[mail.smtp.auth]` | Optional; deployment-owned authentication policy. | Sensitive operational security configuration. |
| `SPRING_MAIL_PROPERTIES_MAIL_SMTPS_AUTH` | `spring.mail.properties[mail.smtps.auth]` | Optional. Deployment-owned authentication policy for `smtps`. | Sensitive operational security configuration. |
| `SPRING_MAIL_PROPERTIES_MAIL_SMTP_STARTTLS_ENABLE` | `spring.mail.properties[mail.smtp.starttls.enable]` | Optional; deployment-owned STARTTLS policy. | Sensitive operational security configuration. |
| `SPRING_MAIL_PROPERTIES_MAIL_SMTP_STARTTLS_REQUIRED` | `spring.mail.properties[mail.smtp.starttls.required]` | Optional; deployment-owned STARTTLS policy. | Sensitive operational security configuration. |

With `smtp`, deployments can use a plain relay, configure STARTTLS under `mail.smtp.*`, or request implicit TLS with
`spring.mail.ssl.enabled=true`. All three use the `mail.smtp.*` namespace. With `smtps`, Angus Mail starts with implicit
TLS and uses `mail.smtps.*` for provider properties. Where a custom or JNDI session supplies the sender's configuration,
Spring uses the sender protocol if set, then the session's `mail.transport.protocol`, then `smtp`. Authentication,
credentials, TLS requirements, certificates, trust, and hostname verification follow the deployment's Spring Boot
and provider settings. A custom `NotificationSender` owns its own transport configuration.

The built-in adapter writes the repository-owned `NOTIFICATION_SMTP_*_TIMEOUT` values to `connectiontimeout`, `timeout`,
and `writetimeout` under `mail.smtp.*` or `mail.smtps.*` in the effective Jakarta Mail session, overriding those three
keys for the active protocol. Each wait defaults to 30 seconds. The configured durations must fit the transport's
positive integer millisecond range and be shorter than the notification claim before conversion. These settings bound
individual waits during a send. Budget the claim and shutdown allowance for the full exchange, including repeated waits.

## Deployment handoff

V51's local administrator operator contract does not authorize production operator use. Review the
[administrator lifecycle boundary](../architecture/administrator-lifecycle-boundary.md) before production approval.
V51 requires coordinated maintenance with preceding application writers stopped; it is not a rolling deployment.

Before rollout, the deployment owner must:

1. configure finite PostgreSQL `statement_timeout`, `lock_timeout`, and `idle_in_transaction_session_timeout` values
   for the runtime identity, with `lock_timeout` shorter than `statement_timeout`; startup validates these effective
   session invariants and Hikari rejects later physical runtime connections that do not satisfy them, without the
   repository owning their numeric values;

2. supply every `required` row, including secrets through an approved injection mechanism;
3. decide whether optional overrides are needed and preserve the documented defaults otherwise;
4. coordinate Tomcat, Hikari, database, Stripe, worker, SMTP, edge, and termination budgets rather than tuning each in
   isolation;
5. keep runtime and migration database identities separate and grant them only their documented privileges;
6. test database/Flyway connectivity, Stripe credentials/webhooks, CORS origins, and enabled SMTP transport against the
   actual external infrastructure; and
7. exercise readiness, graceful shutdown, rollback, key rotation, and recovery procedures described in the linked runbooks.

Repository startup and physical-connection validation prove binding and the listed runtime-session invariants. They cannot prove external capacity, routing,
credential acceptance, provider sender policy, certificate trust, DNS, firewall rules, or secret rotation by the deployment.
