package com.company.shop.module.order.expiration;

import java.time.Duration;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.validation.annotation.Validated;

import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.PositiveOrZero;

@Validated
@ConfigurationProperties(prefix = "stripe.network")
public class StripeNetworkProperties {
    @NotNull
    private Duration connectTimeout;
    @NotNull
    private Duration readTimeout;
    @PositiveOrZero
    private int maxNetworkRetries;

    public Duration getConnectTimeout() { return connectTimeout; }
    public void setConnectTimeout(Duration connectTimeout) { this.connectTimeout = connectTimeout; }
    public Duration getReadTimeout() { return readTimeout; }
    public void setReadTimeout(Duration readTimeout) { this.readTimeout = readTimeout; }
    public int getMaxNetworkRetries() { return maxNetworkRetries; }
    public void setMaxNetworkRetries(int maxNetworkRetries) { this.maxNetworkRetries = maxNetworkRetries; }

    public int connectTimeoutMillis() { return positiveMillis(connectTimeout, "connect-timeout"); }
    public int readTimeoutMillis() { return positiveMillis(readTimeout, "read-timeout"); }
    public int maxNetworkRetries() {
        if (maxNetworkRetries < 0) throw new IllegalStateException("stripe.network.max-network-retries must not be negative");
        return maxNetworkRetries;
    }

    private static int positiveMillis(Duration value, String name) {
        String message = "stripe.network." + name + " must convert to a millisecond value between 1 and "
                + Integer.MAX_VALUE;
        if (value == null) {
            throw new IllegalStateException(message);
        }
        long milliseconds;
        try {
            milliseconds = value.toMillis();
        } catch (ArithmeticException exception) {
            throw new IllegalStateException(message, exception);
        }
        if (milliseconds < 1 || milliseconds > Integer.MAX_VALUE) {
            throw new IllegalStateException(message);
        }
        return (int) milliseconds;
    }
}
