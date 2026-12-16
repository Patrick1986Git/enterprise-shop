package com.company.shop.module.notification.delivery;

import java.time.Duration;
import java.time.Instant;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "app.notification.delivery")
public class NotificationDeliveryProperties {

    private static final String FIXED_DELAY = "app.notification.delivery.fixed-delay";
    private static final String RETRY_DELAY = "app.notification.delivery.retry-delay";
    private static final String CLAIM_DURATION = "app.notification.delivery.claim-duration";
    private static final Duration MAX_SCHEDULING_DELAY = Duration.ofNanos(Long.MAX_VALUE);
    // PostgreSQL's finite timestamptz range, including the fraction pgJDBC rounds down.
    private static final Instant FIRST_POSTGRES_TIMESTAMP = Instant.parse("-4713-11-24T00:00:00Z");
    private static final Instant LAST_ROUNDABLE_TIMESTAMP = Instant.parse("+294276-12-31T23:59:59.999999499Z");
    private static final Duration MAX_TIMESTAMP_DELAY = Duration.between(
            FIRST_POSTGRES_TIMESTAMP, LAST_ROUNDABLE_TIMESTAMP);
    private static final Duration MIN_TIMESTAMP_DELAY = Duration.ofNanos(500);

    private boolean enabled = false;
    private int batchSize = 25;
    private Duration fixedDelay = Duration.ofSeconds(10);
    private int maxAttempts = 3;
    private Duration retryDelay = Duration.ofMinutes(1);
    private Duration claimDuration = Duration.ofMinutes(5);

    public boolean enabled() {
        return enabled;
    }

    public int batchSize() {
        return batchSize;
    }

    public Duration fixedDelay() {
        return fixedDelay;
    }

    public int maxAttempts() {
        return maxAttempts;
    }

    public Duration retryDelay() {
        return retryDelay;
    }
    public Duration claimDuration() { return claimDuration; }

    public void setEnabled(boolean enabled) {
        this.enabled = enabled;
    }

    public void setBatchSize(int batchSize) {
        if (batchSize < 1) throw new IllegalArgumentException("batchSize must be positive");
        this.batchSize = batchSize;
    }

    public void setFixedDelay(Duration fixedDelay) {
        requirePositive(fixedDelay, FIXED_DELAY);
        if (fixedDelay.compareTo(MAX_SCHEDULING_DELAY) > 0) {
            throw new IllegalArgumentException(FIXED_DELAY + " must fit in a signed 64-bit delay in nanoseconds");
        }
        this.fixedDelay = fixedDelay;
    }

    public void setMaxAttempts(int maxAttempts) {
        if (maxAttempts < 1) throw new IllegalArgumentException("maxAttempts must be positive");
        this.maxAttempts = maxAttempts;
    }

    public void setRetryDelay(Duration retryDelay) {
        this.retryDelay = requireTimestampDelay(retryDelay, RETRY_DELAY);
    }

    public void setClaimDuration(Duration claimDuration) {
        this.claimDuration = requireTimestampDelay(claimDuration, CLAIM_DURATION);
    }

    Instant claimExpiresAt(Instant databaseTime) {
        return deadline(databaseTime, claimDuration, CLAIM_DURATION);
    }

    Instant nextAttemptAt(Instant databaseTime) {
        return deadline(databaseTime, retryDelay, RETRY_DELAY);
    }

    private static Duration requireTimestampDelay(Duration value, String property) {
        requirePositive(value, property);
        if (value.compareTo(MIN_TIMESTAMP_DELAY) < 0) {
            throw new IllegalArgumentException(property
                    + " must be at least 500 nanoseconds to advance a PostgreSQL timestamp by one microsecond");
        }
        if (value.compareTo(MAX_TIMESTAMP_DELAY) > 0) {
            throw new IllegalArgumentException(property + " exceeds the finite PostgreSQL timestamp span");
        }
        return value;
    }

    private static void requirePositive(Duration value, String property) {
        if (value == null || value.isZero() || value.isNegative()) {
            throw new IllegalArgumentException(property + " must be positive");
        }
    }

    private static Instant deadline(Instant databaseTime, Duration delay, String property) {
        Instant deadline = databaseTime.plus(delay);
        if (deadline.isAfter(LAST_ROUNDABLE_TIMESTAMP)) {
            throw new IllegalStateException(property + " would exceed the finite PostgreSQL timestamp range "
                    + "when added to the current database time");
        }
        return deadline;
    }
}
