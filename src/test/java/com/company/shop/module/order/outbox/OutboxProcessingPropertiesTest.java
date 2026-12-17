package com.company.shop.module.order.outbox;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Duration;
import java.time.Instant;

import org.junit.jupiter.api.Test;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.context.annotation.Configuration;

class OutboxProcessingPropertiesTest {

    private static final String FIXED_DELAY = "app.outbox.processing.fixed-delay";
    private static final String RETRY_DELAY = "app.outbox.processing.retry-delay";
    private static final Duration MAX_TIMESTAMP_DELAY = Duration.between(
            Instant.parse("-4713-11-24T00:00:00Z"), Instant.parse("+294276-12-31T23:59:59.999999499Z"));

    private final ApplicationContextRunner contextRunner = new ApplicationContextRunner()
            .withUserConfiguration(TestConfiguration.class);

    @Test
    void binding_shouldUseSafeDefaults() {
        contextRunner.run(context -> {
            OutboxProcessingProperties properties = context.getBean(OutboxProcessingProperties.class);

            assertThat(properties.enabled()).isFalse();
            assertThat(properties.batchSize()).isEqualTo(25);
            assertThat(properties.fixedDelay()).isEqualTo(Duration.ofSeconds(10));
            assertThat(properties.retryDelay()).isEqualTo(Duration.ofMinutes(1));
            assertThat(properties.maxAttempts()).isEqualTo(3);
        });
    }

    @Test
    void binding_shouldApplyConfiguredValues() {
        contextRunner
                .withPropertyValues(
                        "app.outbox.processing.enabled=true",
                        "app.outbox.processing.batch-size=9",
                        "app.outbox.processing.fixed-delay=PT5S",
                        "app.outbox.processing.retry-delay=PT30S",
                        "app.outbox.processing.max-attempts=5")
                .run(context -> {
                    OutboxProcessingProperties properties = context.getBean(OutboxProcessingProperties.class);

                    assertThat(properties.enabled()).isTrue();
                    assertThat(properties.batchSize()).isEqualTo(9);
                    assertThat(properties.fixedDelay()).isEqualTo(Duration.ofSeconds(5));
                    assertThat(properties.retryDelay()).isEqualTo(Duration.ofSeconds(30));
                    assertThat(properties.maxAttempts()).isEqualTo(5);
                });
    }

    @Test
    void binding_shouldFailClosedForNonPositiveBatchSize() {
        assertInvalid("app.outbox.processing.batch-size=0");
        assertInvalid("app.outbox.processing.batch-size=-1");
    }

    @Test
    void binding_shouldFailClosedForNonPositiveFixedDelay() {
        assertInvalidDuration(FIXED_DELAY, "PT0S", "must be positive");
        assertInvalidDuration(FIXED_DELAY, "-PT1S", "must be positive");
    }

    @Test
    void binding_shouldRejectFixedDelayBeyondSchedulerNanosecondRange() {
        assertInvalidDuration(FIXED_DELAY, "PT2562047H47M16.854775808S",
                "must fit in a signed 64-bit delay in nanoseconds");
    }

    @Test
    void binding_shouldFailClosedForNonPositiveRetryDelay() {
        assertInvalidDuration(RETRY_DELAY, "PT0S", "must be positive");
        assertInvalidDuration(RETRY_DELAY, "-PT1S", "must be positive");
    }

    @Test
    void binding_shouldPreserveRepresentableRetryDelays() {
        contextRunner.withPropertyValues(RETRY_DELAY + "=500ns").run(context -> {
            assertThat(context.getBean(OutboxProcessingProperties.class).retryDelay())
                    .isEqualTo(Duration.ofNanos(500));
        });
        contextRunner.withPropertyValues(RETRY_DELAY + "=" + MAX_TIMESTAMP_DELAY).run(context -> {
            assertThat(context.getBean(OutboxProcessingProperties.class).retryDelay())
                    .isEqualTo(MAX_TIMESTAMP_DELAY);
        });
    }

    @Test
    void binding_shouldRejectRetryDelayThatRoundsToZero() {
        assertInvalidDuration(RETRY_DELAY, "499ns",
                "must be at least 500 nanoseconds to advance a PostgreSQL timestamp by one microsecond");
    }

    @Test
    void binding_shouldRejectRetryDelayBeyondFiniteTimestampSpan() {
        assertInvalidDuration(RETRY_DELAY, MAX_TIMESTAMP_DELAY.plusNanos(1).toString(),
                "exceeds the finite PostgreSQL timestamp span");
    }

    @Test
    void binding_shouldFailClosedForNonPositiveMaxAttempts() {
        assertInvalid("app.outbox.processing.max-attempts=0");
        assertInvalid("app.outbox.processing.max-attempts=-1");
    }

    private void assertInvalid(String propertyValue) {
        contextRunner.withPropertyValues(propertyValue)
                .run(context -> assertThat(context).hasFailed());
    }

    private void assertInvalidDuration(String property, String value, String reason) {
        contextRunner.withPropertyValues(property + "=" + value).run(context -> {
            assertThat(context).hasFailed();
            assertThat(context.getStartupFailure()).rootCause()
                    .isInstanceOf(IllegalArgumentException.class)
                    .hasMessage(property + " " + reason);
        });
    }

    @Configuration
    @EnableConfigurationProperties(OutboxProcessingProperties.class)
    static class TestConfiguration {
    }
}
