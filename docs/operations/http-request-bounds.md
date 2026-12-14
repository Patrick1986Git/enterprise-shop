# Inbound HTTP request resource bounds

## Audited stack and ownership

This audit used Java 21, Spring Boot 4.2.0, Spring MVC 7.1.0, application Jackson 3.1.9, and embedded Tomcat 11.0.25 with the NIO HTTP/1.1 connector.

- **Outcome B (deployment-owned)** applies to a generic raw request-body ceiling. Neither the application nor Stripe provides evidence for one repository-wide byte value, and Tomcat has no connector attribute that limits every JSON or raw body. Every production edge must reject bodies above a reviewed deployment limit before forwarding them. Select the value from measured traffic, client compatibility, replica memory, and edge behavior; this repository deliberately does not invent it.
- **Outcome C (finite framework defaults)** applies to headers, header count, cookies, parameters, form bodies, multipart metadata, and abandoned-body swallowing. The exact defaults are recorded below. There is no current evidence for replacing them.
- DTO validation remains an **application semantic contract**, not a transport bound. It runs after framing and body conversion and cannot protect the parser from an arbitrarily large raw body.

No application behavior or OpenAPI schema changes result. There is no new application `413 Payload Too Large` contract and no custom body-size filter. The deployment edge's body rejection is an operations contract and must be tested there.

## Request parsing paths

Typed application bodies use JSON. Spring MVC's Jackson converter reads the servlet stream into the target DTO. Jackson's default `StreamReadConstraints` cap nesting depth and individual number, string, and property-name lengths. Total document length and token count remain unlimited by default, and the repository supplies no overrides. The parser can allocate objects and scan ignored input before Bean Validation runs.

The Stripe endpoint uses Spring's string converter. It consumes the entire body into a Java `String` before the controller calls signature verification. The exact received string is passed to Stripe without parse/re-serialization. No Tomcat or Spring MVC raw-body byte ceiling protects that conversion.

There is no production `@RequestPart`, `MultipartFile`, servlet input-stream/reader access, or form-urlencoded body handler. Tomcat parses form bodies into parameters only when parameter access triggers it. Standard servlet multipart support is on the classpath, but no route consumes parts. A future form/upload endpoint must repeat this audit.

## Body conversion and validation

Use the [generated OpenAPI contracts](../api/overview.md) and their controller and DTO sources for supported operations and semantic limits. Spring MVC performs body conversion before DTO validation, and bearer authentication can perform a database lookup before MVC reads a body. See [HTTP capacity](./http-capacity.md#representative-resource-shapes) for the downstream work admitted by representative operations.

The product-image item bound mirrors the existing `VARCHAR(512)` persistence width conservatively: PostgreSQL measures characters, while Bean Validation applies `CharSequence.length()` and therefore counts Java UTF-16 code units. The repository contains no product, client, response-size, or deployment evidence from which to select a numeric gallery maximum, so the collection intentionally has no item-count constraint; measured production payload and rendering requirements are needed before selecting one. Generic raw-body boundedness remains a separate concern that must occur before DTO construction.

## Product gallery ordering

The administrator-supplied list order is the display order. The application persists new and replacement galleries with contiguous zero-based `sort_order` values, and JPA loads images by `sort_order` then image UUID. The first image in that order is the main image. The database guarantees non-null, non-negative positions; the application guarantees contiguous positions for its writes. It deliberately does not impose per-product uniqueness because replacement uses orphan removal and a transient delete/insert flush sequence must not make a legal reorder fail.

Migration V48 normalizes historical rows by their previous `sort_order`, with image UUID as the deterministic fallback for null or equal positions, before making the column non-null. This preserves every image but does not claim to recover an unknowable historical display order. Gaps and duplicate positions can still be read deterministically by the same `sort_order`, UUID ordering if data is written outside the application.

## Effective Tomcat and servlet limits

The following limits apply with the repository's Spring Boot and embedded Tomcat configuration.

| Surface | Effective value | Scope and rejection behavior |
| --- | --- | --- |
| Request line plus request headers | 8,192 bytes (`maxHttpRequestHeaderSize`) | Connector parsing; rejected before servlet/controller execution, commonly HTTP 400 or a closed connection if no response can be written |
| Header count | 100 (`maxHeaderCount`) | Connector-wide aggregate; no custom per-header limits |
| Cookie count | 200 (`maxCookieCount`) | Tomcat cookie parsing; stateless authentication does not use cookies |
| Request parameters | 1,000 (`maxParameterCount`) | Applies to query and parsed form/multipart parameters. Tomcat raises a parameter parsing exception when the count is exceeded. |
| Form POST converted to parameters | 2 MiB (`maxPostSize`) | Form-urlencoded/parameter conversion only; **does not limit JSON or Stripe raw strings** |
| Multipart parts | 50 (`maxPartCount`) | Multipart only; no current endpoint requests parts |
| Header bytes per multipart part | 512 (`maxPartHeaderSize`) | Multipart only |
| Aborted body swallowed | 2 MiB (`maxSwallowSize`) | Bytes drained after an aborted upload; not an accepted-body ceiling |
| Spring servlet multipart file/request | 1 MiB / 10 MiB defaults | Standard multipart resolver only; neither limits JSON and no current endpoint consumes multipart |
| Generic JSON/raw body | **No Tomcat or Spring MVC maximum** | Must be bounded by the production edge under Outcome B |

`Authorization`, `Stripe-Signature`, `Idempotency-Key`, cookies, and forwarded headers share the 8 KiB aggregate buffer and 100-header count. This bounds aggregate header parsing before application code. Checkout separately bounds `Idempotency-Key` semantically. Forwarded headers remain untrusted. No per-header filter or logging of rejected values is justified.

## Slow clients and execution timing

Tomcat defaults `disableUploadTimeout` to `true`, which Spring Boot leaves in effect in the audited stack. The configured production `server.tomcat.connection-timeout` therefore covers request-line and body socket reads. The separate default 300-second `connectionUploadTimeout` would apply only with `disableUploadTimeout=false`.

This is a socket-read inactivity timeout, not a total upload deadline: a sender delivering data before each read times out can retain an admitted connection and, during MVC conversion, a worker for longer. The edge must own an absolute upload duration or minimum-rate policy if needed. After conversion, this timeout does not bound controller, BCrypt, DB, or provider work.

## Stripe and authentication findings

Stripe requires verification against the unmodified payload. Tests establish preservation of that behavior, but Stripe documentation reviewed for this integration does not publish an authoritative maximum webhook payload supporting a repository-owned number. The webhook remains inside the deployment-owned body policy. Its valid payload is fully materialized before signature checking, so signature failure does not undo that memory/parsing cost.

Login and registration constraints prevent oversized accepted credentials from reaching BCrypt, but only after conversion. Large raw JSON can consume socket time, parsing, and memory first. Valid JWT-bearing requests can cause active-user lookup before MVC reads a body. Finite connector header limits bound headers; the deployment body ceiling must reject oversized public authentication bodies at the edge. Resource bounds do not replace edge throttling.

## Failure semantics and observability

- Connector header violations happen before servlet execution and may not create `http.server.requests` observations. Use edge status/connection counters and sanitized Tomcat parser logs; never log rejected values.
- Edge body-limit and upload-time rejections use the edge's response/connection contract. The application does not promise 413, and these are not visible to application metrics unless the edge exports them.
- Malformed/unreadable JSON reaches Spring MVC conversion handling and gets the existing sanitized 400 response. DTO constraint failures get the existing sanitized validation 400 after conversion.
- A body-read timeout may close the connection or surface as I/O/error response depending on progress. It is not an execution timeout and need not invoke a controller.
- Form, multipart, and swallowed-body limits have container-specific pre-controller behavior and are not current endpoint contracts. Do not advertise a uniform status.

Standard `http.server.requests` covers requests reaching application instrumentation. Pre-servlet rejection and disconnected or slow clients need edge and host evidence, supplemented by [connector metrics where available](./http-capacity.md#standard-metrics).

## Production evidence gate

Before routing traffic, retain reviewable edge evidence for the chosen maximum body bytes, equivalent handling of chunked/fixed-length bodies, early rejection without forwarding, absolute upload-duration/minimum-rate policy where required, sanitized logs, and fixed-cardinality metrics. Test the largest legitimate JSON and Stripe fixtures plus oversized and slow uploads. Keep the ceiling coherent with edge buffering and replica heap/concurrency; a streaming edge that forwards before enforcing its final ceiling does not establish a pre-application bound.
