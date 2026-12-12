# Apache Maven 3.10.3 distribution qualification

The comparison starts from protected master `d6467814eb83372003245c6d43aaa579182be978`. Its tree `969acf0d6e42d96f28cbed87a7fb7cb4be6368a7` matches the independently reviewed #539 candidate. The existing Maven Wrapper 3.3.4 `only-script` launcher uses the unmodified Apache binary ZIP. [Protected commit](https://github.com/Patrick1986Git/enterprise-shop/commit/d6467814eb83372003245c6d43aaa579182be978) · [Dependabot #528](https://github.com/Patrick1986Git/enterprise-shop/pull/528)

## Release and signer authority

The Apache Maven project lists 3.10.3 as a stable release, and the ASF CDN's Maven 3 directory serves 3.10.3. Maven Central lists 3.10.3 as the highest final version and also lists the Maven 4 release candidate 4.0.0-rc-7. The unsigned annotated tag object `f453b94e67e3fbcfdfae1393ec6441c1bbf95621` points to immutable source commit `4234abdc589185140e07bdddc1df8641e20288df`. [Apache release](https://github.com/apache/maven/releases/tag/maven-3.10.3) · [ASF CDN](https://dlcdn.apache.org/maven/maven-3/) · [Central metadata](https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/maven-metadata.xml) · [Source commit](https://github.com/apache/maven/tree/4234abdc589185140e07bdddc1df8641e20288df)

GnuPG in an isolated keyring verified the detached ASF ZIP signature dated 2026-12-07 with `GOODSIG` and `VALIDSIG` for Tamas Cservenak, fingerprint `88BE34F94BDB2B5357044E2E3A387D43964143E3`. The fingerprint matches the signer previously anchored to the ASF committer and Maven PMC records in the 3.10.1 review, and a fresh copy of the signer's public key agrees. The ASF CDN and archive supply identical signature, checksum and release key files. [Prior signer verification](maven-3.10.1-qualification.md#release-and-signer-authority) · [Signer public key](https://github.com/cstamas.gpg) · [ASF release signature](https://archive.apache.org/dist/maven/maven-3/3.10.3/binaries/apache-maven-3.10.3-bin.zip.asc)

| Artifact | Verified identity |
| --- | --- |
| Maven 3.10.3 binary ZIP | 9,439,663 bytes |
| ZIP SHA-256 | `2de8fb0ea3128cf57d070602a2aa05821647943e1e09bd36f29eb1f7b2bd935d` |
| ZIP SHA-512 | `008350813d96c3c8acfb9aab794f4ee6604d6834a48b313201a4dbd37836b65b1a116dd1f70a6352155fd9cde0296574beb00ee74e9d3484ecd233932d298fe9` |
| Distribution POM SHA-256 | `5c0a8b707a38794f973b5080ba8d45d859c7a28772e7a239ddc5f646384598bb` |

Independent hashes agree with ASF's published SHA-512 and the reviewed wrapper SHA-256. The Apache CDN, ASF archive and exact Maven Central ZIP are byte-identical. The authoritative distribution POM matches the immutable source POM byte for byte. [Apache ZIP](https://dlcdn.apache.org/maven/maven-3/3.10.3/binaries/apache-maven-3.10.3-bin.zip) · [ASF SHA-512](https://archive.apache.org/dist/maven/maven-3/3.10.3/binaries/apache-maven-3.10.3-bin.zip.sha512) · [Central ZIP](https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.10.3/apache-maven-3.10.3-bin.zip) · [Central POM](https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.10.3/apache-maven-3.10.3.pom)

## Cumulative release changes

Maven 3.10.2 restored lifecycle mapping overrides by build extensions and corrected imported BOM caching, version range caching and plugin execution inheritance. Resolver 2.0.26 expanded HTTP retry eligibility to 502 and 504 and corrected transport response handling. Maven 3.10.3 reconciled same-reactor BOM management, exposed Sisu annotations to plugins, improved encrypted credential diagnostics and replaced Maven Core's SLF4J logging bridge with Commons Logging. Removing legacy Maven 2 compatibility code makes Install 3.x and GPG 3.x necessary for their respective standalone install and sign-and-deploy goals. The repository's managed Install Plugin is already 3.x. Resolver 2.0.27 fixed omitted transitives after version conflicts, aligned HTTP transport authentication, bounded JDK transport body reads and preserved Wagon download modification times. [Maven 3.10.2](https://github.com/apache/maven/releases/tag/maven-3.10.2) · [Maven 3.10.3](https://github.com/apache/maven/releases/tag/maven-3.10.3) · [Resolver 2.0.26](https://github.com/apache/maven-resolver/releases/tag/maven-resolver-2.0.26) · [Resolver 2.0.27](https://github.com/apache/maven-resolver/releases/tag/maven-resolver-2.0.27)

## Bootstrap artifact correspondence

Each verified archive has 99 entries and 51 JARs. The archive inspection passed duplicate, case-collision, path, symlink, executable and CRC checks. All three Unix launchers, both Windows launchers and `m2.conf` match their immutable source after the assembly's explicit LF or CRLF conversion. Shared configuration and launcher contents are byte-identical across releases. The license manifest reflects the bundled artifact changes. Class loading identifies Plexus Classworlds from `boot/` and Maven CLI from the corresponding Embedder JAR in `lib/`. `m2.conf` loads the remaining distribution libraries into Maven's core realm. A cold Unix wrapper run with an incorrect checksum rejected the ZIP before extraction.

Maven's class-loading traces place `ApacheTransporter` in the bundled Resolver transport JAR, moving from 2.0.25 to 2.0.27. Maven's core realm loaded `LogFactory` from `jcl-over-slf4j-2.0.20.jar` at baseline and from `commons-logging-1.4.0.jar` on 3.10.3. Both runs loaded Guava classes from the byte-identical `guava-33.8.0-jre.jar`.

The compile and runtime resolution of each published distribution POM gives exactly one byte match for every JAR in its ZIP. Independent downloads reproduced all 78 distinct Maven Central JARs across both releases. AOP Alliance, ASM, Guice with classifier `classes`, Javax Inject and JSpecify lack embedded Maven coordinates. Their identities come from the resolved artifacts and byte matching. The two inventory contracts record each exact member path, coordinate, authority and SHA-256. [3.10.1 member inventory](https://github.com/Patrick1986Git/enterprise-shop/blob/d6467814eb83372003245c6d43aaa579182be978/.github/security/build-tool-inventory.json) · [3.10.3 member inventory](../../.github/security/build-tool-inventory.json)

| Maven bootstrap artifacts | 3.10.1 distribution | 3.10.3 distribution |
| --- | --- | --- |
| `org.apache.maven` JARs: `maven-artifact`, `maven-builder-support`, `maven-compat`, `maven-core`, `maven-embedder`, `maven-jline`, `maven-model`, `maven-model-builder`, `maven-plugin-api`, `maven-repository-metadata`, `maven-resolver-provider`, `maven-settings`, `maven-settings-builder`, `maven-slf4j-provider` | 3.10.1 | 3.10.3 |
| `org.apache.maven.resolver` JARs: `maven-resolver-api`, `maven-resolver-connector-basic`, `maven-resolver-impl`, `maven-resolver-named-locks`, `maven-resolver-spi`, `maven-resolver-transport-apache`, `maven-resolver-transport-file`, `maven-resolver-transport-wagon`, `maven-resolver-util` | 2.0.25 | 2.0.27 |
| `org.codehaus.plexus:plexus-classworlds` | 2.12.1 | 2.12.2 |
| `org.codehaus.plexus:plexus-interpolation` | 1.30.0 | 1.30.1 |
| `org.codehaus.plexus:plexus-utils` | 3.6.2 | 3.7.0 |
| `commons-logging:commons-logging` | Absent | 1.4.0 |
| `org.slf4j:jcl-over-slf4j` | 2.0.20 | Removed |

The 26 upgrades, addition and removal leave 24 byte-identical JARs and 51 total. Maven's aggregate `org.apache.maven:apache-maven:pom::3.10.3` identity is tracked separately for advisories.

## Execution and application comparison

Clean `verify` and the observed `dependency:go-offline` command reproduced the complete 262-component inventory on both versions. All 28 removed and 28 added identities belong to the distribution, including the aggregate POM. There are 209 execution-scoped and 53 resolved-only identities on each side. The retained identities have identical ownership. Configured plugin resolution, filtered and executed realms, compiler processors, providers, booters and agents match. The Spring Boot Maven Plugin 4.2.0 resolves and executes with Jackson Core and Databind 3.3.0 and Jackson Annotations 2.23. The application Jackson BOMs are 2.21.9 and 3.1.9.

Both local builds passed 1,230 unit tests and 390 PostgreSQL integration tests with the reviewed Ryuk image and verified post-JVM cleanup. The candidate's three Maven snapshot inputs match the protected artifact byte for byte, covering all 191 identities and 401 relationships. All 119 nested application JARs and their classpath index are byte-identical across the two clean builds. The 37 generated Java sources are identical after normalizing the timestamps in 12 MapStruct `@Generated` annotations. Both JaCoCo reports recorded 4,315 covered and 336 missed lines, and 1,265 covered and 205 missed branches. [Protected dependency snapshot](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/48961621572/artifacts/16611117284)

## Advisory applicability

On 2026-12-12, all 52 GitHub reviewed package-advisory acquisitions succeeded for the 51 bundled artifacts and Maven aggregate POM. The full responses contained 19 matching version ranges. None of the HIGH or CRITICAL ranges includes the verified versions. Guava 33.8.0-jre remains beyond the CNA's 33.7.2 fix. Plexus Utils 3.7.0 is beyond the affected 3.x range ending before 3.6.1 and outside the affected 4.x range. The complete execution-aware Trivy policy also evaluates plugins and the rest of the build graph. [Guava CNA record](https://github.com/CVEProject/cvelistV5/blob/main/cves/2026/102xxx/CVE-2026-102554.json) · [Plexus advisory](https://github.com/advisories/GHSA-6fmv-xxpf-w3cw)

## Docker ZIP acquisition

The #539 Docker run failed fetching the exact Maven 3.10.1 ZIP with `wget` in the first builder `dependency:go-offline` command, then passed on a targeted retry. The #538 restore and container-security jobs recorded the same pre-start failure. On a cold builder mount the Unix wrapper performs the ZIP transfer before Maven or Resolver starts. The retained failure line gives no HTTP status or TLS detail. Resolver transport changes affect transfers after startup. [#539 failure](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/48956542807/job/150575775391) · [#539 retry](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/48956542807/job/150584700590) · [#538 restore](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/48938348048/job/150517064272) · [#538 container security](https://github.com/Patrick1986Git/enterprise-shop/actions/runs/48938348048/job/150520910936)

The two Docker builder commands share a BuildKit cache mount at `/root/.m2` within their builder. The hosted jobs run on separate Ubuntu runners. Where Maven caching is enabled, Setup Java uses separate runner cache keys for the dependency repository and the wrapper distribution. The wrapper key includes the wrapper properties. That runner cache is outside the Docker builder mount. [Pinned Setup Java cache implementation](https://github.com/actions/setup-java/blob/d1374f8ac74474200d16ef8ecee22c7ae7a51880/src/cache.ts)

In a separate resilience task, reproduce a cold builder-cache miss and capture the download exit code and sanitized HTTP status, DNS, timeout or TLS diagnosis. Qualify narrowly bounded retries for demonstrated transient transfer failures against the same HTTPS URL. Keep SHA-256 verification before extraction or execution and fail closed on digest mismatch, partial content and persistent transfer errors.
