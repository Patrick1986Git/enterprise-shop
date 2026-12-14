# Stripe network boundary and recovery

## Audited SDK behavior

The network defaults below were reviewed against Stripe Java `33.4.2`. The [POM](../../pom.xml) owns the current declaration. The audited legacy static configuration defaults to a 30-second connect timeout, an 80-second read timeout, and two network retries. A newly built `StripeClient` has the same timeout defaults and starts with zero retries. The default transport opens an `HttpURLConnection` for each request. The JVM can reuse underlying connections through keep-alive.

The SDK retry wrapper is operation-agnostic, so its configured retry count applies equally to PaymentIntent create, retrieve, and cancel. It retries connection failures whose cause is `ConnectException` or `SocketTimeoutException`, responses explicitly marked `Stripe-Should-Retry: true`, HTTP 409, and HTTP 5xx; `Stripe-Should-Retry: false` takes precedence. Backoff is exponential with jitter, with a 500 ms minimum and 5 second maximum. Each retry sends the same constructed request, including its idempotency header.

Recheck the defaults, retry decisions, backoff, and timeout application when upgrading the SDK. [Stripe Java 33.4.2 sources](https://repo.maven.apache.org/maven2/com/stripe/stripe-java/33.4.2/stripe-java-33.4.2-sources.jar)

## Ownership model: deployment-owned values

Production must supply `STRIPE_CONNECT_TIMEOUT`, `STRIPE_READ_TIMEOUT`, and `STRIPE_MAX_NETWORK_RETRIES`. Connect and read values use Spring `Duration` syntax and must convert to 1 through 2,147,483,647 whole milliseconds. Conversion truncates fractional milliseconds. A positive duration below 1 ms rounds down to zero, which `HttpURLConnection` treats as unlimited. Retries must be zero or positive. Missing or invalid production values fail startup. The `dev` profile explicitly mirrors the audited legacy defaults (`PT30S`, `PT80S`, and `2`) only for local convenience, while tests use short deterministic values. Neither profile establishes a production latency policy.

Production values depend on observed Stripe latency, the inbound request timeout, provider tolerance, platform deregistration latency, and the deployment's unconditional-kill deadline. The connect timeout bounds connection establishment. The read timeout bounds a wait for data on an established connection. A response can require multiple reads, and each retry adds transport waits and SDK backoff. Assess the full call against the reservation claim lease and the 30-second Spring shutdown phase. These settings provide per-operation transport bounds without an end-to-end deadline. [Java 21 URLConnection](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/net/URLConnection.html#setReadTimeout(int))

All outbound calls use one injected `StripeClient`, which owns credentials and network policy without relying on mutable `Stripe.apiKey` or other global client settings. Per-operation `RequestOptions` remain responsible only for operation identity. Webhook signature verification remains local and uses no outbound client.

## Operation semantics

### Create

PaymentIntent creation uses `order-payment-intent-{orderId}`. Checkout preparation and local payment attachment run in separate transactions around, not across, provider I/O. A caller retry for the same order reconstructs the same key, and every SDK retry reuses it. If Stripe commits but the response is lost or times out, no local provider ID may be attached; the later checkout or reservation initialization repeats the keyed create, obtains the same provider operation result, and attaches it. The read timeout therefore creates an ambiguous observation, not permission to create with a different key.

### Retrieve

Retrieval is a read and is inherently safe to repeat. Reservation expiration uses it after committing its durable claim and outside a database transaction. Retries can improve tolerance of transient failures but multiply worker occupancy by attempt timeouts and backoff, so the deployment must include the full policy in its claim and shutdown analysis.

An expired lease permits overlapping provider observations: a replacement owner can
retrieve while the original owner is still blocked or completing. The read itself is
harmless to duplicate. Token checks prevent the stale owner from finalizing over the
replacement claim, but the worker is at-least-once rather than exactly-once.

### Cancel

Abandoned reservation cancellation uses `order-reservation-expiration-{orderId}`. SDK retries preserve that key. If cancellation succeeds at Stripe but its response is lost, the claim is retried; a later retrieve observes `canceled` and converges local payment, order, and inventory state. A signed `payment_intent.canceled` webhook converges through the same terminal transition. Repeating cancel with the same key cannot authorize a distinct cancellation operation.

Two owners can therefore repeat the same keyed cancellation after lease expiry without
authorizing a second logical cancellation. Payment creation uses its separate stable
order key, and terminal payment/order transitions converge under database locks.
Inventory restoration occurs only through that convergent canceled transition, so an
overlap does not release inventory twice even though provider calls can overlap.

### Webhooks and health

Webhook construction verifies the supplied signature locally before durable event-ID registration. The unique
`stripe_event_id` is the replay authority. Its insert and terminal convergence share the transactional webhook boundary,
so a later failure rolls both back and permits a provider retry; a duplicate does not overwrite the original row. The
row's `processed_at` is sampled by PostgreSQL in that insert and records UTC registration observation, not provider
receipt, completion, or commit. Exact replay protection and succeeded, failed, or canceled terminal convergence are
otherwise unchanged; transport timeouts do not apply to this boundary. Stripe remains excluded from readiness and
liveness because replica admission and restart must not depend on an external provider. Durable request idempotency,
webhook replay protection, claims, and terminal reconciliation—not a health probe—recover ambiguous outcomes and forced
termination.
