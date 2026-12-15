package com.company.shop.config;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatIllegalStateException;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import javax.sql.DataSource;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.autoconfigure.AutoConfigurations;
import org.springframework.boot.jdbc.autoconfigure.DataSourceAutoConfiguration;
import org.springframework.boot.test.context.ConfigDataApplicationContextInitializer;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;

class ProductionHikariConfigurationValidatorTest {

    private static final String CONNECTION_TIMEOUT = "spring.datasource.hikari.connection-timeout";
    private static final String SOCKET_TIMEOUT = "spring.datasource.hikari.data-source-properties.socketTimeout";

    private final ApplicationContextRunner contextRunner = new ApplicationContextRunner()
            .withInitializer(new ConfigDataApplicationContextInitializer())
            .withConfiguration(AutoConfigurations.of(DataSourceAutoConfiguration.class))
            .withUserConfiguration(ProductionHikariConfigurationValidator.class)
            .withPropertyValues(
                    "spring.profiles.active=prod",
                    "DATABASE_URL=jdbc:postgresql://127.0.0.1:1/configuration_test",
                    "DATABASE_USERNAME=configuration_test",
                    "DATABASE_PASSWORD=configuration_test",
                    "DATABASE_MAXIMUM_POOL_SIZE=4",
                    "DATABASE_MINIMUM_IDLE=0",
                    "DATABASE_CONNECTION_TIMEOUT_MILLISECONDS=1000",
                    "DATABASE_SOCKET_TIMEOUT_SECONDS=30");

    @Test
    void prodContext_shouldBindDeploymentSettingsBeforeStartingThePool() {
        contextRunner.run(context -> {
            assertThat(context).hasSingleBean(ProductionHikariConfigurationValidator.class);
            HikariDataSource dataSource = context.getBean(HikariDataSource.class);
            assertThat(dataSource.getMaximumPoolSize()).isEqualTo(4);
            assertThat(dataSource.getMinimumIdle()).isZero();
            assertThat(dataSource.getConnectionTimeout()).isEqualTo(1_000);
            assertThat(dataSource.getDataSourceProperties()).containsEntry("socketTimeout", "30");
            assertThat(dataSource.getHikariPoolMXBean()).isNull();
        });
    }

    @ParameterizedTest
    @CsvSource({"250, 1", "1499, 1", "1500, 2", "2147483648, 2147484", "2147483647499, 2147483647"})
    void prodContext_shouldPreserveAcquisitionTimeoutAndHikariDerivedLoginTimeout(long milliseconds, int seconds) {
        contextRunner.withPropertyValues("DATABASE_CONNECTION_TIMEOUT_MILLISECONDS=" + milliseconds)
                .run(context -> {
                    HikariDataSource boundDataSource = context.getBean(HikariDataSource.class);
                    assertThat(boundDataSource.getConnectionTimeout()).isEqualTo(milliseconds);

                    DataSource jdbcDataSource = mock(DataSource.class);
                    HikariConfig config = new HikariConfig();
                    boundDataSource.copyStateTo(config);
                    config.setDataSource(jdbcDataSource);
                    config.setInitializationFailTimeout(-1);
                    try (HikariDataSource dataSource = new HikariDataSource(config)) {
                        assertThat(dataSource.getConnectionTimeout()).isEqualTo(milliseconds);
                        verify(jdbcDataSource).setLoginTimeout(seconds);
                    }
                });
    }

    @ParameterizedTest
    @ValueSource(strings = {"0", "2147483647"})
    void prodContext_shouldRejectHikariSentinel(String value) {
        contextRunner.withPropertyValues("DATABASE_CONNECTION_TIMEOUT_MILLISECONDS=" + value)
                .run(context -> assertThat(context.getStartupFailure()).hasRootCauseMessage(CONNECTION_TIMEOUT
                        + " must not use Hikari's JDBC login timeout sentinel (0 or 2147483647 milliseconds)"));
    }

    @Test
    void validator_shouldPreserveMinimumAcquisitionTimeoutIfHikariAcceptsASmallerValue() {
        HikariDataSource dataSource = mock(HikariDataSource.class);
        when(dataSource.getConnectionTimeout()).thenReturn(249L);

        assertThatIllegalStateException()
                .isThrownBy(() -> new ProductionHikariConfigurationValidator()
                        .postProcessBeforeInitialization(dataSource, "dataSource"))
                .withMessage(CONNECTION_TIMEOUT + " must be at least 250 milliseconds");
    }

    @ParameterizedTest
    @ValueSource(strings = {"2147483647500", "9223372036854775807"})
    void prodContext_shouldRejectConnectionTimeoutThatOverflowsHikariLoginTimeout(String value) {
        contextRunner.withPropertyValues("DATABASE_CONNECTION_TIMEOUT_MILLISECONDS=" + value)
                .run(context -> assertThat(context.getStartupFailure()).hasRootCauseMessage(CONNECTION_TIMEOUT
                        + " must not exceed 2147483647499 milliseconds for Hikari's JDBC login timeout"));
    }

    @ParameterizedTest
    @ValueSource(strings = {"1", "2147483", "+30", "0030"})
    void prodContext_shouldAcceptPgJdbcSocketTimeoutWithoutChangingTheRepresentation(String value) {
        contextRunner.withPropertyValues("DATABASE_SOCKET_TIMEOUT_SECONDS=" + value)
                .run(context -> assertThat(context.getBean(HikariDataSource.class).getDataSourceProperties())
                        .containsEntry("socketTimeout", value));
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "0", "-1", "2147484", "4294968", "536870912", "2147483648", "0x1e", "3 0", "30s", "1.5", ""
    })
    void prodContext_shouldRejectUnsupportedPgJdbcSocketTimeout(String value) {
        contextRunner.withPropertyValues("DATABASE_SOCKET_TIMEOUT_SECONDS=" + value)
                .run(context -> assertThat(context.getStartupFailure()).hasRootCauseMessage(SOCKET_TIMEOUT
                        + " must be a whole number of seconds between 1 and 2147483 for pgJDBC"));
    }

    @ParameterizedTest
    @CsvSource({
            "DATABASE_MAXIMUM_POOL_SIZE=0, Unable to set value for property maximum-pool-size",
            "DATABASE_MINIMUM_IDLE=-1, Unable to set value for property minimum-idle",
            "DATABASE_CONNECTION_TIMEOUT_MILLISECONDS=249, connection-timeout",
            "DATABASE_CONNECTION_TIMEOUT_MILLISECONDS=1s, spring.datasource.hikari.connection-timeout",
            "DATABASE_CONNECTION_TIMEOUT_MILLISECONDS=9223372036854775808, spring.datasource.hikari.connection-timeout",
            "DATABASE_MAXIMUM_POOL_SIZE=, spring.datasource.hikari.maximum-pool-size",
            "DATABASE_MINIMUM_IDLE=, spring.datasource.hikari.minimum-idle",
            "DATABASE_CONNECTION_TIMEOUT_MILLISECONDS=, spring.datasource.hikari.connection-timeout"
    })
    void prodContext_shouldReportPropertyForInvalidHikariSetting(String setting, String diagnostic) {
        contextRunner.withPropertyValues(setting)
                .run(context -> assertThat(context.getStartupFailure()).hasStackTraceContaining(diagnostic));
    }

    @Test
    void prodContext_shouldRejectMinimumIdleAboveMaximumPoolSize() {
        contextRunner.withPropertyValues("DATABASE_MINIMUM_IDLE=5")
                .run(context -> assertThat(context.getStartupFailure()).hasRootCauseMessage(
                        "spring.datasource.hikari.minimum-idle must not exceed spring.datasource.hikari.maximum-pool-size"));
    }

    @Test
    void prodContext_shouldAcceptMinimumIdleEqualToMaximumPoolSize() {
        contextRunner.withPropertyValues("DATABASE_MINIMUM_IDLE=4")
                .run(context -> assertThat(context.getBean(HikariDataSource.class).getMinimumIdle()).isEqualTo(4));
    }

    @ParameterizedTest
    @ValueSource(strings = {"dev", "test"})
    void nonProductionContexts_shouldNotRequireProductionTimeouts(String profile) {
        contextRunner.withPropertyValues("spring.profiles.active=" + profile, "spring.datasource.url=${DATABASE_URL}")
                .run(context -> {
                    assertThat(context).doesNotHaveBean(ProductionHikariConfigurationValidator.class);
                    assertThat(context.getBean(HikariDataSource.class).getDataSourceProperties())
                            .doesNotContainKey("socketTimeout");
                });
    }
}
