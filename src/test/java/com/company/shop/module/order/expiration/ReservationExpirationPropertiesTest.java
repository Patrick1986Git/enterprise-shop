package com.company.shop.module.order.expiration;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatIllegalArgumentException;

import java.time.Duration;
import java.time.Instant;
import java.util.function.Consumer;
import java.util.stream.Stream;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.MethodSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.context.annotation.Configuration;

class ReservationExpirationPropertiesTest {
    private static final String PREFIX = "app.order.reservation-expiration.";
    private static final Duration MAX_TIMESTAMP_DELAY = Duration.between(
            Instant.parse("-4713-11-24T00:00:00Z"), Instant.parse("+294276-12-31T23:59:59.999999499Z"));

    private final ApplicationContextRunner contextRunner = new ApplicationContextRunner()
            .withUserConfiguration(BindingConfiguration.class);

    @Test
    void defaults_shouldMatchApprovedReservationAndWorkerPolicy() {
        var properties = new ReservationExpirationProperties();

        assertThat(properties.duration()).isEqualTo(Duration.ofMinutes(30));
        assertThat(properties.fixedDelay()).isEqualTo(Duration.ofSeconds(10));
        assertThat(properties.retryDelay()).isEqualTo(Duration.ofMinutes(1));
        assertThat(properties.claimLease()).isEqualTo(Duration.ofMinutes(5));
        assertThat(properties.batchSize()).isEqualTo(25);
        assertThat(properties.maxAttempts()).isEqualTo(10);
    }

    @ParameterizedTest(name = "{0} accepts a positive duration")
    @MethodSource("durationSetters")
    void durationSetter_shouldAcceptPositiveDuration(String name,
            Consumer<ReservationExpirationProperties> setter) {
        var properties = new ReservationExpirationProperties();

        setter.accept(properties);

        assertThat(durationValue(properties, name)).isEqualTo(Duration.ofSeconds(1));
    }

    @ParameterizedTest(name = "{0} rejects {1}")
    @MethodSource("invalidDurations")
    void durationSetter_shouldRejectNonPositiveOrMissingDuration(String name, Duration value,
            Consumer<ReservationExpirationProperties> setter) {
        var properties = new ReservationExpirationProperties();

        assertThatIllegalArgumentException()
                .isThrownBy(() -> setter.accept(properties))
                .withMessage(PREFIX + name + " must be positive");
    }

    @Test
    void batchSize_shouldAcceptPositiveValueAndRejectNonPositiveValues() {
        var properties = new ReservationExpirationProperties();

        properties.setBatchSize(1);
        assertThat(properties.batchSize()).isEqualTo(1);
        assertThatIllegalArgumentException().isThrownBy(() -> properties.setBatchSize(0));
        assertThatIllegalArgumentException().isThrownBy(() -> properties.setBatchSize(-1));
    }

    @Test
    void maxAttempts_shouldAcceptPositiveValueAndRejectNonPositiveValues() {
        var properties = new ReservationExpirationProperties();

        properties.setMaxAttempts(1);
        assertThat(properties.maxAttempts()).isEqualTo(1);
        assertThatIllegalArgumentException().isThrownBy(() -> properties.setMaxAttempts(0));
        assertThatIllegalArgumentException().isThrownBy(() -> properties.setMaxAttempts(-1));
    }

    @Test
    void binding_shouldUseMillisecondsForBareNumbersAndPreserveSchedulerLimits() {
        contextRunner.withPropertyValues(PREFIX + "duration=30", PREFIX + "fixed-delay=1ns",
                PREFIX + "retry-delay=60", PREFIX + "claim-lease=5").run(context -> {
                    var properties = context.getBean(ReservationExpirationProperties.class);
                    assertThat(properties.duration()).isEqualTo(Duration.ofMillis(30));
                    assertThat(properties.fixedDelay()).isEqualTo(Duration.ofNanos(1));
                    assertThat(properties.retryDelay()).isEqualTo(Duration.ofMillis(60));
                    assertThat(properties.claimLease()).isEqualTo(Duration.ofMillis(5));
                });
        contextRunner.withPropertyValues(PREFIX + "fixed-delay=" + Duration.ofNanos(Long.MAX_VALUE))
                .run(context -> assertThat(context.getBean(ReservationExpirationProperties.class).fixedDelay())
                        .isEqualTo(Duration.ofNanos(Long.MAX_VALUE)));
    }

    @ParameterizedTest
    @CsvSource({"fixed-delay,PT2562047H47M16.854775808S", "fixed-delay,not-a-duration",
            "duration,499ns", "claim-lease,499ns", "retry-delay,499ns"})
    void binding_shouldRejectUnsupportedDurations(String property, String value) {
        contextRunner.withPropertyValues(PREFIX + property + "=" + value)
                .run(context -> assertThat(context).hasFailed());
    }

    @ParameterizedTest
    @ValueSource(strings = {"duration", "claim-lease", "retry-delay"})
    void binding_shouldRejectDurationsBeyondTheFiniteTimestampSpan(String property) {
        contextRunner.withPropertyValues(PREFIX + property + "=" + MAX_TIMESTAMP_DELAY.plusNanos(1))
                .run(context -> assertThat(context).hasFailed());
    }

    @Test
    void binding_shouldPreserveDelaysAtPostgresRepresentationBoundaries() {
        contextRunner.withPropertyValues(PREFIX + "duration=500ns", PREFIX + "claim-lease=500ns",
                PREFIX + "retry-delay=" + MAX_TIMESTAMP_DELAY).run(context -> {
                    var properties = context.getBean(ReservationExpirationProperties.class);
                    assertThat(properties.duration()).isEqualTo(Duration.ofNanos(500));
                    assertThat(properties.claimLease()).isEqualTo(Duration.ofNanos(500));
                    assertThat(properties.retryDelay()).isEqualTo(MAX_TIMESTAMP_DELAY);
                });
    }

    private static Stream<Arguments> durationSetters() {
        return Stream.of(
                Arguments.of("duration", setter("duration", Duration.ofSeconds(1))),
                Arguments.of("fixed-delay", setter("fixed-delay", Duration.ofSeconds(1))),
                Arguments.of("retry-delay", setter("retry-delay", Duration.ofSeconds(1))),
                Arguments.of("claim-lease", setter("claim-lease", Duration.ofSeconds(1))));
    }

    private static Stream<Arguments> invalidDurations() {
        return Stream.of("duration", "fixed-delay", "retry-delay", "claim-lease")
                .flatMap(name -> Stream.of(null, Duration.ZERO, Duration.ofSeconds(-1))
                        .map(value -> Arguments.of(name, value, setter(name, value))));
    }

    private static Consumer<ReservationExpirationProperties> setter(String name, Duration value) {
        return properties -> {
            switch (name) {
                case "duration" -> properties.setDuration(value);
                case "fixed-delay" -> properties.setFixedDelay(value);
                case "retry-delay" -> properties.setRetryDelay(value);
                case "claim-lease" -> properties.setClaimLease(value);
                default -> throw new IllegalArgumentException("Unknown duration property: " + name);
            }
        };
    }

    private static Duration durationValue(ReservationExpirationProperties properties, String name) {
        return switch (name) {
            case "duration" -> properties.duration();
            case "fixed-delay" -> properties.fixedDelay();
            case "retry-delay" -> properties.retryDelay();
            case "claim-lease" -> properties.claimLease();
            default -> throw new IllegalArgumentException("Unknown duration property: " + name);
        };
    }

    @Configuration(proxyBeanMethods = false)
    @EnableConfigurationProperties(ReservationExpirationProperties.class)
    static class BindingConfiguration {}
}
