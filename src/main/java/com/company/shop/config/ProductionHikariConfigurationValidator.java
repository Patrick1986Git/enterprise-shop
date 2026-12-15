package com.company.shop.config;

import org.springframework.beans.factory.config.BeanPostProcessor;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Component;

import com.zaxxer.hikari.HikariDataSource;

@Component
@Profile("prod")
public class ProductionHikariConfigurationValidator implements BeanPostProcessor {

    private static final String CONNECTION_TIMEOUT_PROPERTY = "spring.datasource.hikari.connection-timeout";
    private static final String SOCKET_TIMEOUT_PROPERTY = "spring.datasource.hikari.data-source-properties.socketTimeout";
    private static final long MINIMUM_CONNECTION_TIMEOUT_MILLISECONDS = 250;
    // Hikari adds 500 ms before truncating to whole seconds and narrowing to int.
    private static final long MAXIMUM_CONNECTION_TIMEOUT_MILLISECONDS = Integer.MAX_VALUE * 1_000L + 499;
    private static final int MAXIMUM_SOCKET_TIMEOUT_SECONDS = Integer.MAX_VALUE / 1_000;

    @Override
    public Object postProcessBeforeInitialization(Object bean, String beanName) {
        // Boot binds Hikari properties in a PriorityOrdered post-processor before this check.
        if (bean instanceof HikariDataSource dataSource) {
            validate(dataSource);
        }
        return bean;
    }

    private static void validate(HikariDataSource dataSource) {
        if (dataSource.getMinimumIdle() > dataSource.getMaximumPoolSize()) {
            throw new IllegalStateException(
                    "spring.datasource.hikari.minimum-idle must not exceed spring.datasource.hikari.maximum-pool-size");
        }

        long connectionTimeout = dataSource.getConnectionTimeout();
        // Keep the production minimum even if Hikari's internal timeout floor has been lowered.
        if (connectionTimeout < MINIMUM_CONNECTION_TIMEOUT_MILLISECONDS) {
            throw new IllegalStateException(CONNECTION_TIMEOUT_PROPERTY + " must be at least "
                    + MINIMUM_CONNECTION_TIMEOUT_MILLISECONDS + " milliseconds");
        }
        if (connectionTimeout == Integer.MAX_VALUE) {
            throw new IllegalStateException(CONNECTION_TIMEOUT_PROPERTY
                    + " must not use Hikari's JDBC login timeout sentinel (0 or 2147483647 milliseconds)");
        }
        if (connectionTimeout > MAXIMUM_CONNECTION_TIMEOUT_MILLISECONDS) {
            throw new IllegalStateException(CONNECTION_TIMEOUT_PROPERTY + " must not exceed "
                    + MAXIMUM_CONNECTION_TIMEOUT_MILLISECONDS + " milliseconds for Hikari's JDBC login timeout");
        }

        validateSocketTimeout(dataSource.getDataSourceProperties().getProperty("socketTimeout"));
    }

    private static void validateSocketTimeout(String configuredTimeout) {
        String message = SOCKET_TIMEOUT_PROPERTY + " must be a whole number of seconds between 1 and "
                + MAXIMUM_SOCKET_TIMEOUT_SECONDS + " for pgJDBC";
        int seconds;
        try {
            // pgJDBC parses the unmodified property as base-10 seconds before multiplying by 1,000 in an int.
            seconds = Integer.parseInt(configuredTimeout);
        } catch (NumberFormatException exception) {
            throw new IllegalStateException(message);
        }
        if (seconds < 1 || seconds > MAXIMUM_SOCKET_TIMEOUT_SECONDS) {
            throw new IllegalStateException(message);
        }
    }
}
