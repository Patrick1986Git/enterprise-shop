package com.company.shop.module.notification.delivery;

import java.time.Duration;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "app.notification.smtp")
public class NotificationSmtpProperties {

    private boolean enabled = false;
    private String from = "no-reply@enterprise-shop.local";
    private Duration connectionTimeout = Duration.ofSeconds(30);
    private Duration readTimeout = Duration.ofSeconds(30);
    private Duration writeTimeout = Duration.ofSeconds(30);

    public boolean enabled() {
        return enabled;
    }

    public String from() {
        return from;
    }

    public Duration connectionTimeout() { return connectionTimeout; }
    public Duration readTimeout() { return readTimeout; }
    public Duration writeTimeout() { return writeTimeout; }

    public void setEnabled(boolean enabled) {
        this.enabled = enabled;
    }

    public void setFrom(String from) {
        this.from = from;
    }

    public void setConnectionTimeout(Duration value) { connectionTimeout = validJavaMailTimeout(value, "connection-timeout"); }
    public void setReadTimeout(Duration value) { readTimeout = validJavaMailTimeout(value, "read-timeout"); }
    public void setWriteTimeout(Duration value) { writeTimeout = validJavaMailTimeout(value, "write-timeout"); }

    private static Duration validJavaMailTimeout(Duration value, String name) {
        String message = "app.notification.smtp." + name + " must convert to a millisecond value between 1 and "
                + Integer.MAX_VALUE;
        if (value == null) {
            throw new IllegalArgumentException(message);
        }
        long milliseconds;
        try {
            milliseconds = value.toMillis();
        } catch (ArithmeticException exception) {
            throw new IllegalArgumentException(message, exception);
        }
        if (milliseconds < 1 || milliseconds > Integer.MAX_VALUE) {
            throw new IllegalArgumentException(message);
        }
        return value;
    }
}
