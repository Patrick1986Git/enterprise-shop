package com.company.shop.module.order.outbox;

import java.time.Duration;
import java.time.Instant;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "app.outbox.processing")
public class OutboxProcessingProperties {

    private static final String FIXED_DELAY = "app.outbox.processing.fixed-delay";
    private static final String RETRY_DELAY = "app.outbox.processing.retry-delay";
    private static final Duration MAX_SCHEDULING_DELAY = Duration.ofNanos(Long.MAX_VALUE);
    // pgJDBC rounds to microseconds before PostgreSQL checks the finite timestamptz range.
    private static final Instant FIRST_POSTGRES_TIMESTAMP = Instant.parse("-4713-11-24T00:00:00Z");
    private static final Instant LAST_ROUNDABLE_TIMESTAMP = Instant.parse("+294276-12-31T23:59:59.999999499Z");
    private static final Duration MIN_RETRY_DELAY = Duration.ofNanos(500);
    private static final Duration MAX_RETRY_DELAY = Duration.between(FIRST_POSTGRES_TIMESTAMP, LAST_ROUNDABLE_TIMESTAMP);

    private boolean enabled = false;
    private int batchSize = 25;
    private Duration fixedDelay = Duration.ofSeconds(10);
    private Duration retryDelay = Duration.ofMinutes(1);
    private int maxAttempts = 3;

    public boolean enabled() {
        return enabled;
    }

    public int batchSize() {
        return batchSize;
    }

    public Duration fixedDelay() {
        return fixedDelay;
    }

    public Duration retryDelay() {
        return retryDelay;
    }

    public int maxAttempts() {
        return maxAttempts;
    }

    public void setEnabled(boolean enabled) {
        this.enabled = enabled;
    }

    public void setBatchSize(int batchSize) {
        if (batchSize < 1) {
            throw new IllegalArgumentException("batchSize must be positive");
        }
        this.batchSize = batchSize;
    }

    public void setFixedDelay(Duration fixedDelay) {
        requirePositive(fixedDelay, FIXED_DELAY);
        if (fixedDelay.compareTo(MAX_SCHEDULING_DELAY) > 0) {
            throw new IllegalArgumentException(FIXED_DELAY + " must fit in a signed 64-bit delay in nanoseconds");
        }
        this.fixedDelay = fixedDelay;
    }

    public void setRetryDelay(Duration retryDelay) {
        requirePositive(retryDelay, RETRY_DELAY);
        if (retryDelay.compareTo(MIN_RETRY_DELAY) < 0) {
            throw new IllegalArgumentException(RETRY_DELAY
                    + " must be at least 500 nanoseconds to advance a PostgreSQL timestamp by one microsecond");
        }
        if (retryDelay.compareTo(MAX_RETRY_DELAY) > 0) {
            throw new IllegalArgumentException(RETRY_DELAY + " exceeds the finite PostgreSQL timestamp span");
        }
        this.retryDelay = retryDelay;
    }

    public void setMaxAttempts(int maxAttempts) {
        if (maxAttempts < 1) {
            throw new IllegalArgumentException("maxAttempts must be positive");
        }
        this.maxAttempts = maxAttempts;
    }

    Instant nextAttemptAt(Instant databaseTime) {
        Instant deadline = databaseTime.plus(retryDelay);
        if (deadline.isAfter(LAST_ROUNDABLE_TIMESTAMP)) {
            throw new IllegalStateException(RETRY_DELAY + " would exceed the finite PostgreSQL timestamp range "
                    + "when added to the current database time");
        }
        return deadline;
    }

    private static void requirePositive(Duration value, String property) {
        if (value == null || value.isZero() || value.isNegative()) {
            throw new IllegalArgumentException(property + " must be positive");
        }
    }
}
