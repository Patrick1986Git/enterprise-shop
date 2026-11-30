package com.company.shop.config;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.when;
import static com.company.shop.security.SecurityConstants.ROLE_ADMIN;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.Set;
import java.util.concurrent.atomic.AtomicReference;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.data.jpa.mapping.JpaMetamodelMappingContext;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;

import com.company.shop.module.cart.service.CartService;
import com.company.shop.module.category.service.CategoryService;
import com.company.shop.module.notification.delivery.NotificationDeliveryProcessor;
import com.company.shop.module.notification.delivery.NotificationDeliveryMetrics;
import com.company.shop.module.notification.delivery.NotificationDeliveryTransactionalWorker;
import com.company.shop.module.notification.outbox.OrderPlacedNotificationHandler;
import com.company.shop.module.notification.service.NotificationAdminActionLogQueryService;
import com.company.shop.module.notification.service.NotificationAdminCommandService;
import com.company.shop.module.notification.service.NotificationQueryService;
import com.company.shop.module.notification.service.NotificationService;
import com.company.shop.module.order.expiration.LegacyReservationService;
import com.company.shop.module.order.expiration.ReservationExpirationClaimService;
import com.company.shop.module.order.expiration.ReservationExpirationMetrics;
import com.company.shop.module.order.expiration.ReservationExpirationPoller;
import com.company.shop.module.order.expiration.ReservationExpirationProcessor;
import com.company.shop.module.order.expiration.ReservationExpirationAdminActionLogQueryService;
import com.company.shop.module.order.expiration.ReservationExpirationRecoveryService;
import com.company.shop.module.order.expiration.ReservationExpirationWorkQueryService;
import com.company.shop.module.order.outbox.OutboxEventAdminActionLogQueryService;
import com.company.shop.module.order.outbox.OutboxEventAdminCommandService;
import com.company.shop.module.order.outbox.OutboxEventFailureRecorder;
import com.company.shop.module.order.outbox.OutboxEventProcessor;
import com.company.shop.module.order.outbox.OutboxEventMetrics;
import com.company.shop.module.order.outbox.OutboxEventQueryService;
import com.company.shop.module.order.outbox.OrderOutboxEventRecorder;
import com.company.shop.module.order.outbox.OutboxEventTransactionalWorker;
import com.company.shop.module.order.service.OrderService;
import com.company.shop.module.order.service.PaymentService;
import com.company.shop.module.order.service.PaymentInitializationTransactionService;
import com.company.shop.module.order.service.PaymentTerminalTransitionService;
import com.company.shop.module.order.service.StripeWebhookEventRegistrar;
import com.company.shop.module.order.service.StripeWebhookProcessor;
import com.company.shop.module.order.service.StripePaymentConflictQueryService;
import com.company.shop.module.order.service.StripePaymentConflictRecorder;
import com.company.shop.module.order.service.checkout.OrderCheckoutProcessor;
import com.company.shop.module.order.service.query.OrderQueryProcessor;
import com.company.shop.module.product.api.internal.ProductCatalogFacade;
import com.company.shop.module.product.service.ProductReviewService;
import com.company.shop.module.product.service.ProductService;
import com.company.shop.module.system.service.ApplicationStatusService;
import com.company.shop.module.user.repository.RoleRepository;
import com.company.shop.module.user.service.UserService;
import com.company.shop.security.AuthService;
import com.company.shop.security.CredentialVersionUserDetails;
import com.company.shop.config.ProductionDatabaseOwnershipValidator;
import com.company.shop.security.UserDetailsServiceImpl;
import com.company.shop.security.UserRolesStartupValidator;
import com.company.shop.security.jwt.JwtTokenProvider;

@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {
                "spring.autoconfigure.exclude="
                        + "org.springframework.boot.jdbc.autoconfigure.DataSourceAutoConfiguration,"
                        + "org.springframework.boot.hibernate.autoconfigure.HibernateJpaAutoConfiguration,"
                        + "org.springframework.boot.flyway.autoconfigure.FlywayAutoConfiguration",
                "management.endpoint.health.validate-group-membership=false",
                "spring.datasource.url=jdbc:postgresql://localhost:5432/test",
                "spring.datasource.username=test",
                "spring.datasource.password=test",
                "spring.datasource.hikari.maximum-pool-size=4",
                "spring.datasource.hikari.minimum-idle=0",
                "spring.datasource.hikari.connection-timeout=1000",
                "spring.datasource.hikari.data-source-properties.socketTimeout=30",
                "spring.flyway.url=jdbc:postgresql://localhost:5432/test",
                "spring.flyway.user=migration",
                "spring.flyway.password=test",
                "security.jwt.key-id=test-current",
                "security.jwt.secret=dGVzdC1vbmx5LTMyLWJ5dGUtand0LXNlY3JldC1rZXkh",
                "stripe.api-key=sk_test_placeholder",
                "stripe.webhook-secret=whsec_placeholder",
                "stripe.public-key=pk_test_placeholder",
                "stripe.network.connect-timeout=PT1S",
                "stripe.network.read-timeout=PT2S",
                "stripe.network.max-network-retries=0",
                "server.tomcat.threads.max=8",
                "server.tomcat.max-connections=32",
                "server.tomcat.accept-count=8",
                "server.tomcat.connection-timeout=5s"
        })
@ActiveProfiles("prod")
@MockitoBean(types = {
        ProductionDatabaseOwnershipValidator.class, ProductionDatabaseWaitPolicyValidator.class,
        AuthService.class, ApplicationStatusService.class,
        ProductService.class,
        ProductCatalogFacade.class, ProductReviewService.class, CartService.class, UserService.class,
        NotificationService.class, NotificationQueryService.class, NotificationAdminCommandService.class,
        NotificationAdminActionLogQueryService.class, OrderPlacedNotificationHandler.class,
        NotificationDeliveryProcessor.class, NotificationDeliveryTransactionalWorker.class,
        NotificationDeliveryMetrics.class, OrderService.class,
        ReservationExpirationClaimService.class, ReservationExpirationMetrics.class, ReservationExpirationPoller.class,
        ReservationExpirationProcessor.class, ReservationExpirationRecoveryService.class,
        ReservationExpirationWorkQueryService.class,
        ReservationExpirationAdminActionLogQueryService.class, LegacyReservationService.class,
        OrderCheckoutProcessor.class, OrderQueryProcessor.class, OrderOutboxEventRecorder.class,
        OutboxEventProcessor.class, OutboxEventTransactionalWorker.class, OutboxEventFailureRecorder.class,
        OutboxEventMetrics.class,
        OutboxEventQueryService.class, OutboxEventAdminCommandService.class,
        OutboxEventAdminActionLogQueryService.class, PaymentService.class,
        PaymentInitializationTransactionService.class, PaymentTerminalTransitionService.class,
        StripeWebhookEventRegistrar.class, StripeWebhookProcessor.class,
        StripePaymentConflictQueryService.class, StripePaymentConflictRecorder.class,
        com.company.shop.module.order.service.StripePaymentConflictDispositionCommandService.class,
        com.company.shop.module.order.service.StripePaymentConflictDispositionQueryService.class,
        UserRolesStartupValidator.class
})
@MockitoBean(name = "jpaMappingContext", types = JpaMetamodelMappingContext.class)
class ProductionOpenApiExposureHttpTest {

    @LocalServerPort
    private int port;

    @MockitoBean
    private JwtTokenProvider jwtTokenProvider;

    @MockitoBean
    private CategoryService categoryService;

    @MockitoBean
    private RoleRepository roleRepository;

    @MockitoBean
    private UserDetailsServiceImpl userDetailsService;

    @BeforeEach
    void setUp() {
        when(jwtTokenProvider.validate(anyString())).thenReturn(false);
        when(roleRepository.existsByName(anyString())).thenReturn(true);
    }

    @Test
    void productionDocumentation_shouldBeUnavailableToAnonymousAndAdminCallers() throws Exception {
        when(jwtTokenProvider.validate("admin-token")).thenReturn(true);
        when(jwtTokenProvider.getUsername("admin-token")).thenReturn("admin@example.com");
        when(jwtTokenProvider.getCredentialVersion("admin-token")).thenReturn(0L);
        when(userDetailsService.loadUserByUsername("admin@example.com"))
                .thenReturn(new CredentialVersionUserDetails(
                        "admin@example.com", "password", true, true,
                        Set.of(new SimpleGrantedAuthority(ROLE_ADMIN)),
                        0));

        for (String endpoint : new String[] { "/swagger-ui.html", "/api-docs.yaml", "/api-docs.yaml/public-api" }) {
            assertThat(get(endpoint).statusCode()).as("anonymous GET %s", endpoint).isEqualTo(403);
            assertThat(get(endpoint, "admin-token").statusCode()).as("admin GET %s", endpoint).isEqualTo(404);
        }

        for (String endpoint : new String[] {
                "/swagger-ui/index.html",
                "/swagger-ui/swagger-initializer.js",
                "/api-docs",
                "/api-docs/",
                "/api-docs/all-api",
                "/api-docs/public-api",
                "/api-docs/customer-api",
                "/api-docs/admin-api",
                "/api-docs/webhooks-api",
                "/api-docs/system-api",
                "/v3/api-docs",
                "/v3/api-docs/admin-api"
        }) {
            assertThat(get(endpoint).statusCode()).as("anonymous GET %s", endpoint).isEqualTo(404);
            assertThat(get(endpoint, "admin-token").statusCode()).as("admin GET %s", endpoint).isEqualTo(404);
        }
    }

    @Test
    void productionLogin_shouldRejectYamlAndValidateJson() throws Exception {
        URI loginUri = URI.create("http://127.0.0.1:" + port + "/api/v1/auth/login");
        try (var client = HttpClient.newHttpClient()) {
            for (String mediaType : new String[] { "application/yaml", "application/x-yaml", "text/yaml" }) {
                var yaml = HttpRequest.newBuilder(loginUri)
                        .header("Content-Type", mediaType)
                        .POST(HttpRequest.BodyPublishers.ofString("email: sample@example.invalid\n"))
                        .build();
                assertThat(client.send(yaml, HttpResponse.BodyHandlers.discarding()).statusCode())
                        .as("login with %s", mediaType)
                        .isEqualTo(415);
            }

            var json = HttpRequest.newBuilder(loginUri)
                    .header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString("{\"email\":\"sample@example.invalid\"}"))
                    .build();
            assertThat(client.send(json, HttpResponse.BodyHandlers.discarding()).statusCode()).isEqualTo(400);
        }
    }

    @Test
    void productionSecurityBoundaries_shouldRemainUnchanged() throws Exception {
        assertThat(get("/api/v1").statusCode()).isEqualTo(200);
        assertThat(get("/api/v1/me").statusCode()).isEqualTo(403);
        assertThat(get("/api/v1/admin/notifications").statusCode()).isEqualTo(403);
        assertThat(get("/actuator/health").statusCode()).isEqualTo(200);
        assertThat(get("/actuator/info").statusCode()).isEqualTo(403);
        assertThat(get("/actuator/metrics").statusCode()).isEqualTo(403);
        assertThat(get("/actuator/prometheus").statusCode()).isEqualTo(403);
    }

    @Test
    void productionRequest_shouldKeepDirectConnectionMetadataWhenForwardingHeadersArePresent() throws Exception {
        AtomicReference<RequestOrigin> origin = new AtomicReference<>();
        when(categoryService.findBySlug("forwarding-check")).thenAnswer(invocation -> {
            var attributes = (ServletRequestAttributes) RequestContextHolder.currentRequestAttributes();
            var request = attributes.getRequest();
            origin.set(new RequestOrigin(request.getRemoteAddr(), request.getScheme(), request.isSecure(),
                    request.getServerName(), request.getServerPort()));
            return null;
        });

        var request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port
                        + "/api/v1/categories/slug/forwarding-check"))
                .header("Forwarded", "for=192.0.2.10;proto=https;host=example.invalid")
                .header("X-Forwarded-For", "192.0.2.11")
                .header("X-Real-IP", "192.0.2.12")
                .header("X-Forwarded-Proto", "https")
                .header("X-Forwarded-Host", "example.invalid")
                .header("X-Forwarded-Port", "443")
                .GET()
                .build();

        try (var client = HttpClient.newHttpClient()) {
            assertThat(client.send(request, HttpResponse.BodyHandlers.discarding()).statusCode()).isEqualTo(200);
        }
        assertThat(origin.get()).isEqualTo(new RequestOrigin("127.0.0.1", "http", false, "127.0.0.1", port));
    }

    private record RequestOrigin(String peerAddress, String scheme, boolean secure, String host, int port) {}

    private HttpResponse<String> get(String path) throws Exception {
        return get(path, null);
    }

    private HttpResponse<String> get(String path, String token) throws Exception {
        HttpRequest.Builder request = HttpRequest.newBuilder(URI.create("http://localhost:" + port + path)).GET();
        if (token != null) {
            request.header("Authorization", "Bearer " + token);
        }
        return HttpClient.newBuilder().followRedirects(HttpClient.Redirect.NEVER).build().send(
                request.build(), HttpResponse.BodyHandlers.ofString());
    }
}
