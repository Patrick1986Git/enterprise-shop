package com.company.shop.config;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatIllegalStateException;

import org.apache.coyote.http11.AbstractHttp11Protocol;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.autoconfigure.AutoConfigurations;
import org.springframework.boot.autoconfigure.context.PropertyPlaceholderAutoConfiguration;
import org.springframework.boot.test.context.ConfigDataApplicationContextInitializer;
import org.springframework.boot.test.context.runner.WebApplicationContextRunner;
import org.springframework.boot.tomcat.TomcatWebServer;
import org.springframework.boot.tomcat.autoconfigure.servlet.TomcatServletWebServerAutoConfiguration;
import org.springframework.boot.web.server.servlet.context.AnnotationConfigServletWebServerApplicationContext;
import org.springframework.boot.web.server.servlet.context.ServletWebServerApplicationContext;

class ProductionTomcatCapacityValidatorTest {

    private final WebApplicationContextRunner contextRunner = new WebApplicationContextRunner(
            AnnotationConfigServletWebServerApplicationContext::new)
            .withInitializer(new ConfigDataApplicationContextInitializer())
            .withConfiguration(AutoConfigurations.of(PropertyPlaceholderAutoConfiguration.class,
                    TomcatServletWebServerAutoConfiguration.class))
            .withUserConfiguration(ProductionTomcatCapacityValidator.class)
            .withPropertyValues(
                    "spring.profiles.active=prod",
                    "server.address=127.0.0.1",
                    "server.port=0",
                    "SERVER_TOMCAT_THREADS_MAX=32",
                    "SERVER_TOMCAT_MAX_CONNECTIONS=128",
                    "SERVER_TOMCAT_ACCEPT_COUNT=16",
                    "SERVER_TOMCAT_CONNECTION_TIMEOUT=5s");

    @ParameterizedTest
    @CsvSource({"5s, 5000", "1, 1", "1500us, 1", "2147483647ms, 2147483647", "PT2147483.647999999S, 2147483647"})
    void prodContext_shouldApplyValidTimeoutToTomcatConnector(String configured, int expectedMillis) {
        contextRunner.withPropertyValues("SERVER_TOMCAT_CONNECTION_TIMEOUT=" + configured).run(context -> {
            assertThat(context).hasSingleBean(ProductionTomcatCapacityValidator.class);
            var applicationContext = (ServletWebServerApplicationContext) context.getSourceApplicationContext();
            var webServer = (TomcatWebServer) applicationContext.getWebServer();
            var protocol = (AbstractHttp11Protocol<?>) webServer.getTomcat().getConnector().getProtocolHandler();

            assertThat(protocol.getConnectionTimeout()).isEqualTo(expectedMillis);
            assertThat(protocol.getKeepAliveTimeout()).isEqualTo(expectedMillis);
        });
    }

    @Test
    void prodContext_shouldFailWhenMaximumThreadsIsNotPositive() {
        contextRunner.withPropertyValues("SERVER_TOMCAT_THREADS_MAX=0")
                .run(context -> assertThat(context.getStartupFailure())
                        .hasRootCauseMessage("server.tomcat.threads.max must be positive"));
    }

    @Test
    void validate_shouldRejectUnboundedMaximumConnections() {
        var validator = new ProductionTomcatCapacityValidator(32, -1, 16, "5s");

        assertThatIllegalStateException()
                .isThrownBy(validator::validate)
                .withMessage("server.tomcat.max-connections must be positive");
    }

    @Test
    void validate_shouldRejectNonPositiveAcceptCount() {
        var validator = new ProductionTomcatCapacityValidator(32, 128, 0, "5s");

        assertThatIllegalStateException()
                .isThrownBy(validator::validate)
                .withMessage("server.tomcat.accept-count must be positive");
    }

    @ParameterizedTest
    @ValueSource(strings = {"0s", "-1ms", "999us", "2147483648ms", "4294967297ms", "PT9223372036854776S"})
    void prodContext_shouldRejectUnsupportedEffectiveTimeout(String configured) {
        contextRunner.withPropertyValues("SERVER_TOMCAT_CONNECTION_TIMEOUT=" + configured)
                .run(context -> assertThat(context.getStartupFailure())
                        .hasStackTraceContaining("java.lang.IllegalStateException: server.tomcat.connection-timeout "
                                + "must convert to a millisecond value between 1 and " + Integer.MAX_VALUE));
    }
}
