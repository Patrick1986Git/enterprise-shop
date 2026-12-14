package com.company.shop.module.notification.delivery;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verifyNoInteractions;

import java.io.PrintWriter;
import java.io.StringWriter;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.autoconfigure.AutoConfigurations;
import org.springframework.boot.mail.autoconfigure.MailSenderAutoConfiguration;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.mail.javamail.JavaMailSenderImpl;

import com.company.shop.module.notification.entity.Notification;

class NotificationDeliveryConfigurationTest {

    private final ApplicationContextRunner contextRunner = new ApplicationContextRunner()
            .withConfiguration(AutoConfigurations.of(MailSenderAutoConfiguration.class))
            .withUserConfiguration(NotificationDeliveryConfiguration.class);

    @Test
    void configuration_shouldRegisterNoopSenderByDefault() {
        contextRunner.run(context -> {
            assertThat(context).hasSingleBean(NotificationSender.class);
            assertThat(context).hasSingleBean(NoopNotificationSender.class);
            assertThat(context).doesNotHaveBean(SmtpNotificationSender.class);
            assertThat(context).doesNotHaveBean(JavaMailSender.class);
            assertThat(context.getBean(NotificationSender.class)).isInstanceOf(NoopNotificationSender.class);
        });
    }

    @Test
    void configuration_shouldRegisterNoopSenderWhenSmtpDisabled() {
        contextRunner
                .withPropertyValues("app.notification.smtp.enabled=false", "app.notification.delivery.claim-duration=1ms")
                .run(context -> {
                    assertThat(context).hasSingleBean(NotificationSender.class);
                    assertThat(context).hasSingleBean(NoopNotificationSender.class);
                    assertThat(context).doesNotHaveBean(SmtpNotificationSender.class);
                    assertThat(context).doesNotHaveBean(JavaMailSender.class);
                    assertThat(context.getBean(NotificationSender.class)).isInstanceOf(NoopNotificationSender.class);
                });
    }

    @Test
    void configuration_shouldFailClosedWhenDeliveryEnabledWithoutTransport() {
        contextRunner
                .withPropertyValues(
                        "app.notification.delivery.enabled=true",
                        "spring.mail.password=diagnostic-secret")
                .run(context -> {
                    assertThat(context).hasFailed();
                    assertThat(stackTrace(context.getStartupFailure()))
                            .contains("Notification delivery is enabled but no delivery transport is configured")
                            .doesNotContain("diagnostic-secret", "notification body");
                });
    }

    @Test
    void configuration_shouldStartWhenDeliveryAndSmtpTransportAreEnabled() {
        contextRunner
                .withPropertyValues(
                        "app.notification.delivery.enabled=true",
                        "app.notification.smtp.enabled=true",
                        "spring.mail.host=unresolvable.invalid")
                .run(context -> {
                    assertThat(context).hasNotFailed();
                    assertThat(context).hasSingleBean(SmtpNotificationSender.class);
                    assertThat(context).doesNotHaveBean(NoopNotificationSender.class);
                });
    }

    @Test
    void configuration_shouldFailClosedWhenSmtpEnabledWithoutMailHost() {
        contextRunner
                .withPropertyValues(
                        "app.notification.smtp.enabled=true",
                        "spring.mail.password=diagnostic-secret")
                .run(context -> {
                    assertThat(context).hasFailed();
                    assertThat(context.getStartupFailure())
                            .hasStackTraceContaining(
                                    "SMTP notification delivery is enabled but spring.mail.host is missing or blank");
                    assertThat(stackTrace(context.getStartupFailure()))
                            .doesNotContain("diagnostic-secret", "ConnectException");
                });
    }

    @Test
    void configuration_shouldRegisterSmtpSenderWhenSmtpEnabledWithMailHost() {
        contextRunner
                .withPropertyValues(
                        "app.notification.smtp.enabled=true",
                        "spring.mail.host=unresolvable.invalid")
                .run(context -> {
                    assertThat(context).hasSingleBean(NotificationSender.class);
                    assertThat(context).hasSingleBean(SmtpNotificationSender.class);
                    assertThat(context).hasSingleBean(JavaMailSender.class);
                    assertThat(context).doesNotHaveBean(NoopNotificationSender.class);
                    assertThat(context.getBean(NotificationSender.class)).isInstanceOf(SmtpNotificationSender.class);
                    JavaMailSenderImpl mailSender = context.getBean(JavaMailSenderImpl.class);
                    assertThat(mailSender.getHost()).isEqualTo("unresolvable.invalid");
                    assertThat(mailSender.getProtocol()).isEqualTo("smtp");
                    assertThat(mailSender.getPort()).isEqualTo(JavaMailSenderImpl.DEFAULT_PORT);
                    assertThat(mailSender.getUsername()).isNull();
                    assertThat(mailSender.getPassword()).isNull();
                    assertThat(mailSender.getSession().getProperty("mail.smtp.connectiontimeout")).isEqualTo("30000");
                    assertThat(mailSender.getSession().getProperty("mail.smtp.timeout")).isEqualTo("30000");
                    assertThat(mailSender.getSession().getProperty("mail.smtp.writetimeout")).isEqualTo("30000");
                    assertThat(mailSender.getSession().getProperty("mail.smtp.auth")).isNull();
                    assertThat(mailSender.getSession().getProperty("mail.smtp.starttls.enable")).isNull();
                    assertThat(mailSender.getSession().getProperty("mail.smtp.ssl.enable")).isNull();
                });
    }

    @Test
    void configuration_shouldApplyTimeoutOverridesToEffectiveJavaMailSession() {
        contextRunner
                .withPropertyValues(
                        "app.notification.smtp.enabled=true",
                        "spring.mail.host=unresolvable.invalid",
                        "app.notification.smtp.connection-timeout=1ms",
                        "app.notification.smtp.read-timeout=1500us",
                        "app.notification.smtp.write-timeout=PT2147483.647999999S",
                        "app.notification.delivery.claim-duration=2147483648ms")
                .run(context -> {
                    JavaMailSenderImpl mailSender = context.getBean(JavaMailSenderImpl.class);
                    assertThat(mailSender.getSession().getProperty("mail.smtp.connectiontimeout")).isEqualTo("1");
                    assertThat(mailSender.getSession().getProperty("mail.smtp.timeout")).isEqualTo("1");
                    assertThat(mailSender.getSession().getProperty("mail.smtp.writetimeout"))
                            .isEqualTo(Integer.toString(Integer.MAX_VALUE));
                });
    }

    @ParameterizedTest
    @ValueSource(strings = {"connection-timeout", "read-timeout", "write-timeout"})
    void configuration_shouldFailWhenTimeoutEqualsClaimLeaseBeforeConversion(String timeout) {
        contextRunner
                .withPropertyValues(
                        "app.notification.smtp.enabled=true",
                        "spring.mail.host=unresolvable.invalid",
                        "app.notification.delivery.claim-duration=PT30.0005S",
                        "app.notification.smtp." + timeout + "=PT30.0005S")
                .run(context -> assertThat(context.getStartupFailure())
                        .hasStackTraceContaining("must be shorter than notification claimDuration"));
    }

    @Test
    void configuration_shouldNotConnectToMailTransportDuringStartup() {
        RecordingJavaMailSender mailSender = new RecordingJavaMailSender();

        contextRunner
                .withBean(RecordingJavaMailSender.class, () -> mailSender)
                .withPropertyValues(
                        "app.notification.smtp.enabled=true",
                        "spring.mail.host=smtp.example.invalid")
                .run(context -> {
                    assertThat(context).hasNotFailed();
                    assertThat(context).hasSingleBean(SmtpNotificationSender.class);
                    assertThat(mailSender.connectionTested).isFalse();
                });
    }

    @Test
    void configuration_shouldFailClosedWhenMailTransportBeanIsMissing() {
        new ApplicationContextRunner()
                .withUserConfiguration(NotificationDeliveryConfiguration.class)
                .withPropertyValues(
                        "app.notification.smtp.enabled=true",
                        "spring.mail.host=smtp.example.invalid",
                        "spring.mail.password=diagnostic-secret")
                .run(context -> {
                    assertThat(context).hasFailed();
                    assertThat(stackTrace(context.getStartupFailure()))
                            .contains("SMTP notification delivery is enabled but no JavaMailSender transport is configured")
                            .doesNotContain("diagnostic-secret", "ConnectException");
                });
    }

    @Test
    void configuration_shouldFailClosedForIncompatibleMailTransport() {
        JavaMailSender mailSender = mock(JavaMailSender.class);

        contextRunner
                .withBean(JavaMailSender.class, () -> mailSender)
                .withPropertyValues(
                        "app.notification.smtp.enabled=true",
                        "spring.mail.host=smtp.example.invalid")
                .run(context -> {
                    assertThat(context).hasFailed();
                    assertThat(context.getStartupFailure())
                            .hasStackTraceContaining(
                                    "SMTP notification delivery requires JavaMailSenderImpl for bounded timeouts");
                    verifyNoInteractions(mailSender);
                });
    }

    @Test
    void configuration_shouldUseCustomSenderWhenNotificationSenderExists() {
        new ApplicationContextRunner()
                .withUserConfiguration(CustomSenderConfiguration.class, NotificationDeliveryConfiguration.class)
                .run(context -> {
                    assertThat(context).hasSingleBean(NotificationSender.class);
                    assertThat(context.getBean(NotificationSender.class)).isInstanceOf(CustomNotificationSender.class);
                    assertThat(context).doesNotHaveBean(NoopNotificationSender.class);
                    assertThat(context).doesNotHaveBean(SmtpNotificationSender.class);
                });
    }

    @TestConfiguration(proxyBeanMethods = false)
    static class CustomSenderConfiguration {

        @Bean
        NotificationSender customNotificationSender() {
            return new CustomNotificationSender();
        }
    }

    private static final class CustomNotificationSender implements NotificationSender {

        @Override
        public void send(Notification notification) {
        }
    }

    private static String stackTrace(Throwable failure) {
        StringWriter output = new StringWriter();
        failure.printStackTrace(new PrintWriter(output));
        return output.toString();
    }

    private static final class RecordingJavaMailSender extends JavaMailSenderImpl {

        private boolean connectionTested;

        @Override
        public void testConnection() {
            connectionTested = true;
        }
    }
}
