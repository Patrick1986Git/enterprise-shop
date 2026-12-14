package com.company.shop.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.convert.DurationStyle;
import org.springframework.boot.tomcat.servlet.TomcatServletWebServerFactory;
import org.springframework.boot.web.server.WebServerFactoryCustomizer;
import org.springframework.context.annotation.Profile;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;

@Component
@Profile("prod")
@Order(Ordered.HIGHEST_PRECEDENCE)
public class ProductionTomcatCapacityValidator implements WebServerFactoryCustomizer<TomcatServletWebServerFactory> {

    private final int maximumThreads;
    private final int maximumConnections;
    private final int acceptCount;
    private final String connectionTimeout;

    public ProductionTomcatCapacityValidator(
            @Value("${server.tomcat.threads.max}") int maximumThreads,
            @Value("${server.tomcat.max-connections}") int maximumConnections,
            @Value("${server.tomcat.accept-count}") int acceptCount,
            @Value("${server.tomcat.connection-timeout}") String connectionTimeout) {
        this.maximumThreads = maximumThreads;
        this.maximumConnections = maximumConnections;
        this.acceptCount = acceptCount;
        this.connectionTimeout = connectionTimeout;
    }

    @Override
    public void customize(TomcatServletWebServerFactory factory) {
        // Validate before Spring Boot narrows the timeout to a connector int.
        validate();
    }

    void validate() {
        requirePositive(maximumThreads, "server.tomcat.threads.max");
        requirePositive(maximumConnections, "server.tomcat.max-connections");
        requirePositive(acceptCount, "server.tomcat.accept-count");

        String message = "server.tomcat.connection-timeout must convert to a millisecond value between 1 and "
                + Integer.MAX_VALUE;
        long milliseconds;
        try {
            milliseconds = DurationStyle.detectAndParse(connectionTimeout).toMillis();
        } catch (IllegalArgumentException | ArithmeticException exception) {
            throw new IllegalStateException(message, exception);
        }
        if (milliseconds < 1 || milliseconds > Integer.MAX_VALUE) {
            throw new IllegalStateException(message);
        }
    }

    private static void requirePositive(int value, String property) {
        if (value < 1) {
            throw new IllegalStateException(property + " must be positive");
        }
    }
}
