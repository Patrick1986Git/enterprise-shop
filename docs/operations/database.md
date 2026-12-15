# Database operations

## Local Docker PostgreSQL

| Setting | Default |
| --- | --- |
| Container service | `postgres` |
| PostgreSQL base image | [Technology pins](../architecture/overview.md#technology-pins) |
| Database | `enterprise_shop_dev` |
| Host binding | `127.0.0.1:${POSTGRES_HOST_PORT:-5433}:5432` |
| Admin user | `${POSTGRES_USER:-postgres}` |
| Runtime application user | `${APP_DB_USER:-shop_dev}` |
| Volume | `enterprise_shop_postgres18_volume` |

Discount-code `valid_from` and `valid_to` values retain their historical PostgreSQL `TIMESTAMP` (without time zone)
storage. They are UTC wall-clock values: checkout takes one instant from the repository-wide UTC application `Clock`,
converts that same sample to a UTC `LocalDateTime`, and uses it for the complete eligibility decision. Both boundaries
are inclusive (`validFrom <= evaluationTime <= validTo`). This explicit interpretation avoids dependence on the JVM
default time zone without changing or migrating existing stored values.

`stripe_webhook_events.processed_at` also retains its historical plain `TIMESTAMP` schema, but new rows have an explicit
UTC wall-clock contract. The replay-barrier `INSERT` samples PostgreSQL `clock_timestamp()` and converts that instant to
a UTC local timestamp in the same statement. The value is the database's observation of successful event-ID
registration near the beginning of webhook handling; it is not Stripe receipt time, processing completion time, or
transaction commit time. Rows written before this contract used replica-local `LocalDateTime.now()` and have no
repository-proven timezone, so they must not be silently reinterpreted or used for cross-replica ordering. The timestamp
is auxiliary operational evidence: no application query, API, metric, index, or cleanup policy reads it. Exact replay
protection belongs to the unique `stripe_event_id`.

The host may separately run a system PostgreSQL instance on `localhost:5432`; Docker PostgreSQL intentionally uses port `5433` by default. The custom PostgreSQL image preserves the Polish full-text-search dictionary files required by Flyway migration V5.

The `dev` profile keeps Hibernate in `ddl-auto: validate`. Schema changes must come from Flyway, not Hibernate auto-DDL. Local Flyway uses the admin/bootstrap identity by default through `spring.flyway.url`, `spring.flyway.user`, and `spring.flyway.password`; the application datasource uses the least-privilege runtime identity.

## Production connection capacity

The pool and timeout audits used Spring Boot 4.2.0, Hibernate ORM 7.4.15.Final, PostgreSQL JDBC 42.7.12,
HikariCP 7.1.0, and PostgreSQL 18. Use the [Maven snapshot guide](../testing/maven-dependency-snapshots.md)
to verify current resolved project versions.

Production Hikari capacity is a deployment-owned contract. Every replica has one application Hikari pool, and production
must supply `DATABASE_MAXIMUM_POOL_SIZE`, `DATABASE_MINIMUM_IDLE`, and
`DATABASE_CONNECTION_TIMEOUT_MILLISECONDS`. The repository deliberately provides no production numeric fallback.
Values must satisfy `maximumPoolSize > 0`, `minimumIdle >= 0`, `minimumIdle <= maximumPoolSize`, and HikariCP's
250-millisecond minimum connection timeout. The runtime pool rejects invalid settings during datasource binding or
validation, before it creates physical connections.

Budget application connections database-wide rather than sizing one replica in isolation:

```text
simultaneously running replicas × DATABASE_MAXIMUM_POOL_SIZE
```

That product is only the application-pool portion of the budget. Reserve capacity for PostgreSQL administration and
operational tooling, Flyway's unpooled lifecycle connection, database/platform requirements, and failures that require
replacement connections. Count old and new replicas simultaneously during a rolling deployment. PostgreSQL
`max_connections` is not wholly available to application pools. The deployment must derive its values from its database
or proxy allowance, concurrency and transaction-duration evidence, rollout policy, and operational reserve; this
repository owns none of those numbers.

`DATABASE_MINIMUM_IDLE` is also per replica. A warm floor therefore consumes idle server connections as replicas and
rollout overlap increase. HikariCP uses `minimumIdle = maximumPoolSize` when minimum idle is omitted, producing a
fixed-size pool, so production requires an explicit choice rather than accidentally inheriting that behavior. Zero is
valid when the deployment chooses elastic creation; a positive warm floor requires deployment evidence.

Connection acquisition waits at most `DATABASE_CONNECTION_TIMEOUT_MILLISECONDS`. At expiry Hikari throws a transient
SQL connection exception and records a timeout metric; HTTP work, authentication lookups, scheduled workers, and the
standard database health contributor all share this bound because they use the application pool. Choose it from the
request, worker, and shutdown budgets. It is not a transaction timeout and must not be copied from SMTP/Stripe bounds
or notification/reservation claim leases: those bound different operations and a complete workflow may acquire more
than one connection in separate transactions.

The acquisition value is a whole number of milliseconds from 250 through 2,147,483,647,499, excluding
2,147,483,647. HikariCP 7.1.0 uses the millisecond value for acquisition, and separately rounds it to the nearest
second with a one-second minimum by default for JDBC `DataSource.setLoginTimeout(int)`. The upper endpoint keeps
that rounded value within the signed 32-bit seconds range. Hikari maps zero to its 2,147,483,647-millisecond
sentinel and skips the JDBC login setting at that sentinel.

With the runtime JDBC URL, Hikari uses its `DriverDataSource`, which writes the derived seconds to the JVM's
`DriverManager`. pgJDBC 42.7.12 normally uses its own `loginTimeout` property, which accepts fractional seconds and
defaults to zero, disabling the separate login timer. `connectTimeout` controls each TCP socket connection attempt
in whole seconds. A deployment that configures these driver options owns their values. Hikari acquisition and JDBC
connection establishment can therefore finish at different times.

The HikariCP lifecycle defaults are a 5-second validation timeout, a 10-minute idle timeout, a 30-minute maximum
lifetime, a 2-minute keepalive, and a 1-millisecond initialization-failure timeout. The
deployment must override relevant standard `spring.datasource.hikari.*` properties when a PostgreSQL service, network,
or proxy imposes a shorter connection lifetime or different keepalive policy. In particular, introducing PgBouncer,
RDS Proxy, or another intermediary requires a compatibility review; the repository assumes none of them and does not
invent their timeout values. JDBC4 `Connection.isValid` is used when no connection test query is configured.

Logical database consumers do not create additional application pools. JPA repositories and transactions, HTTP and
ADMIN operations, the outbox worker, notification claim/finalization, reservation-expiration claim/finalization, and
readiness `db` checks all borrow from the single application Hikari pool. Because production supplies an explicit
Flyway URL and credentials, Spring Boot creates a separate unpooled `SimpleDriverDataSource` for migration lifecycle
connections. Local role bootstrap and ownership-transfer scripts run `psql` outside the application JVM. Integration
tests share their Testcontainers PostgreSQL server while each Spring test context creates its own test application pool;
the test profile caps those pools at four with zero minimum idle. Docker Compose runs one optional development app
service and separate PostgreSQL and one-shot role-bootstrap services; it does not define production topology.

## SQL, lock-wait, and transaction boundedness

The audit treats each timeout layer independently.

| Layer | Current repository contract | What it does not bound |
| --- | --- | --- |
| Hikari connection acquisition | Production must provide `DATABASE_CONNECTION_TIMEOUT_MILLISECONDS`. Hikari applies it only while `DataSource.getConnection()` waits for a pool entry. | SQL, a lock wait, or a transaction after the connection has been borrowed. |
| JDBC connection establishment | pgJDBC `loginTimeout` controls the caller's wait for a new physical connection, and `connectTimeout` controls TCP socket connect operations. Hikari's acquisition setting also supplies a separate JDBC login value as described above. | Reads after login, server execution, and the lifetime of a borrowed connection. |
| JDBC socket reads | `DATABASE_SOCKET_TIMEOUT_SECONDS` supplies `socketTimeout` as 1 through 2,147,483 whole decimal seconds. pgJDBC parses the datasource value as an integer and multiplies it by 1,000 for the signed 32-bit socket read timeout. | Server execution, lock acquisition, transaction duration, and the duration of a request or result comprising multiple reads. |
| SQL statement | Production startup requires the effective runtime-session PostgreSQL `statement_timeout` to be finite. | The deployment owns its value; it is not a whole-request deadline. |
| Lock wait | Production startup requires a finite effective runtime `lock_timeout` shorter than `statement_timeout`. | Correctness-critical locks remain blocking; deployment chooses the permitted wait. |
| Spring transaction | There is no `spring.transaction.default-timeout`, transaction-manager override, or `@Transactional(timeout=...)`. Read-only transactions differ only in the read-only hint, not duration. | Transaction completion and idle-in-transaction time. A Spring timeout, if later used, is not a forceful wall-clock cancellation guarantee for arbitrary blocked driver I/O. |
| PostgreSQL idle transaction | Production startup requires a finite effective runtime `idle_in_transaction_session_timeout`; `idle_session_timeout` remains optional. | The required setting recovers abandoned open transactions, while transaction-free pooled idle sessions need not be terminated. |

PostgreSQL JDBC cancellation is best effort: a JDBC query timeout schedules a separate cancel request, while
`socketTimeout` closes a connection after a socket read receives no data. Those are different failure and recovery
mechanisms: production requires the socket bound and validates effective server-side bounds independently. PostgreSQL
`statement_timeout` measures statement execution on the server;
`lock_timeout` applies while acquiring PostgreSQL locks (including advisory locks) and is useful only when shorter than
the applicable statement timeout. A server/session timeout cancels the statement and leaves an explicit transaction
failed until rollback; transaction-scoped advisory locks are released when that transaction ends, or when the session
ends. Merely terminating an HTTP client does not prove that the servlet thread or JDBC statement has been cancelled.
Normal transaction rollback releases locks; forced JVM/session termination causes PostgreSQL to release them when it
detects the disconnected session.

### Blocking-lock inventory

These are key lock acquisition sites in the production tree. Blocking-lock descriptions refer to the SQL operation
before PostgreSQL applies the session's effective wait policy. The production runtime policy below supplies finite
lock and statement bounds.

| Site | Purpose and contention class | Current wait behavior |
| --- | --- | --- |
| `UserRepository.acquireCommerceLifecycleLock` | Transaction-scoped advisory boundary between User retirement, mutable profile updates, and authenticated Cart/checkout work. It uses the same per-user key as first-Cart creation. | Same-user work waits for the winning transaction and then rechecks active User state; hash collisions can conservatively serialize unrelated users. |
| `OrderRepository.acquireCheckoutIdempotencyLock` | Transaction-scoped advisory lock serializes checkout by user and normalized idempotency key. | Blocking and potentially unbounded. The waiting request thread retains its Hikari connection. Replacing it with `pg_try_advisory_xact_lock` would turn serialization into an immediate failure/retry contract and is not correctness-equivalent. |
| `CartRepository.findByUserIdWithItemsForUpdate` | Cart mutations and post-payment reconciliation serialization. | Normal short contention, but no configured upper bound. |
| `CartRepository.lockCartCreationForUser` | Transaction-scoped advisory serialization only after a cart lookup finds no row. | Same-user first touches wait for the creator transaction; hash collisions can conservatively serialize unrelated first touches. |
| `ProductRepository.findByIdWithLock` | Checkout reservation, inventory restoration, Product retirement/catalog mutation, and review aggregate serialization. | Checkout/inventory/catalog serialization, potentially unbounded; checkout and restoration sort product identifiers before acquiring multiple product locks to reduce deadlock risk. |
| `CategoryRepository.acquireHierarchyMutationLock` | Transaction-scoped advisory lock serializes Category parent mutation and retirement before Category row locking. | Category hierarchy writes and retirement, potentially unbounded. It does not serialize Product assignment. |
| `CategoryRepository.findByIdWithLock` | Serializes active Category assignment with retirement after the hierarchy advisory lock, when applicable. | Product create/update and Category mutation, potentially unbounded. |
| `DiscountCodeRepository.findByCodeIgnoreCase` | Serializes the discount usage check/update. | Correctness-critical row serialization, potentially unbounded. |
| `OrderRepository.findByIdForUpdate` | Payment convergence and reservation-expiration state transitions. | Correctness-critical row serialization, potentially unbounded. |
| `PaymentRepository.findByOrderIdForUpdate` | Payment initialization and terminal webhook convergence. | Correctness-critical row serialization, potentially unbounded. |
| `NotificationRepository.findByIdForUpdate` | Delivery finalization/failure after SMTP returns. | Short worker finalization contention, potentially unbounded. SMTP is outside this transaction. |
| `ReservationExpirationWorkRepository.findByIdForUpdate` | Claim finalization, failure, recovery, and ADMIN operations. | Worker/admin contention, potentially unbounded. |
| `OutboxEventRepository.findByIdForManualRequeueUpdate` | ADMIN manual requeue. | Admin/manual-operation contention, potentially unbounded. |
| `OutboxEventRepository.findDuePendingByIdForUpdateSkipLocked` | Outbox claim/failure coordination. | `FOR UPDATE SKIP LOCKED` deliberately does not wait for a row already locked by another worker. |
| `ReservationExpirationWorkRepository.findClaimableForUpdate` | Reservation-expiration claim coordination. | `FOR UPDATE SKIP LOCKED` deliberately avoids row-lock waits. |
| `NotificationRepository` claim query | Notification delivery claim coordination. | `FOR UPDATE SKIP LOCKED` deliberately avoids row-lock waits. |
| `ProductCatalogFacadeImpl.restoreInventory` | Explicit JDBC `SELECT stock ... FOR UPDATE` before inventory restoration. | Inventory serialization, potentially unbounded. |

`StripeWebhookEventRepository.insertIgnoreDuplicate` is another wait point. Its
`INSERT ... ON CONFLICT DO NOTHING` has no explicit lock clause, but PostgreSQL uniqueness/index conflict resolution can
still wait for a concurrent transaction. Ordinary ORM inserts, updates, deletes, foreign-key checks, and unique checks
can likewise wait even though no lock syntax appears in repository source. Consequently the explicit-lock list is not
a claim that all other SQL is non-blocking.

### Stripe webhook wait and lock order

`PaymentServiceImpl.handleWebhook` verifies the signature before it attempts replay registration or acquires financial
row locks. For an authenticated Stripe event with an ID and type, the transactional handler executes the replay-barrier
`INSERT ... ON CONFLICT DO NOTHING`. A concurrent uncommitted insert of the same Stripe event ID makes PostgreSQL wait
for that transaction's unique-index decision. During that wait the request retains its Tomcat worker, one borrowed
Hikari connection, and its open transaction. It holds no Order, Payment, Product, or Cart row lock yet. If the winner
commits, the waiter returns duplicate and commits no other mutation; if the winner rolls back, the waiter inserts the
barrier and continues. The integration contract proves both branches by observing the waiting backend in
`pg_stat_activity`, without using a sleep as synchronization. The [production runtime wait policy](#ownership-decision)
requires finite PostgreSQL lock and statement timeouts on each new pool connection. The deployment supplies the values.

After a new supported terminal event passes the barrier, database work is ordered as follows:

| Outcome | Ordered operations and possible waits | Locks already held at each wait |
| --- | --- | --- |
| Succeeded | replay insert, pessimistic Order and Payment row locks, provider/money validation and status writes, Cart row lock and reconciliation when a Cart exists, commit | The Payment wait holds the replay unique-key effect and Order lock. The Cart wait additionally holds Payment. On failure, the outer transaction rolls back barrier, statuses, provider attachment, and Cart changes. |
| Canceled | replay insert, pessimistic Order and Payment row locks, sorted Product locks (including the explicit hidden-Product query), inventory/status writes, commit | Each Product wait holds the replay effect, Order and Payment locks, plus earlier Product locks in UUID order. Rollback removes the barrier and restores all pre-transaction financial and stock state. |
| Payment failed | replay insert, pessimistic Order and Payment row locks, provider attachment/status write, commit | The Payment wait holds the replay effect and Order lock. Rollback removes both the barrier and mutations. |
| Unsupported or non-deserializable | replay insert followed by commit, with no financial row lock | Only uniqueness resolution can wait. A thrown failure rolls the insert back. |
| Duplicate | replay insert waits if the first delivery is unresolved, then returns zero after its commit | No later domain lock is acquired. A first-delivery rollback lets this transaction become the processing owner. |

Dirty checking and commit itself can wait for WAL, foreign-key, index, or storage work even where source has no explicit
lock call. Hikari acquisition precedes these operations but its connection timeout stops only pool acquisition; it does
not time a statement after borrowing. Therefore *N* blocked webhook transactions can occupy *N* workers and *N*
connections, up to deployment-selected capacities, while retaining their transactions and acquired locks.

All terminal convergence entry points, including webhook and reservation expiration, acquire Order then Payment.
PaymentIntent attachment also uses Order then Payment. Its preparation transaction locks Payment alone and commits
before provider I/O; it never requests Order while holding that Payment lock. Cancellation then locks Products in
sorted UUID order. Checkout locks its Cart before sorted Products but creates new Order/Payment rows rather than
requesting locks on an existing terminal aggregate. Product mutation/retirement and inventory reservation/restoration
lock Product (and, where applicable, Category) but never subsequently request Order or Payment. Success adds a Cart
lock after Order and Payment; Cart mutation and checkout do not subsequently lock an existing Order or Payment.
Reservation recovery uses Work then Order but does not call terminal convergence while retaining those locks. Thus the
audited production paths contain no reachable `Payment -> Order`, `Product -> Order/Payment`, or `Cart -> Order/Payment`
inverse edge, and no Order/Payment/Product deadlock cycle. PostgreSQL can still choose a deadlock victim for unrelated
or future cycles; that failure aborts the statement and the transaction is rolled back, leaving its replay barrier
retryable.

### User retirement and commerce

User retirement, administrative enable/disable, mutable profile updates, and active current-user resolution share one transaction-scoped advisory lock derived from the User
UUID. Resolution first finds a candidate from the authenticated email, acquires the lock, and repeats the active lookup;
retirement acquires the same lock before its active lookup and soft-delete update. Cart work therefore orders locks as
User lifecycle advisory lock, then Cart row lock; checkout orders them as User lifecycle advisory lock, checkout
idempotency advisory lock, Cart read, then sorted Product row locks. No retirement path takes a Cart or Product row lock.

The winner is allowed to commit atomically. If retirement wins, the repeated active lookup rejects a waiting profile
update, Cart operation, or checkout before it can mutate state. If a profile update wins, retirement waits for its
transaction and then retires the User with the committed profile values intact. A stale application-level profile
mutation or account-state command therefore cannot undo retirement. State changes serialize with each other; disable
increments the credential version atomically with suspension so a later enable cannot resurrect an older token. If a commerce operation wins, retirement similarly waits for its transaction
and then retires the User. For checkout, the winning point is the commit of the preparation transaction containing the
Order, Payment, inventory reservation, expiration work and outbox event. Payment-provider initialization intentionally
runs after that commit. Retirement may therefore complete while the provider call is in flight; the already-authorized,
durably prepared checkout may finish, while any new Cart or checkout request is rejected. No database transaction or
advisory lock is held across provider I/O. The physical Cart and its non-null `user_id` foreign key are retained, but an
owner-activity SQL restriction makes it unavailable to Hibernate after retirement. Historical Orders store User UUID
and email values, not a User association, so their snapshots remain readable and unchanged.

### Category retirement and assignment

Category retirement uses rejection policy rather than cascading or unavailable-association semantics. The transaction
first acquires the single Category-hierarchy advisory lock, then locks the active Category row, checks active Product
and child-Category usage, and sets `deleted` only when both checks are empty. Parent create/update takes the same
advisory lock before locking an active parent, so retirement cannot pass its child check concurrently with a hierarchy
mutation. Product create/update resolves its Category through `ProductCategoryFacade`, which locks that Category row;
Product update retains its existing Product-row-first order. Retirement never locks Product rows, so it cannot form a
Product-to-Category/Category-to-Product cycle.

The row-lock winner determines the race. An assignment that locks first commits before retirement is checked and makes
retirement fail with `CATEGORY_RETIREMENT_BLOCKED`; retirement that commits first makes the subsequent active Category
lookup fail. Rollback releases both advisory and row locks and preserves the pre-transaction state. PostgreSQL retains
the non-null `products.category_id` and both physical Category foreign keys, while Hibernate continues to hide rows
whose `deleted` flag is true. The locking and rejection policy prevents those physical references from pointing from
active Products or active child Categories to a logically hidden Category.

### Discount-code timeout finding

The former `jakarta.persistence.lock.timeout = 3000` hint was introduced with the discount repository and had no
accompanying test, design record, latency evidence, or API contract that established three seconds as a business
requirement. It was therefore dead, misleading configuration and has been removed.

In the resolved Hibernate/PostgreSQL stack, a positive millisecond lock hint is carried in Hibernate's lock options,
but the current PostgreSQL dialect renders the ordinary write lock (`FOR NO KEY UPDATE`) for a positive timeout.
The dialect uses the same blocking clause as it does without a timeout. The retired hint never enforced the
three-second wait. JDBC `Statement.setQueryTimeout` and `jakarta.persistence.query.timeout` govern separate mechanisms. Special
Hibernate lock modes such as no-wait and skip-locked can change SQL rendering, but that does not make an arbitrary
positive JPA duration enforceable on this dialect. The repository retains the pessimistic lock that serializes the
discount usage check/update, while the runtime deployment owns the generic lock-wait duration. When configured for the
runtime identity, PostgreSQL `lock_timeout` controls that wait on the server.

### Ownership decision

The connection-lifecycle audit selects **Outcome B**: production fails closed unless every newly created physical
runtime connection has
finite `statement_timeout`, `lock_timeout`, and `idle_in_transaction_session_timeout` values. The repository owns the
presence/boundedness invariant, while deployment owns every numeric value. `lock_timeout` must be shorter than
`statement_timeout`, so it remains an effective lock-acquisition policy rather than a redundant later cancellation. Safe
values depend on measured query/lock latency, request and worker budgets, database performance, rollout/shutdown policy,
and operational recovery. The repository intentionally does not invent universal numeric defaults. `idle_session_timeout`
is not mandatory because an idle, transaction-free Hikari session retains no transaction locks or partial work. The checkout
advisory lock and each row lock remain repository-owned correctness mechanisms, but their generic wait durations do
not become application correctness numbers. Existing `SKIP LOCKED` coordination remains non-blocking and needs no lock
timeout hint.

Prefer PostgreSQL role or role-in-database defaults scoped to the least-privilege runtime identity for
`statement_timeout`, `lock_timeout`, and `idle_in_transaction_session_timeout`. This covers ORM and native SQL without
high-cardinality per-query configuration and keeps the policy visible to database operators. Validate the effective
values on a fresh runtime session during deployment. Server and database defaults, JDBC startup `options`, session
`SET`, and Hikari connection-init SQL may also supply or override effective values under PostgreSQL's normal precedence.
The validator therefore reads `current_setting(...)` through the runtime `JdbcTemplate`; it neither parses
`DATABASE_URL` nor mutates policy. JDBC URL `options` or Hikari connection-init SQL can also scope a
runtime-session policy, but they couple operational policy to application configuration and should not be combined
with role defaults without a clear precedence rule. Per-query hints are reserved for a proven, query-specific contract.

Do not apply runtime timeouts to `FLYWAY_USER`, the Flyway URL, the PostgreSQL administrative identity, role bootstrap,
ownership transfer, backup/restore, or reviewed maintenance sessions. Migrations and privileged operations have
different duration and recovery requirements. Runtime/Flyway identity separation is therefore also the timeout-policy
boundary; database-wide defaults are unsafe unless they explicitly exclude those identities.

Spring creates the primary runtime datasource used by JPA and `JdbcTemplate`; the explicit production Flyway URL and
credentials create a separate migration datasource. Flyway migration and Hibernate schema validation complete during
context initialization, before `ApplicationRunner` execution. The wait-policy runner therefore borrows only a runtime
Hikari connection after migration. It remains an explicit, fast startup diagnostic before traffic. In addition, the
production Hikari pool runs a read-only `connectionInitSql` check after pgJDBC creates each physical runtime connection
and before Hikari admits it to the pool. The check observes the same four semantic conditions and raises one generic,
non-sensitive error when they are false; it never sets a timeout. This applies to initial fill and to connections made
later for minimum-idle maintenance, demand growth, `maxLifetime` replacement, idle eviction followed by demand,
network/driver failure, database restart or failover, and explicit soft eviction. Borrowing an already pooled
connection does not create a PostgreSQL session and does not rerun the init check.

PostgreSQL role, role-in-database, database, and server defaults are resolved when a new session starts. Changing one
while the application is live leaves existing sessions unchanged but affects later sessions, so startup-only validation
could otherwise produce a heterogeneous pool. JDBC startup `options` are also applied by pgJDBC to every connection
created from the unchanged datasource. An externally supplied session-setting connection-init statement runs for every
new connection but can override defaults according to statement order; production now reserves the repository-owned
Hikari init statement for validation, not value assignment. The application reads effective PostgreSQL session
settings independently of `DATABASE_URL`. pgJDBC gives JDBC URL parameters precedence over datasource properties.
Use the validated `DATABASE_SOCKET_TIMEOUT_SECONDS` setting for the runtime read bound. Deployment owners must
verify the effective bound if they also supply `socketTimeout` in `DATABASE_URL`.

When init validation fails, Hikari closes that candidate and continues its own fill/replacement attempts; no custom
retry loop is added. Existing admitted connections remain usable until ordinary retirement or failure. Callers begin
timing out when no admitted connection is available before `connectionTimeout`; at that point the standard `db`
readiness contributor also reports DOWN, while liveness stays independent. Standard Hikari total/active/idle/pending,
creation, acquisition, usage, and timeout meters plus sanitized pool logs are sufficient evidence, so no custom metric
or high-cardinality tag is added.

The separate `DATABASE_SOCKET_TIMEOUT_SECONDS` requirement supplies pgJDBC's network-read bound. PostgreSQL
server cancellation cannot ensure delivery over a broken network path, while this socket bound cannot cancel server
work or establish a whole-request deadline.

### Production rollout and recovery

1. Connect as the runtime identity and inspect `SHOW statement_timeout`, `SHOW lock_timeout`, and
   `SHOW idle_in_transaction_session_timeout` (or equivalent `current_setting(...)` calls).
2. Configure deployment-selected finite values at the runtime role or role-in-database level, keeping lock timeout
   shorter than statement timeout and leaving migration, admin, restore, and maintenance identities separate.
3. Verify the effective settings in a fresh runtime session and configure a deployment-selected pgJDBC socket timeout
   within the supported range.
4. Deploy the validators. Unsafe or unreadable policy stops startup, and unsafe later physical connections are rejected,
   while diagnostics report only the semantic requirement and never URL, username, credential, or raw driver detail.
5. Verify startup, readiness, ordinary queries, and expected contention before routing traffic.

After an unsafe live mutation or failover, repair the role/role-in-database or replacement-server policy first. Existing
safe sessions need no mutation. Any unsafe sessions admitted before this protection was deployed retain their old
session values and require operator-driven Hikari soft eviction or a controlled replica restart after repair; changing
role defaults does not rewrite active sessions. Once repaired, Hikari's normal retries admit safe replacements and
readiness recovers when the pool can satisfy its database probe. A restored instance receives the same protection after
its pre-start source/target checks, without duplicating the restore rehearsal.

An unsafe session primarily creates an availability risk: an ordinary query, pessimistic row lock, checkout advisory
lock, webhook transaction, or scheduled durable-work transaction can retain a thread and pool connection longer than
the approved operational bound. The locks and transactions still preserve their correctness semantics, and rollback,
idempotency, and durable retry contracts remain intact; an unbounded wait is not itself evidence of data corruption.

No ordering invariant is added between pgJDBC `socketTimeout` and PostgreSQL `statement_timeout`. A shorter socket
timeout can close the client connection before the server cancels the statement, reducing diagnostic clarity and
temporarily leaving server work until disconnect/cancellation is observed, but transaction rollback and connection
discard preserve correctness. Deployment owners should coordinate the values with request, pool, server, and network
budgets; the repository requires only that both independent bounds are positive/finite.

### Failure and observability contract

PostgreSQL reports statement-timeout cancellation as SQLSTATE `57014` (`query_canceled`) and lock-timeout cancellation
as SQLSTATE `55P03` (`lock_not_available`). Terminating an idle-in-transaction session reports SQLSTATE `25P03` and is
a connection-ending failure rather than a normal application result. Depending on the path,
the JDBC error is converted through Hibernate/JPA and Spring persistence exception translation. The current global
handler has no timeout-specific mapping, so an uncaught database timeout follows the sanitized unexpected-error 500
contract; it is not the existing optimistic-lock 409. No 409 or 503 contract is inferred merely by enabling an
operational timeout. Logs and responses must continue to omit raw SQL, lock keys, database identities, connection
strings, and driver messages.

Standard Hikari/Micrometer signals already distinguish acquisition pressure (`hikaricp.connections.pending`,
`hikaricp.connections.acquire`, and `hikaricp.connections.timeout`) from long borrowed usage
(`hikaricp.connections.usage`). They cannot identify whether usage time was query execution, a row/advisory lock wait,
application work inside a transaction, or commit/rollback. PostgreSQL `pg_stat_activity`, `wait_event_type`,
`wait_event`, transaction age, database logs, and timeout SQLSTATEs provide that database-side distinction. Spring does
not currently publish a dedicated query-, lock-, or transaction-timeout counter. No custom SQL metric or
high-cardinality tag is justified until a concrete repository-owned timeout contract exists, and this audit defines no
alert threshold.

## Production migration identity

Production requires two distinct PostgreSQL login identities. `DATABASE_USERNAME` and `DATABASE_PASSWORD` configure the least-privilege runtime datasource. `FLYWAY_USER` and `FLYWAY_PASSWORD` configure the schema migration identity; `FLYWAY_URL` may select a dedicated migration endpoint and otherwise uses `DATABASE_URL`. None of the production Flyway credentials default to the runtime credentials. Missing migration credentials therefore stop startup rather than silently running DDL through the application identity.

The migration identity applies Flyway before Hibernate validates the schema and owns the objects it creates. The runtime identity receives only `CONNECT`, schema `USAGE`, application DML, required sequence access, and required function execution. It must not be a superuser, database or schema owner, table owner, or hold `CREATEDB`/`CREATEROLE`. Production provisioning must establish default privileges for objects created by `FLYWAY_USER`, grant the runtime privileges, and then start the application with both credential sets available through secret management.

This ownership split is part of the V45 append-only boundary. The mutation-rejection trigger deliberately permits the table owner to perform maintenance, while rejecting `UPDATE` and `DELETE` from the non-owner runtime session with SQLSTATE `42501`. Running Flyway as `DATABASE_USERNAME` would make a fresh deployment's runtime identity the protected tables' owner and defeat that boundary.

Production uses `baseline-on-migrate: false`. Supported fresh deployments migrate an empty database from V1, and upgrades retain their existing `flyway_schema_history`; neither path needs automatic baselining. A non-empty schema without Flyway history is rejected so an accidental connection cannot silently adopt an unmanaged schema. Any exceptional legacy adoption requires a reviewed, explicit one-time Flyway baseline procedure before normal startup. Development retains its existing automatic-baseline compatibility.

### Existing production database rollout

Databases first migrated before dedicated Flyway credentials were required may still be owned by the runtime identity. Merely configuring a new `FLYWAY_USER` does not change existing PostgreSQL ownership. Production startup therefore checks, after Flyway and Hibernate initialization, that the runtime connection does not own any of the three V45-protected ADMIN action-log tables and fails if legacy ownership remains.

Use `scripts/transfer-prod-db-ownership.sh` only as a reviewed maintenance operation for that legacy state. It requires a separate PostgreSQL superuser administrative connection through `DATABASE_ADMIN_URL`/`DATABASE_ADMIN_USER`, the exact expected `DATABASE_NAME`, `LEGACY_RUNTIME_USER`, `FLYWAY_USER`, and optional `APP_SCHEMA`. The script validates identifiers and the connected database, refuses equal roles, and refuses `REASSIGN OWNED` when the legacy role owns another database, a tablespace, or objects outside the selected application schema and the repository-owned administrator_lifecycle schema added by V51. Within those safeguards, reassignment covers the current database's schema-managed tables, indexes, sequences, functions, text-search objects, extensions, schema, and database ownership; the script then restores current and default runtime grants while revoking direct role DML. It never reads or prints a database password; supply the administrative password through the normal `PGPASSWORD`/password-file mechanism.

For an existing database, use this ordering:

1. Create and verify a recoverable backup under the [disaster-recovery contract](./disaster-recovery.md), then provision the distinct migration identity.
2. Audit the legacy runtime role's ownership and review the transfer script inputs against the intended database and schema.
3. Stop application writers, run the privileged ownership transfer, and independently verify owners and runtime grants.
4. Configure `DATABASE_*` for runtime and `FLYWAY_*` for migration through secret management.
5. Start the application. Flyway validates the existing history and applies only pending migrations, Hibernate validates the schema, and the production ownership invariant rejects any remaining protected-table ownership.
6. Verify application health, normal runtime DML, and V45 INSERT/SELECT versus UPDATE/DELETE behavior before restoring traffic.

Do not grant the runtime role membership in the migration or administrative role. Do not use automatic baselining or edit `flyway_schema_history` as an ownership-transfer mechanism.

## Least-privilege runtime grants

The runtime role has `LOGIN`, `CONNECT` on `enterprise_shop_dev`, `USAGE` on schema `public`, DML privileges on ordinary application tables, sequence privileges needed by generated IDs, and function execution where required. Direct INSERT/UPDATE/DELETE on `roles` and `user_roles` is revoked; V51 uses constrained ROLE_USER registration and owner-checking triggers that survive blanket public-schema DML refreshes. The runtime has no access to the private administrator promotion schema. It is explicitly kept as `NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION` and does not own the PostgreSQL server.

The operator-history tables (`notification_admin_action_logs`, `outbox_event_admin_action_logs`,
`reservation_expiration_admin_action_logs`, and `stripe_payment_conflict_dispositions`) are append-only for non-owner
runtime identities. The runtime role can insert and query their rows, but database triggers reject row updates and
deletes even though the general table grants include those operations. Flyway creates the triggers while connected as
the administrative schema owner, after the one-shot role bootstrap and before the runtime datasource begins normal
work. Re-running the broad, idempotent role bootstrap therefore cannot remove the protection.

This boundary protects against accidental application or repository mutation and direct mutation through runtime credentials. It does not protect against a PostgreSQL superuser, the table owner, or a migration administrator deliberately changing or disabling the triggers. Administrative retention, if introduced in the future, must use a separate privileged identity; no audit-log retention process currently exists. The [operational data-retention contract](./data-retention.md) defines the evidence and execution boundary required before such maintenance can be introduced. A future operator-history table must attach `reject_runtime_admin_action_log_mutation()` in the same forward Flyway migration that creates the table.

Run the idempotent bootstrap whenever local role grants need refreshing. PostgreSQL is long-running and uses `up --wait`; the bootstrap is a one-shot administrative task and uses `run`, where exit code 0 is success and `--rm` removes the temporary one-off container:

```bash
docker compose up -d --wait postgres
docker compose run --rm --no-deps --build database-role-bootstrap
```

For the full stack:

```bash
docker compose --profile full up -d --build --wait
```

## Inspection commands

```bash
docker compose exec -T postgres pg_isready -U "${POSTGRES_USER:-postgres}" -d "${POSTGRES_DB:-enterprise_shop_dev}"
docker compose exec -T postgres psql -U "${POSTGRES_USER:-postgres}" -d "${POSTGRES_DB:-enterprise_shop_dev}" \
  -c "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolreplication FROM pg_roles WHERE rolname = 'shop_dev';"
docker volume inspect enterprise_shop_postgres18_volume
```

Do not run `docker compose down -v` unless you intentionally want to delete local database data.

## Test database independence

Persistence integration tests use independent Testcontainers PostgreSQL containers and do not use the Docker Compose database or its named volume. Testcontainers may use its dynamically created database owner for isolated Flyway migrations.

## Schema ownership

Application `ROLE_ADMIN` is data in the `roles` and `user_roles` tables, not a PostgreSQL role or login. The repository's
local database-role bootstrap does not establish a first application administrator. The approved local owner uses the
separate [offline operator runbook](./local-administrator.md) after V51. No production operator mutation is supported until the identity,
approval, least-privilege, transaction, and evidence decisions in the
[administrator lifecycle boundary](../architecture/administrator-lifecycle-boundary.md) are resolved. In particular,
do not grant the runtime identity a bootstrap capability or use an ordinary Flyway migration to select a human admin.

| Area | Tables/features |
| --- | --- |
| User/security | Users, roles, user-role join, case-insensitive email uniqueness. |
| Catalog | Categories, products, product images, product search/rating support. |
| Reviews | Product reviews and related constraints. |
| Cart | Carts and cart items. |
| Orders/payments | Orders, order items, discount codes, payments, Stripe webhook idempotency events. |
| Outbox/notifications | `outbox_events` and `notifications`. |

## Persistence conventions

- New schema changes require a new Flyway migration.
- Do not edit historical migrations unless explicitly directed for a controlled repair.
- Keep JPA mappings and migrations aligned; `ddl-auto: validate` should continue to pass.
- Preserve database constraints for uniqueness, status values, non-negative amounts/stock, and relationship integrity.
- Payment/order/cart/stock changes are consistency-sensitive and require focused tests.

## Timestamp note

Historical migrations use plain `TIMESTAMP` columns in several tables. Newer outbox and notification migrations use `TIMESTAMP WITH TIME ZONE` for `created_at`, processing/sent timestamps, and related event state. This documentation records the current real state; do not rewrite existing migrations in documentation-only work.
