package com.company.shop.module.order.expiration;

import java.time.Duration;
import java.time.Instant;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "app.order.reservation-expiration")
public class ReservationExpirationProperties {
    private static final String PROPERTY_PREFIX = "app.order.reservation-expiration.";
    private static final String DURATION = PROPERTY_PREFIX + "duration";
    private static final String FIXED_DELAY = PROPERTY_PREFIX + "fixed-delay";
    private static final String RETRY_DELAY = PROPERTY_PREFIX + "retry-delay";
    private static final String CLAIM_LEASE = PROPERTY_PREFIX + "claim-lease";
    private static final Duration MAX_SCHEDULING_DELAY = Duration.ofNanos(Long.MAX_VALUE);
    // pgJDBC rounds to microseconds before PostgreSQL checks the finite timestamptz range.
    private static final Instant FIRST_POSTGRES_TIMESTAMP = Instant.parse("-4713-11-24T00:00:00Z");
    private static final Instant LAST_ROUNDABLE_TIMESTAMP = Instant.parse("+294276-12-31T23:59:59.999999499Z");
    private static final Duration MIN_TIMESTAMP_DELAY = Duration.ofNanos(500);
    private static final Duration MAX_TIMESTAMP_DELAY = Duration.between(
            FIRST_POSTGRES_TIMESTAMP, LAST_ROUNDABLE_TIMESTAMP);

    private Duration duration = Duration.ofMinutes(30);
    private Duration fixedDelay = Duration.ofSeconds(10);
    private Duration retryDelay = Duration.ofMinutes(1);
    private Duration claimLease = Duration.ofMinutes(5);
    private int batchSize = 25;
    private int maxAttempts = 10;

    public Duration duration() { return duration; }
    public Duration fixedDelay() { return fixedDelay; }
    public Duration retryDelay() { return retryDelay; }
    public Duration claimLease() { return claimLease; }
    public int batchSize() { return batchSize; }
    public int maxAttempts() { return maxAttempts; }
    public void setDuration(Duration value) {
        duration = validateTimestampDelay(value, DURATION);
    }

    public void setFixedDelay(Duration value) {
        requirePositive(value, FIXED_DELAY);
        if (value.compareTo(MAX_SCHEDULING_DELAY) > 0) {
            throw new IllegalArgumentException(FIXED_DELAY + " must fit in a signed 64-bit delay in nanoseconds");
        }
        fixedDelay = value;
    }

    public void setRetryDelay(Duration value) {
        retryDelay = validateTimestampDelay(value, RETRY_DELAY);
    }

    public void setClaimLease(Duration value) {
        claimLease = validateTimestampDelay(value, CLAIM_LEASE);
    }

    public void setBatchSize(int value) { if (value < 1) throw new IllegalArgumentException("batchSize must be positive"); batchSize = value; }
    public void setMaxAttempts(int value) { if (value < 1) throw new IllegalArgumentException("maxAttempts must be positive"); maxAttempts = value; }

    public Instant reservationDeadline(Instant databaseTime) {
        return deadline(databaseTime, duration, DURATION);
    }

    Instant claimDeadline(Instant databaseTime) {
        return deadline(databaseTime, claimLease, CLAIM_LEASE);
    }

    Instant retryDeadline(Instant databaseTime) {
        return deadline(databaseTime, retryDelay, RETRY_DELAY);
    }

    private static Duration validateTimestampDelay(Duration value, String property) {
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

    private static Instant deadline(Instant databaseTime, Duration delay, String property) {
        Instant deadline = databaseTime.plus(delay);
        if (deadline.isAfter(LAST_ROUNDABLE_TIMESTAMP)) {
            throw new IllegalStateException(property + " would exceed the finite PostgreSQL timestamp range "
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
