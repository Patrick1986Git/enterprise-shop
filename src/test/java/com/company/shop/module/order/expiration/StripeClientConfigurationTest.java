package com.company.shop.module.order.expiration;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Duration;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.test.util.ReflectionTestUtils;

import com.company.shop.module.order.exception.StripeConfigurationException;
import com.stripe.StripeClient;
import com.stripe.net.LiveStripeResponseGetter;
import com.stripe.service.PaymentIntentService;

class StripeClientConfigurationTest {
    private final ApplicationContextRunner contextRunner = new ApplicationContextRunner()
            .withUserConfiguration(StripeClientConfiguration.class);

    @ParameterizedTest
    @CsvSource({
            "PT3S, PT7S, 2, 3000, 7000",
            "1ms, 2147483647ms, 0, 1, 2147483647",
            "PT2147483.647999999S, PT0.001999999S, 0, 2147483647, 1"
    })
    void configuration_shouldApplyEffectiveNetworkPolicyToClient(String connectTimeout, String readTimeout,
            int retries, int expectedConnectMillis, int expectedReadMillis) {
        contextRunner.withPropertyValues(
                "stripe.api-key=sk_test_value",
                "stripe.network.connect-timeout=" + connectTimeout,
                "stripe.network.read-timeout=" + readTimeout,
                "stripe.network.max-network-retries=" + retries)
                .run(context -> {
                    assertThat(context).hasNotFailed();
                    assertThat(context).hasSingleBean(StripeClient.class);
                    assertThat(context).hasSingleBean(PaymentIntentService.class);
                    var client = context.getBean(StripeClient.class);
                    assertThat(ReflectionTestUtils.getField(client, "responseGetter"))
                            .isInstanceOfSatisfying(LiveStripeResponseGetter.class, getter -> {
                                var options = getter.getOptions();
                                assertThat(options.getConnectTimeout()).isEqualTo(expectedConnectMillis);
                                assertThat(options.getReadTimeout()).isEqualTo(expectedReadMillis);
                                assertThat(options.getMaxNetworkRetries()).isEqualTo(retries);
                                assertThat(options.getAuthenticator()).isNotNull();
                            });
                });
    }

    @ParameterizedTest
    @CsvSource({
            "connect-timeout, PT0.000999999S",
            "read-timeout, PT0.000999999S",
            "connect-timeout, PT0S",
            "read-timeout, PT0S",
            "connect-timeout, PT-0.000999999S",
            "read-timeout, PT-0.000999999S",
            "connect-timeout, 2147483648ms",
            "read-timeout, 2147483648ms",
            "connect-timeout, PT9223372036854775807S",
            "read-timeout, PT9223372036854775807S"
    })
    void configuration_shouldRejectTimeoutOutsideEffectiveRange(String property, String value) {
        String propertyName = "stripe.network." + property;
        contextRunner.withPropertyValues(
                "stripe.api-key=sk_test_value",
                "stripe.network.connect-timeout=" + (property.equals("connect-timeout") ? value : "1ms"),
                "stripe.network.read-timeout=" + (property.equals("read-timeout") ? value : "1ms"),
                "stripe.network.max-network-retries=0")
                .run(context -> {
                    assertThat(context).hasFailed();
                    assertThat(context.getStartupFailure()).hasStackTraceContaining(propertyName
                            + " must convert to a millisecond value between 1 and 2147483647");
                });
    }

    @Test
    void configuration_shouldFailWhenRequiredNetworkPolicyIsMissing() {
        contextRunner.withPropertyValues("stripe.api-key=sk_test_value")
                .run(context -> {
                    assertThat(context).hasFailed();
                    assertThat(context.getStartupFailure()).hasMessageContaining("stripe.network");
                });
    }

    @Test
    void configuration_shouldFailWhenApiKeyIsBlank() {
        contextRunner.withPropertyValues(
                "stripe.api-key= ",
                "stripe.network.connect-timeout=PT3S",
                "stripe.network.read-timeout=PT7S",
                "stripe.network.max-network-retries=0")
                .run(context -> assertThat(context).hasFailed()
                        .getFailure()
                        .rootCause()
                        .isInstanceOf(StripeConfigurationException.class));
    }

    @Test
    void connectTimeoutMillis_shouldRejectNullValue() {
        var properties = properties(null, Duration.ofSeconds(1), 0);

        assertThatThrownBy(properties::connectTimeoutMillis)
                .isInstanceOf(IllegalStateException.class)
                .hasMessage("stripe.network.connect-timeout must convert to a millisecond value between 1 and 2147483647");
    }

    @Test
    void stripeClientBuilder_shouldRejectNegativeRetryCount() {
        var properties = properties(Duration.ofSeconds(1), Duration.ofSeconds(1), -1);

        assertThatThrownBy(() -> StripeClientConfiguration.stripeClientBuilder("sk_test_value", properties))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("max-network-retries must not be negative");
    }

    @Test
    void stripeClientBuilder_shouldRejectNullApiKey() {
        var properties = properties(Duration.ofSeconds(1), Duration.ofSeconds(1), 0);

        assertThatThrownBy(() -> StripeClientConfiguration.stripeClientBuilder(null, properties))
                .isInstanceOf(StripeConfigurationException.class)
                .hasMessageContaining("Stripe API key is missing in configuration");
    }

    private StripeNetworkProperties properties(Duration connect, Duration read, int retries) {
        var properties = new StripeNetworkProperties();
        properties.setConnectTimeout(connect);
        properties.setReadTimeout(read);
        properties.setMaxNetworkRetries(retries);
        return properties;
    }
}
