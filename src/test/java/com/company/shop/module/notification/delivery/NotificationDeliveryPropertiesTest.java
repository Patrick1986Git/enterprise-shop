package com.company.shop.module.notification.delivery;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatIllegalArgumentException;

import java.time.Duration;
import java.time.Instant;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.context.annotation.Configuration;

class NotificationDeliveryPropertiesTest {

    private final ApplicationContextRunner contextRunner = new ApplicationContextRunner()
            .withUserConfiguration(TestConfiguration.class);

    @Test
    void binding_shouldUseSafeDefaults() {
        contextRunner.run(context -> {
            NotificationDeliveryProperties properties = context.getBean(NotificationDeliveryProperties.class);

            assertThat(properties.enabled()).isFalse();
            assertThat(properties.batchSize()).isEqualTo(25);
            assertThat(properties.fixedDelay()).isEqualTo(Duration.ofSeconds(10));
            assertThat(properties.maxAttempts()).isEqualTo(3);
            assertThat(properties.retryDelay()).isEqualTo(Duration.ofMinutes(1));
            assertThat(properties.claimDuration()).isEqualTo(Duration.ofMinutes(5));
        });
    }

    @Test
    void binding_shouldApplyConfiguredValues() {
        contextRunner
                .withPropertyValues(
                        "app.notification.delivery.enabled=true",
                        "app.notification.delivery.batch-size=9",
                        "app.notification.delivery.fixed-delay=PT5S",
                        "app.notification.delivery.max-attempts=5",
                        "app.notification.delivery.retry-delay=PT30S",
                        "app.notification.delivery.claim-duration=PT2M")
                .run(context -> {
                    NotificationDeliveryProperties properties = context.getBean(NotificationDeliveryProperties.class);

                    assertThat(properties.enabled()).isTrue();
                    assertThat(properties.batchSize()).isEqualTo(9);
                    assertThat(properties.fixedDelay()).isEqualTo(Duration.ofSeconds(5));
                    assertThat(properties.maxAttempts()).isEqualTo(5);
                    assertThat(properties.retryDelay()).isEqualTo(Duration.ofSeconds(30));
                    assertThat(properties.claimDuration()).isEqualTo(Duration.ofMinutes(2));
                });
    }

    @Test
    void setters_shouldRejectInvalidLeaseRetryAndSchedulingValues() {
        var properties = new NotificationDeliveryProperties();

        assertThatIllegalArgumentException().isThrownBy(() -> properties.setBatchSize(0));
        assertThatIllegalArgumentException().isThrownBy(() -> properties.setMaxAttempts(0));
        assertThatIllegalArgumentException().isThrownBy(() -> properties.setFixedDelay(Duration.ZERO));
        assertThatIllegalArgumentException().isThrownBy(() -> properties.setRetryDelay(Duration.ofSeconds(-1)));
        assertThatIllegalArgumentException().isThrownBy(() -> properties.setClaimDuration(null));
    }

    @Test
    void binding_shouldFailClosedForInvalidWorkerValues() {
        contextRunner.withPropertyValues("app.notification.delivery.claim-duration=PT0S")
                .run(context -> assertThat(context).hasFailed());
    }

    @Test
    void binding_shouldPreserveRepresentableValuesWithoutApplyingMailTimeoutLimits() {
        Duration largestFixedDelay = Duration.ofNanos(Long.MAX_VALUE);
        Duration largestTimestampDelay = Duration.between(
                Instant.parse("-4713-11-24T00:00:00Z"), Instant.parse("+294276-12-31T23:59:59.999999499Z"));
        contextRunner.withPropertyValues(
                "app.notification.delivery.fixed-delay=" + largestFixedDelay,
                "app.notification.delivery.retry-delay=PT0.0000005S",
                "app.notification.delivery.claim-duration=" + largestTimestampDelay)
                .run(context -> {
                    var properties = context.getBean(NotificationDeliveryProperties.class);
                    assertThat(properties.fixedDelay()).isEqualTo(largestFixedDelay);
                    assertThat(properties.retryDelay()).isEqualTo(Duration.ofNanos(500));
                    assertThat(properties.claimDuration()).isEqualTo(largestTimestampDelay);
                });
    }

    @ParameterizedTest
    @CsvSource({
            "fixed-delay, PT2562047H47M16.854775808S, nanoseconds",
            "fixed-delay, PT0S, positive",
            "claim-duration, PT0.000000499S, microsecond",
            "retry-delay, PT0.000000499S, microsecond",
            "claim-duration, PT9435184819200S, PostgreSQL",
            "retry-delay, PT9223372036854775807S, PostgreSQL"
    })
    void binding_shouldIdentifyUnsupportedTimingProperty(String property, String value, String diagnostic) {
        String key = "app.notification.delivery." + property;
        contextRunner.withPropertyValues(key + "=" + value).run(context ->
                assertThat(context.getStartupFailure())
                        .hasRootCauseInstanceOf(IllegalArgumentException.class)
                        .rootCause().hasMessageContainingAll(key, diagnostic));
    }

    @Configuration
    @EnableConfigurationProperties(NotificationDeliveryProperties.class)
    static class TestConfiguration {
    }
}
