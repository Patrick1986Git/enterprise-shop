# Application lifecycle and replica termination

## Application contract

Enterprise Shop supports one or more replicas but does not own a production load balancer or deployment manifest. The application contract is:

- `GET /actuator/health/liveness` reports only Spring application liveness. A shared PostgreSQL outage must not turn this signal down and trigger replica restart loops.
- Under the `prod` profile, `GET /actuator/health/readiness` combines Spring readiness with the standard `db` health contributor. A replica is therefore not eligible for business traffic while it is starting, shutting down, or unable to reach PostgreSQL. Optional SMTP delivery and Stripe are not readiness dependencies.
- Health details remain governed by `management.endpoint.health.show-details=when_authorized`. The health endpoint and its component paths retain the existing anonymous access policy; privileged Actuator endpoints remain ADMIN-only.
- `GET /actuator/health` remains the aggregate operational health endpoint. Docker Compose uses it because the local full-stack smoke check is expected to fail when its PostgreSQL service is unavailable. Production traffic routing must use readiness rather than aggregate health or liveness.

The shutdown behavior below was reviewed with Spring Boot 4.2.0, which defaults to graceful embedded-server shutdown. The repository explicitly configures graceful shutdown and a 30-second timeout for each lifecycle shutdown phase. On `SIGTERM`, Spring publishes `REFUSING_TRAFFIC`, rejects new server work, and gives already accepted HTTP requests up to the web graceful-shutdown phase timeout to finish. The executable-form Docker `ENTRYPOINT` makes the JVM the container process, so it receives the signal directly.

The timeout applies to each phase. SMTP and SMTPS connect, read, and write timeouts default to 30 seconds each and bound
individual transport waits. Each configured timeout must be shorter than the notification claim. A send can involve
multiple waits and extend past an individual timeout or the claim. Stripe connect timeout, read
timeout, and automatic retry count are mandatory deployment-owned settings applied by one repository-owned `StripeClient`.
Choose them from measured latency and the deployment's HTTP, shutdown, and unconditional-kill budgets. The timeouts
bound connection establishment and individual read waits. A response can require multiple reads, and retries repeat
transport waits and add SDK backoff. A call can therefore outlive a Spring phase. If an HTTP or worker operation is
still running when the deployment forces termination, durable idempotency, transactions, claims, retries, and
reconciliation protect recovery. See [Stripe network boundary](../architecture/stripe-network-boundary.md).

The relevant shutdown phases run from highest to lowest. Web graceful shutdown runs at phase `2147482623`, web-server stop at `2147481599`, and the auto-configured scheduler and executor infrastructure at phase `1073741823`. The web graceful phase and scheduler phase can each legitimately consume the configured 30 seconds; web-server stop between them is synchronous and is not expected to add another asynchronous wait. Scheduler early shutdown begins at context close, so its work can finish while HTTP requests drain, but that overlap is not guaranteed: an in-flight task can remain when the later scheduler phase is reached and make that phase wait.

Docker Compose therefore grants the application 65 seconds after its stop signal: at most 30 seconds for web request draining, at most 30 additional seconds for the later scheduler phase, and a five-second margin for the synchronous web-server stop, remaining bean destruction, and JVM exit. This is the intended complete-lifecycle allowance for the lifecycle topology currently present in the application, not a hard guarantee against a stuck destruction callback and not a generic formula for future `SmartLifecycle` additions. At 65 seconds Compose may force termination and durable recovery applies. Any new materially blocking lifecycle phase must revisit both this derivation and the Compose grace period. A production deployment must separately add its own load-balancer polling and deregistration latency before its unconditional-kill deadline.

## Deployment-owned rolling sequence

For replacement of replica A while replica B remains available, the deployment platform must:

1. poll A's readiness endpoint and route traffic only while it returns success;
2. initiate normal termination with `SIGTERM` and stop routing new traffic to A when readiness becomes unavailable;
3. allow for health-check propagation and connection draining at the external edge;
4. allow for both bounded Spring lifecycle phases and ordinary process exit before forcing termination; and
5. retain at least one ready replica, such as B, throughout the rollout.

Spring can expose state and drain requests already admitted to Tomcat, but it cannot remove A from an external routing table. The deployment must account for its own polling interval and deregistration latency in addition to the application's multi-phase lifecycle allowance. Authenticated reads, checkout, order mutations, payment-intent creation, webhooks, and ADMIN commands all use the same server drain boundary; there is no endpoint-specific shutdown bypass.

An admitted webhook blocked inside PostgreSQL is allowed to drain during the web phase, but the 30-second lifecycle
phase does not itself cancel JDBC or establish a database statement deadline. If the platform ultimately terminates the
JVM, its database sessions disconnect and PostgreSQL releases their row, uniqueness, and transaction-scoped locks;
uncommitted replay registration and financial, inventory, and Cart mutations roll back. Stripe receives no successful
acknowledgement from a terminated request and can retry, at which point the absent replay row permits processing.
Reservation and notification claim leases are separate worker-recovery contracts and do not extend webhook request
lifetime.

Production Tomcat worker, connection, accept-backlog, and request-read limits are deployment-owned and mandatory as
described in [HTTP admission capacity and backpressure](./http-capacity.md). Graceful shutdown pauses new connector
admission; work already accepted or executing still consumes the 30-second web phase. Connector and OS queues do not
extend that phase, so excessive connection or accept queues can retain clients and undermine a predictable practical
drain even though Spring still bounds the phase.

## Scheduled workers

Spring's auto-configured scheduler is a lifecycle-managed `ThreadPoolTaskScheduler`. On context close its early-shutdown signal stops accepting/starting scheduled work, but does not itself prove that a currently executing invocation has completed. The scheduler's coordinated stop occurs later, in phase `1073741823`, and can wait up to that phase's separate 30-second timeout for the invocation. It does not enable `spring.task.scheduling.shutdown.await-termination`: enabling that mode would defer scheduler shutdown and can allow scheduled triggers to continue during later context-close processing. If the scheduler phase expires, executor destruction interrupts remaining work.

The scheduler has one thread by default, so the three pollers do not execute concurrently within one replica. Multiple replicas may poll concurrently, and their existing database coordination remains the authority for ownership.

### Outbox

An outbox candidate remains `PENDING` until its handler and `markProcessed` operation commit in one transaction. A graceful stop lets the current invocation finish within the scheduler phase budget, which is distinct from the earlier web drain phase. Forced termination rolls back an incomplete transaction, leaving the event available to another poll; retry and dead-letter accounting handles committed failures. No separate in-memory claim has to expire.

Fixed delay starts after a poll finishes. Retry delay controls the PostgreSQL eligibility deadline for a
failed attempt that can be retried. Deployment owners choose both intervals independently of the scheduler
shutdown budget. [Outbox timing contract](../architecture/outbox-and-notifications.md#outbox-processing)

### Notification delivery

Notification delivery commits a tokenized `PROCESSING` claim before provider I/O, whose transaction is separate from sending and finalization. A graceful stop gives the current batch the scheduler phase budget to finish; it does not borrow or extend the web drain phase. If termination occurs after SMTP accepted a message but before success finalization, the claim becomes eligible again after its five-minute default duration; duplicate delivery remains an unavoidable at-least-once boundary and the claim token prevents a stale worker from finalizing a newer claim. Expired claims at the attempt limit become failed rather than cycling forever.

Fixed delay controls the cadence between polls. Claim duration and retry delay set
separate PostgreSQL deadlines. At the attempt limit, failure finalization clears the
claim without scheduling a retry. Individual SMTP and SMTPS waits and the scheduler
shutdown phase have separate bounds. [Notification timing contract](../architecture/outbox-and-notifications.md#notification-delivery-transaction-contract)

### Reservation expiration

Reservation expiration commits a tokenized five-minute claim lease before Stripe work. Stripe calls occur outside the claim transaction, and terminal transitions are convergent. Its in-flight invocation receives the scheduler phase budget, independently of HTTP draining. When sizing the call policy against the lease and termination allowance, account for connection establishment, potentially multiple read waits per attempt, and Stripe Java's retry backoff. The lease governs when another replica may reclaim work, subject to the retry delay and attempt budget. Provider idempotency and terminal-state convergence protect payment and inventory state when termination occurs between a provider response and local finalization.

PostgreSQL is the shared authority for reservation creation, work eligibility, leases, retries, and
worker finalization timestamps. After the checkout idempotency lock proves that no durable order
already exists, checkout samples PostgreSQL wall-clock time with `clock_timestamp()` immediately
before reading the cart. `reservation_expires_at` is that sample plus the configured reservation
duration, and the new work row's `due_at` and `next_attempt_at` are the identical instant. Cart reads,
discount validation, product locking and inventory reservation, order/payment/work/outbox persistence,
and commit therefore consume part of the configured duration; request admission, database connection
acquisition, and idempotency serialization do not. An idempotent retry reuses the existing deadline and
does not sample a new reservation start. Stripe PaymentIntent creation begins only after commit, so it
runs while the reservation countdown is already active.

Discount eligibility remains a separate business observation sampled from the application `Clock`.
It is not derived from PostgreSQL reservation time, and changing reservation authority therefore does
not change the established deterministic discount-time contract. Legacy adoption samples
`clock_timestamp()` after locking and validating the order and persists that same instant as both the
order deadline and work due time, making the unmanaged reservation immediately eligible according to
the worker's PostgreSQL clock without granting a fresh reservation duration.

All four reservation timings accept Spring duration strings, including ISO-8601 and simple unit
suffixes. Bare numbers mean milliseconds. The scheduler waits `fixed-delay` after a poll finishes
(default `PT10S`) and accepts 1 through 9,223,372,036,854,775,807 nanoseconds. The reservation duration
(default `PT30M`), claim lease (default `PT5M`), and retry delay (default `PT1M`) must advance a stored
PostgreSQL timestamp by at least one microsecond. pgJDBC rounds to the nearest microsecond and rounds
a half microsecond up, so these three durations accept at least 500 nanoseconds and at most the finite
PostgreSQL timestamp span, including the final roundable nanoseconds.

The usable maximum depends on the sampled database time. The last raw deadline that rounds to a finite
`TIMESTAMPTZ` is `+294276-12-31T23:59:59.999999499Z`. Checkout validates the effective deadline
before reserving inventory. Claim and retry finalization validate after acquiring the work lock and
before changing ownership, attempts, or timestamps. A deadline outside the finite range fails the
transaction and identifies the affected property. Deployment owners choose cadence, reservation
lifetime, lease, and backoff within those representation limits and account for processing and
provider delays. [Production configuration inventory](./production-configuration.md)

Candidate discovery and locked claim acquisition independently use
the PostgreSQL statement start time and inclusive `next_attempt_at <= now` and
`claim_until <= now` predicates. They can disagree only when time legitimately advances
across the two statements or another transaction changes the row; the locked statement
remains authoritative. Application-replica clock skew cannot make one replica steal a
still-valid claim or defer a due retry.

After a claim row is acquired with `FOR UPDATE SKIP LOCKED`, the claim transaction samples
PostgreSQL wall-clock time with `clock_timestamp()`. `claim_until` stores that post-lock
`Tclaim` plus the configured claim lease at microsecond precision. A competing lock causes the statement
to skip the row, while connection-pool acquisition occurs before the eligibility statement;
neither delay is charged against the lease before ownership is established. The commit
itself can consume a small part of the durable lease, so the lease remains a recovery
bound rather than an exactly five-minute post-commit guarantee.

Provider work then runs without a row lock or database transaction. Completion acquires
the token-owned row and records PostgreSQL `completed_at` after the lock. Failure
finalization also acquires the row first, then samples `Tfailure` with
`clock_timestamp()`. `next_attempt_at` stores `Tfailure + retry-delay` at microsecond
precision, including for a final provider failure. Exhaustion also stores `Tfailure` in
`failed_at`, and the worker only selects `PENDING` and expired `CLAIMED` work. Ordinary `FOR UPDATE` wait and
connection acquisition therefore cannot shorten the configured post-finalization delay.
The PostgreSQL transaction timestamp (`CURRENT_TIMESTAMP`) is deliberately not used for
these post-lock samples because it is fixed at transaction start and could predate a row
lock wait; `clock_timestamp()` returns actual wall time at the sampling statement.

ADMIN recovery locks both work and order state before sampling the same database clock.
It either completes work for an already-terminal order or immediately requeues a `NEW`
order by setting `next_attempt_at` and `last_recovered_at` to that recovery boundary.
Recovery authorization, attempt budgeting, unique claim tokens, stale-token rejection,
and `FOR UPDATE SKIP LOCKED` behavior are unchanged.

## Partial failures

- **PostgreSQL outage:** aggregate health and production readiness fail; liveness remains healthy while the application process itself is viable. This drains business traffic without asking the platform to churn every replica.
- **Application pool saturation:** the standard `db` contributor competes for the same Hikari pool as application work. If it cannot acquire a connection before the deployment-owned connection timeout, readiness reports down for that observation; liveness remains independent. A transient saturated observation can therefore remove a replica from traffic, but pool utilization is not itself a liveness condition.
- **Slow, leaked, or long-held connections:** these can produce the same acquisition-timeout symptom as legitimate concurrency. Diagnose active, idle, pending, acquisition-time, usage-time, creation-time, and timeout metrics together with database telemetry; readiness alone cannot distinguish the cause.
- **Connection-creation failure:** Hikari may serve existing healthy idle connections while replacement creation is failing. Once no usable connection can be acquired within the configured bound, affected operations and the `db` contributor fail. This is distinct from a configured capacity ceiling even though callers ultimately see acquisition failure.
- **Runtime wait-policy drift:** every new production runtime physical connection is checked before pool admission. An
  unsafe failover target or live PostgreSQL default change therefore causes connection creation to fail while already
  admitted healthy sessions can continue. Readiness remains UP only while its standard `db` probe can borrow a usable
  connection; it becomes DOWN when acquisition times out. Liveness deliberately remains independent, avoiding a
  restart loop against an unrepaired database policy.
- **SMTP or SMTPS unavailable or disabled** has no effect on readiness or liveness. Enabled delivery uses the configured JavaMail timeouts for individual waits and recovers through notification retries and claims.
- **Stripe unavailable:** it does not affect readiness or liveness; a provider health check would couple replica admission and restart behavior to an optional external dependency without improving durable recovery. The configured timeouts bound connection establishment and individual read waits, so an SDK attempt may outlast either timeout. HTTP callers receive the operation result if it completes during draining; otherwise checkout idempotency and payment reconciliation make a later retry safe. Reservation work recovers through its lease and convergence rules.
- **Lifecycle allowance exceeded:** the deployment may force termination. Database transactions roll back, durable pending work remains, notification and reservation claims expire, and idempotent/convergent processing recovers ambiguous provider outcomes. The per-phase timeout must not be extended to the five-minute leases merely to hide forced termination; leases are recovery bounds, not drain targets.

Size the shutdown allowance using the application's transaction and work budgets. Hikari acquisition, JDBC login and
socket reads, PostgreSQL statement and lock waits, and idle-in-transaction termination each cover a different phase
or event. A transaction can span several of those waits. See [database timeout boundaries](./database.md#sql-lock-wait-and-transaction-boundedness).
