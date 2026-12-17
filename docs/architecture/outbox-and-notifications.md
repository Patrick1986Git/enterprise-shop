# Outbox and notifications

The current implementation is an internal, DB-backed outbox baseline. It does not use an external broker and should be understood as a simple consistency mechanism within this application.

## Checkout event recording

During checkout, `OrderCheckoutProcessor` creates the order, creates the Stripe payment record, and records an order placed outbox event through `OrderOutboxEventRecorder` in the same transactional flow. The recorder writes the currently supported `OrderPlaced` event version, `1`, explicitly.

The recorded event uses:

| Field | Current value |
| --- | --- |
| Aggregate type | `Order` |
| Event type | `OrderPlaced` |
| Event version | `1` |
| Payload | `OrderPlacedEventPayload` JSON containing order id, user id/email, status, total amount, created time, and item snapshots. |
| Initial status | `PENDING` |

## Outbox processing

| Component | Responsibility |
| --- | --- |
| `OutboxEventPoller` | Scheduled entry point. Runs with `fixedDelayString = ${app.outbox.processing.fixed-delay:PT10S}` and returns immediately when processing is disabled. |
| `OutboxProcessingProperties` | Binds `app.outbox.processing.*` with defaults. |
| `OutboxEventProcessor` | Loads due pending events, selects a handler by event type, marks events processed, schedules retryable failures, and dead-letters terminal failures. |
| `OutboxEventHandler` | Handler interface implemented by event-specific consumers. |

Current property defaults:

| Property | Default |
| --- | --- |
| `app.outbox.processing.enabled` | `false` |
| `app.outbox.processing.batch-size` | `25` |
| `app.outbox.processing.fixed-delay` | `PT10S` |
| `app.outbox.processing.retry-delay` | `PT1M` |
| `app.outbox.processing.max-attempts` | `3` |

Production exposes all five values through the canonical `OUTBOX_PROCESSING_*` inventory. Batch size and max attempts must be positive. Both delays are Spring durations, with bare numbers interpreted as milliseconds. Configuration binding validates the representation required by each consumer.

- `fixed-delay` is the wait after a poll finishes. Spring passes it to the executor in nanoseconds.
  Binding accepts 1 through 9,223,372,036,854,775,807 nanoseconds and rejects a value that would saturate on conversion.
- `retry-delay` is added to the single PostgreSQL `clock_timestamp()` sampled after the failure recorder locks
  the due row. The same sample becomes `last_attempt_at`. Both columns are `TIMESTAMP WITH TIME ZONE` at
  microsecond precision, and pgJDBC rounds the calculated deadline to the nearest microsecond, with a half
  microsecond rounding up. Binding accepts a delay of at least 500 nanoseconds and at most the finite PostgreSQL
  timestamp span, accounting for rounding. The recorder checks the actual deadline before mutating the event.
  A deadline outside the finite range fails the failure-recording transaction with the property name and leaves
  the event eligible for a later attempt. Terminal failures record their attempt without calculating a deadline.

Deployment owners choose processing enablement, cadence, and retry delay independently of notification delivery.
The representation bounds establish what the consumers can store or register. Scheduler load can delay polling,
and the maximum usable retry delay depends on the database time at failure recording.

When disabled, the poller leaves durable `PENDING` events actionable without querying or mutating rows. The
processor selects due `PENDING` events with `next_attempt_at` unset or at or before `CURRENT_TIMESTAMP`.
Actionable counts use the same transaction-relative predicate. PostgreSQL owns eligibility, so application
clock skew does not affect the database-observed backoff. The processor routes by exact `event_type`; version checks remain handler-specific. Every handler must declare one nonblank exact event type without leading or trailing whitespace, and handler event types must be unique. Duplicate or invalid handler declarations fail processor construction and therefore application startup instead of selecting one handler automatically. Retryable handler failures remain `PENDING`, increment attempts, store `last_error` and `last_attempt_at`, and set a future `next_attempt_at`. Failures that reach `max-attempts` are marked `DEAD_LETTER`, keep the terminal error details, store a dead-letter reason, and clear `next_attempt_at`. Handlers may signal deterministic contract failures as non-retryable; the processor marks those events `DEAD_LETTER` immediately, records one attempt, stores the handler error in `last_error`, uses the `Non-retryable processing failure` dead-letter reason, and does not schedule another retry. Unknown event types are never marked processed; they retain the retry/dead-letter policy with an explanatory error. Existing `FAILED` events are not automatically retried by the processor.

PostgreSQL also owns the outbox operational observation timeline. Creation samples `clock_timestamp()` in the checkout transaction, so `created_at` represents durable event creation without replica-host skew. After the handler completes inside the locked processing transaction, success samples `clock_timestamp()` immediately before mutation and stores that same completion instant in both `processed_at` and `last_attempt_at`; handler duration is therefore before, not inside, the recorded completion instant. Failed attempts use the same authority at failure recording. Stale summary and problem-filter boundaries are inclusive (`created_at <= observationTime - 15 minutes` or `last_attempt_at <= observationTime - 15 minutes`) and each request derives its boundary from one PostgreSQL `clock_timestamp()` observation. Actionable and dead-letter age gauges use `statement_timestamp()` in their respective aggregate query, clamp future anomalies to zero, and return zero for no matching work. `CURRENT_TIMESTAMP` remains appropriate for the existing transaction-relative due predicate and is fixed at transaction start, so exact due-boundary tests must observe it directly rather than treating the wall-clock `findCurrentTimestamp()` lifecycle observation as equivalent. `statement_timestamp()` gives each read statement one stable observation, and `clock_timestamp()` represents a specific post-lock or creation event even in a longer transaction.

`last_requeued_at` and the requeue action-log `created_at` remain application-clock audit/display metadata. Neither controls eligibility, retry delay, stale classification, metric age, authorization, or another correctness decision. Their ordering can reflect replica clock skew; that residual display limitation is preferable to implying that audit metadata participates in coordination.

## Notification handling

`OrderPlacedNotificationHandler` handles `OrderPlaced` outbox events using the shared event type constant and `OrderPlacedEventPayload` contract. It accepts only `OrderPlaced` event version `1`, rejects unsupported versions before payload parsing or notification creation, validates the version-1 payload fields it needs, and delegates to `NotificationService`. Unsupported versions, malformed JSON, and missing required version-1 payload fields are deterministic contract failures and are dead-lettered immediately. Transient failures from notification creation continue to use the configured `retry-delay` and `max-attempts` policy.

`NotificationService` creates a notification record with:

| Field | Current value |
| --- | --- |
| Type | `ORDER_PLACED_EMAIL` |
| Recipient | Order user's email from the outbox payload. |
| Source event | Outbox event id. |
| Initial status | `PENDING` |

For a new source event, the service first completes the idempotency lookup, builds the notification content, and then
samples PostgreSQL `clock_timestamp()` immediately before entity construction and persistence. That single observation
is the notification's durable `created_at`; it is distinct from the source outbox event's creation time. An idempotent
replay returns the existing row before sampling database time, so replay cannot rewrite the creation instant or move
the notification in delivery order.

This authority is correctness-relevant rather than stylistic. Immediately actionable pending work is ordered by
`COALESCE(next_attempt_at, created_at)` and then `created_at`; actionable age also falls back to `created_at`.
PostgreSQL ownership therefore prevents opposite replica clock skews from reversing durable creation order, making new
work appear old or old work appear new, distorting backlog age, or moving rows across ADMIN `createdFrom`/`createdTo`
windows relative to database-observed creation. A finite claim batch can still delay newer work under sustained older
backlog by design, but replica clock skew no longer introduces that fairness distortion.

## Notification delivery

Notification delivery is represented by a `NotificationSender` abstraction.

Notification timestamps intentionally have separate authorities. PostgreSQL owns durable notification creation,
delivery claim/attempt time, claim expiry, retry scheduling, and successful completion. The token-fenced delivery path
passes these explicit database observations through `claim(...)`, `finalizeSent(...)`, and `finalizeFailed(...)`.
Legacy direct mutation helpers require an explicit timestamp and therefore cannot silently sample replica-local time.
Manual `last_requeued_at` remains application-clock audit/display metadata: requeue clears `next_attempt_at`, so that
value does not control ordering, eligibility, retry timing, authorization, or operational age.

- `NotificationDeliveryPoller` can periodically invoke `NotificationDeliveryProcessor` when `app.notification.delivery.enabled=true`.
- `NotificationDeliveryProcessor` claims pending notifications in batches, calls `NotificationSender`, and finalizes a claim as `SENT` only when the configured transport returns successfully. `SENT` therefore records local transport acceptance, not human receipt. Sender failures follow the existing retry path and eventually become terminal `FAILED` after the configured attempt budget.
- `NoopNotificationSender` is the default fallback only while processing is disabled. It performs no provider I/O and throws if invoked, so skipped delivery cannot finalize `SENT`. Startup fails closed when `app.notification.delivery.enabled=true` and no real `NotificationSender` is configured.
- `SmtpNotificationSender` is an opt-in adapter registered when `app.notification.smtp.enabled=true` and no custom `NotificationSender` is supplied. Startup validates the required non-blank `spring.mail.host` and a compatible `JavaMailSenderImpl` locally. The supported transports are Angus Mail's `smtp` and `smtps`. Spring Boot binds the standard mail settings, and deployment owns the connection, authentication, and TLS policy. See [production mail configuration](../operations/production-configuration.md#conditional-framework-bound-smtp-configuration).
- Connection, socket-read, and socket-write waits default to 30 seconds each. Configure them with `app.notification.smtp.connection-timeout`, `app.notification.smtp.read-timeout`, and `app.notification.smtp.write-timeout`. Production exposes the corresponding `NOTIFICATION_SMTP_*_TIMEOUT` environment variables. Each duration must convert to 1 through 2,147,483,647 whole milliseconds. Conversion discards fractional milliseconds. The adapter applies the timeouts to the active protocol in the sender's effective Jakarta Mail session. Startup also compares each original duration with `app.notification.delivery.claim-duration` (five minutes by default) and requires each timeout to be shorter.
- These timeouts bound individual Jakarta Mail socket operations; they do not establish a strict wall-clock bound for the complete SMTP transaction. Keeping each timeout below the claim lease is a startup safety check, not proof that a send always finishes before lease expiry. Operators must monitor timeout/failure rates and size the lease for their SMTP exchange behavior.
- A successful SMTP call means the configured SMTP transport accepted the call; it is not proof that the recipient received or read the message. Delivery remains at-least-once at the provider boundary. A provider can accept a message before a timeout or before local token-guarded finalization fails, and expired-claim recovery can then cause another external send. Claim tokens fence database finalization only; neither the lease nor socket timeouts provide exactly-once email delivery.

Production exposes delivery enablement explicitly as `NOTIFICATION_DELIVERY_ENABLED` and defaults it to `false`. Enabling processing requires a real sender; relaxed binding can no longer enable the worker while silently retaining the no-op sender. Administrative requeue only returns a terminal failure to pending work and does not bypass this startup/runtime boundary.

Example local SMTP notification configuration:

```properties
app.notification.delivery.enabled=true
app.notification.smtp.enabled=true
app.notification.smtp.from=no-reply@example.com
spring.mail.host=localhost
spring.mail.port=1025
app.notification.smtp.connection-timeout=PT30S
app.notification.smtp.read-timeout=PT30S
app.notification.smtp.write-timeout=PT30S
```

The default Compose stack deliberately omits `SPRING_MAIL_HOST` and `SPRING_MAIL_PORT`, so disabled notification SMTP does not activate Spring Mail or make application health depend on an SMTP server. To opt in under Compose, supply `APP_NOTIFICATION_SMTP_ENABLED=true` together with Spring Boot's required `SPRING_MAIL_HOST` and any provider-required protocol, port, authentication, or TLS variables in a deployment-specific Compose override. Unauthenticated internal relays remain supported. Do not add a placeholder mail host to the default stack. SMTP is neither a readiness nor a liveness dependency. Operators verify DNS, reachability, credentials, certificate trust, sender authorization, and relay policy. Delivery failures continue through the notification retry and recovery path.

## Event metadata and versioning decision

The current outbox contract intentionally stores routing and version metadata outside the JSON payload: `outbox_events.event_type` remains the handler routing source, `outbox_events.event_version` stores queryable positive version metadata, and `outbox_events.payload` contains the raw event-specific payload. Legacy rows and payloads without metadata correspond to implicit version `1`; the schema default stores existing and new rows as version `1`. Existing rows therefore contain raw `OrderPlacedEventPayload` JSON, not an envelope, and new `OrderPlaced` events keep that non-enveloped payload shape. The current supported `OrderPlaced` event version is `1`: the recorder writes version `1` explicitly, and the notification handler accepts only version `1`.

Migration V38 implemented the defaulted version column. The ADMIN outbox API exposes that value in list/detail results
and filters by exact version. Producer and consumer behavior still uses version 1. The original options and proposed
sequence below record the design context. Envelope support remains a future option.

### Original options

| Option | Compatibility and migration impact | Producer changes | Handler changes | Test coverage | Operational/admin API impact | Risks |
| --- | --- | --- | --- | --- | --- | --- |
| Keep `event_type` as the routing source and add optional version metadata only to future raw payloads | No table migration. Existing rows remain readable if added payload fields are optional/ignored by current deserialization. | Add optional metadata fields to future payload records only when needed. | Handlers keep reading the typed payload and default missing metadata to version 1. | Serialization tests proving current raw payload shape remains accepted; handler tests for missing metadata default. | Existing list/detail/filter/requeue APIs continue to work because routing fields stay unchanged. | Metadata is duplicated per payload type and cannot be queried efficiently without JSON inspection. |
| Add nullable `event_version` column to `outbox_events` | Small additive migration if nullable or defaulted. Existing rows can be interpreted as version 1. | `OutboxEvent.pending(...)` and recorders set version for new events after the entity is extended. | Handlers can branch on `event.getEventVersion()` while still parsing raw payloads. | Migration test for default/nullable behavior; repository/entity mapper tests; processor/handler tests for null/default version 1. | Admin DTOs may later expose/filter version, but the first migration can avoid API changes. | Requires schema/entity/API sequencing discipline; adding NOT NULL without a safe default/backfill would break existing rows. |
| Introduce `EventEnvelope<T>` JSON wrapper in `payload` | Breaking if handlers switch directly to envelope parsing, because existing rows are raw payloads. No schema migration, but JSON shape changes. | Recorders write `{metadata..., payload:{...}}` instead of raw payload. | Handlers must unwrap envelope before parsing the typed payload. | Dual-shape parser tests for raw and enveloped JSON; producer tests for the new shape; processor retry tests for parse failures. | Admin detail payload display changes shape for new rows, which can surprise operators and clients that inspect payload. | Highest compatibility risk unless dual-read is implemented before any producer writes envelopes. |
| Support both legacy raw payloads and new enveloped payloads during a transition period | No immediate migration required. Backward compatible if introduced as read-only support first. | Initially none; later producers can opt in event-by-event. | Add an envelope-aware parser that detects wrapper shape and falls back to raw typed payload parsing. | Handler/parser tests for legacy raw payloads, valid envelopes, malformed envelopes, unknown/unsupported versions, and required-field validation after unwrapping. | Admin APIs can remain unchanged, but documentation should state that payload may be raw or enveloped only after producer opt-in. | More parser complexity; ambiguous wrapper field names must be reserved and validated consistently. |

### Original transition sequence

1. Preserve `event_type` as the authoritative routing source. The processor already dispatches by the `event_type` column, so routing should not move into JSON metadata.
2. First implementation PR: add tests and documentation that lock in legacy raw `OrderPlacedEventPayload` support and define version `1` as the implicit version for rows without metadata. Do not change the producer payload shape, processor behavior, or schema in that PR.
3. Second implementation PR: add the defaulted `event_version` column and map it on `OutboxEvent`, with version `1` as the default for existing and newly recorded events. Keep admin API exposure optional and separate from the migration.
4. Only after dual-read support exists, consider an `EventEnvelope<T>` for new event types or explicitly opted-in versions. Envelope writes should be introduced per event type and accompanied by handler tests proving both raw legacy and enveloped rows process successfully.

The current safe slice adds queryable version metadata while keeping `event_type` routing and the raw payload contract unchanged.

## Outbox processor transaction isolation

`OutboxEventPoller` remains the thin scheduled entry point. It has no transaction boundary of its own; when processing is enabled it calls `OutboxEventProcessor.processPendingBatch(properties.batchSize())` from the scheduler thread.

`OutboxEventProcessor.processPendingBatch(...)` is now a non-transactional batch coordinator. It selects a deterministic, limited list of due `PENDING` event ids ordered by `next_attempt_at ASC NULLS FIRST`, `created_at ASC`, and `id ASC`. Candidate selection does not lock rows for the whole batch. The coordinator invokes a separate Spring bean once per candidate id and aggregates only committed `PROCESSED` and failure-recording outcomes into `OutboxEventProcessingResult`; skipped candidates are not counted.

`OutboxEventTransactionalWorker` owns the default transactional worker boundary for one event. It re-locks a single due `PENDING` row by id with `FOR UPDATE SKIP LOCKED`, rechecks eligibility in the database, resolves the handler by exact `eventType`, invokes the handler, and marks the event `PROCESSED` on success. Handler writes such as notification creation and the outbox success transition commit together in this one-event transaction. If the row is missing, locked by another transaction, already processed, no longer pending, or no longer due, the worker skips the candidate.

Multiple coordinator instances may select overlapping candidate ids because candidate selection is intentionally lock-free. Correctness is enforced later by the single-event worker lock and due-`PENDING` eligibility recheck: a locked, already processed, no-longer-pending, or no-longer-due candidate is skipped and is not reported as processed or failed. Candidate overlap can reduce effective batch utilization, but it does not allow duplicate committed processing or overwrite a committed `PROCESSED` transition.

Handler exceptions, persistence exceptions, and transaction commit failures are allowed to escape the worker so that the one-event transaction rolls back completely. The coordinator then calls `OutboxEventFailureRecorder`, which uses `REQUIRES_NEW`, re-locks and rechecks the same due `PENDING` row, and records retry or dead-letter state independently. Non-retryable failures still become `DEAD_LETTER` immediately with the existing `Non-retryable processing failure` reason. Retryable failures keep the existing attempts, retry delay, max-attempt, and `Max attempts exceeded` behavior.

Locks are therefore held for one event attempt rather than for the entire poller batch. One failed transactional handler dependency can roll back only that event's worker attempt; it cannot roll back successful events that already committed in the same coordinator batch. If another processor changes the row before failure recording, the recorder skips rather than overwriting the newer state.

The current handler's notification write commits with the outbox success transition. Attempts that roll back can be
retried. Notification creation also uses the source event ID to deduplicate reprocessed or legacy work. External
notification delivery is a separate at-least-once operation under the claim and finalization contract below.

### Idempotency review for notification creation

Notification creation has two protections tied to `sourceEventId`:

- `NotificationService` first looks up an existing notification by the outbox event id and returns it instead of inserting another notification.
- The database has a partial unique index on `notifications(source_event_id) WHERE source_event_id IS NOT NULL`, so concurrent or repeated inserts for the same source outbox event cannot both commit.

These protections cover duplicate processing of the same outbox event after crashes, retries, manual requeues, or concurrent races where the same event is attempted more than once. They also protect against duplicate notification records when a notification was committed but the outbox event was later retried.

They do not protect against duplicates across different outbox event ids for the same order, side effects that occur outside the database after a notification is later delivered, duplicate rows when `sourceEventId` is null, or duplicate records created by a future handler that does not pass the source outbox event id. This protection must not be removed or weakened when changing transaction isolation.
## Notification delivery transaction contract

Delivery uses three explicit phases. For each item, a short transaction locks one eligible
row with `FOR UPDATE SKIP LOCKED`, assigns a unique claim token and lease, increments
the attempt count, and commits. The configured batch size limits how many of these
per-item cycles a poll processes; later items are not claimed while an earlier send is
still running. The sender then performs SMTP or other external I/O
without a database transaction or row lock. A separate short transaction changes the
row to `SENT`, or durably records a retry/terminal failure, only when the claim token
still owns the row.

PostgreSQL wall time owns durable notification coordination. Eligibility and operational
counts use `statement_timestamp()` in each statement. After claim selection has locked
the row, the worker samples `clock_timestamp()` as `Tclaim` and uses that one instant
for `last_attempt_at` and the base of `claim_expires_at`. Both due and
expired-claim comparisons are inclusive (`next_attempt_at <= statement_timestamp()` and
`claim_expires_at <= statement_timestamp()`), so a row becomes eligible exactly at its
boundary. Administrative delivery-state filtering obtains its observation instant from
PostgreSQL, and actionable age gauges calculate age in PostgreSQL; application replicas
therefore do not classify the same durable state using different host clocks.

The external send occurs after the claim transaction commits. `last_attempt_at` remains
the claim-start instant (`Tclaim`) throughout every claimed attempt, regardless of its
outcome. After the finalization transaction acquires the row lock and confirms token
ownership, success samples `Tsuccess` and stores it only in `sent_at`. A retryable
provider failure samples `Tfailure` at that same boundary and sets `next_attempt_at` to
the persisted value of `Tfailure + retry-delay`. Sampling
`clock_timestamp()` after lock acquisition prevents connection or row-lock wait from
consuming the configured post-failure delay. `CURRENT_TIMESTAMP` is deliberately not
used because PostgreSQL fixes it at transaction start; `statement_timestamp()` is
appropriate for statement-local eligibility, while `clock_timestamp()` represents the
post-lock claim or finalization event. Stale tokens cause no time sample or transition.
A terminal failure clears the claim and preserves `Tclaim` without sampling another
timestamp or calculating a retry. Recovery of an expired final claim also preserves
`Tclaim`. Administrative
requeue is immediately eligible because it clears `next_attempt_at`; its direct JVM
timestamp is requeue audit metadata and does not control eligibility.

The previous application-clock contract was unsafe across replicas without an enforced
clock-skew bound, and this repository provides no deployment configuration, monitoring,
or alert that establishes such a bound. If replica B is ahead of claiming replica A by
`delta = TB - TA`, B observes A's lease and retry boundaries after approximately
`L - delta` and `R - delta` of real time; a replica behind by `|delta|` observes them
after `L + |delta|` and `R + |delta|`. Positive skew at least as large as the remaining
lease can therefore overlap provider sends, while negative skew delays recovery without
a repository-owned bound. PostgreSQL ownership removes application-host skew from these
decisions. It aligns with the outbox and reservation workers because they share the same
durable coordination requirement, not merely for architectural symmetry. Display and
audit timestamps that do not control delivery may continue to use the application
clock or direct JVM time.

The delivery properties validate the representation used by each consumer.

- `app.notification.delivery.fixed-delay` controls the wait after a poll finishes. Spring
  scheduling passes a positive signed 64-bit nanosecond delay to the Java executor.
  Binding rejects durations outside 1 through 9,223,372,036,854,775,807 nanoseconds
  before Spring's conversion can saturate. A bare number is in milliseconds.
- `app.notification.delivery.claim-duration` and `app.notification.delivery.retry-delay`
  produce absolute timestamps from `Tclaim + claim-duration` and `Tfailure + retry-delay`.
  A bare number is in milliseconds. PostgreSQL supplies microsecond-aligned base times
  and stores the deadlines as `TIMESTAMP WITH TIME ZONE` at microsecond precision.
  pgJDBC rounds added fractional microseconds to the nearest microsecond, with a
  half microsecond rounding up. Binding requires at least 500 nanoseconds so that the
  persisted deadline advances, and rejects durations beyond the entire finite PostgreSQL
  timestamp span. The worker checks the actual deadline against the latest finite instant
  after accounting for that rounding. A deadline outside the range fails the transaction
  with the owning property name. The effective upper duration depends on the database
  time at the transition.

Deployment owners choose the cadence, retry delay and claim duration. Scheduler load can
delay a poll, and claim commit time consumes part of the lease. A lease does not bound the
total time spent in the provider or in repeated connection, read and write waits.

An unexpired claim cannot be stolen. An expired claim is eligible for a new worker;
the new token prevents the stale worker from finalizing over that recovery attempt.
An expired final allowed attempt becomes `FAILED`. Operators may requeue only
`FAILED` notifications, so an active claim cannot be mutated concurrently.

The guarantee is at-least-once attempted delivery with bounded retries and
application-level prevention of concurrent delivery for a valid lease. SMTP has no
provider-side idempotency contract: if the provider accepts a message and the process
fails before local success finalization, lease recovery can send it again. The system
therefore does not promise exactly-once external delivery.

For the SMTP adapter, `NotificationSender.send(...)` returning means only that Jakarta
Mail returned without an exception; it does not prove human delivery and supplies no
provider acknowledgement identifier or reconciliation API. An exception, including a
socket timeout, likewise does not prove that the SMTP server rejected the message.
Consequently, both an exception and a successful provider return whose token-guarded
finalization is rejected are operationally ambiguous. The processor records the bounded
`shop.notification.delivery.attempt.total` counter with an `outcome` tag that distinguishes
provider-call exceptions, finalized successes/failures, and rejected success/failure
finalizations. Warning logs for ambiguous outcomes include only the repository notification
and claim identifiers and exception type; they do not include recipient, subject, or body.
Operators should correlate these warnings with SMTP-provider evidence before manually
requeueing a terminal failure, because retry can duplicate a message the provider accepted.
The current generic SMTP transport has neither an idempotency key nor a repository-usable
reconciliation contract. A deterministic `Message-ID` or application correlation header
could aid tracing, but would not provide duplicate suppression; the adapter therefore keeps
`SimpleMailMessage` and the `void` sender contract rather than representing false provider
precision or changing content construction.

The default claim lease is five minutes. Individual transport waits can repeat within
one send and overlap with a later attempt after the lease expires. Token ownership
prevents a stale worker from changing database state while an external send can still
complete.
