package com.company.shop.module.notification.delivery;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import java.io.PrintWriter;
import java.io.StringWriter;
import java.util.Properties;

import jakarta.mail.NoSuchProviderException;
import jakarta.mail.Provider;
import jakarta.mail.Session;
import jakarta.mail.Transport;

import org.eclipse.angus.mail.smtp.SMTPSSLTransport;
import org.eclipse.angus.mail.smtp.SMTPTransport;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.autoconfigure.AutoConfigurations;
import org.springframework.boot.mail.autoconfigure.MailSenderAutoConfiguration;
import org.springframework.boot.mail.autoconfigure.MailSenderValidatorAutoConfiguration;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.mail.javamail.JavaMailSenderImpl;

import com.company.shop.module.notification.entity.Notification;

class NotificationDeliveryConfigurationTest {

    private final ApplicationContextRunner contextRunner = new ApplicationContextRunner()
            .withConfiguration(AutoConfigurations.of(
                    MailSenderAutoConfiguration.class, MailSenderValidatorAutoConfiguration.class))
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
                .withPropertyValues(
                        "app.notification.smtp.enabled=false",
                        "app.notification.delivery.claim-duration=1ms",
                        "spring.mail.protocol=unsupported")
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

    @ParameterizedTest
    @ValueSource(strings = {"smtp", "smtps"})
    void configuration_shouldApplyTimeoutOverridesToEffectiveJavaMailSession(String protocol) {
        String prefix = "mail." + protocol;
        contextRunner
                .withPropertyValues(
                        "app.notification.smtp.enabled=true",
                        "spring.mail.host=unresolvable.invalid",
                        "spring.mail.protocol=" + protocol,
                        "spring.mail.properties[" + prefix + ".timeout]=0",
                        "app.notification.smtp.connection-timeout=1ms",
                        "app.notification.smtp.read-timeout=1500us",
                        "app.notification.smtp.write-timeout=PT2147483.647999999S",
                        "app.notification.delivery.claim-duration=2147483648ms")
                .run(context -> {
                    JavaMailSenderImpl mailSender = context.getBean(JavaMailSenderImpl.class);
                    assertThat(mailSender.getProtocol()).isEqualTo(protocol);
                    assertThat(mailSender.getSession().getProperties()).isSameAs(mailSender.getJavaMailProperties())
                            .containsEntry(prefix + ".connectiontimeout", "1")
                            .containsEntry(prefix + ".timeout", "1")
                            .containsEntry(prefix + ".writetimeout", Integer.toString(Integer.MAX_VALUE));
                });
    }

    @ParameterizedTest
    @CsvSource({"smtp, false, true", "smtp, true, false", "smtps, false, false"})
    void configuration_shouldPreserveDeploymentMailSettings(String protocol, boolean bootSsl, boolean startTls) {
        String prefix = "mail." + protocol;
        String inactivePrefix = "smtp".equals(protocol) ? "mail.smtps" : "mail.smtp";
        contextRunner.withPropertyValues(
                "app.notification.smtp.enabled=true",
                "spring.mail.host=relay.example.invalid",
                "spring.mail.port=2465",
                "spring.mail.username=synthetic-user",
                "spring.mail.password=synthetic-secret",
                "spring.mail.protocol=" + protocol,
                "spring.mail.ssl.enabled=" + bootSsl,
                "spring.mail.properties[" + prefix + ".auth]=true",
                "spring.mail.properties[" + prefix + ".starttls.enable]=" + startTls,
                "spring.mail.properties[" + prefix + ".starttls.required]=" + startTls,
                "spring.mail.properties[" + prefix + ".ssl.trust]=relay.example.invalid",
                "spring.mail.properties[" + prefix + ".ssl.checkserveridentity]=true",
                "spring.mail.properties[" + inactivePrefix + ".timeout]=9123")
                .run(context -> {
                    assertThat(context).hasNotFailed();
                    JavaMailSenderImpl mailSender = context.getBean(JavaMailSenderImpl.class);
                    assertThat(mailSender.getHost()).isEqualTo("relay.example.invalid");
                    assertThat(mailSender.getPort()).isEqualTo(2465);
                    assertThat(mailSender.getUsername()).isEqualTo("synthetic-user");
                    assertThat(mailSender.getPassword()).isEqualTo("synthetic-secret");
                    Session session = mailSender.getSession();
                    assertThat(session.getProperties())
                            .containsEntry(prefix + ".auth", "true")
                            .containsEntry(prefix + ".starttls.enable", Boolean.toString(startTls))
                            .containsEntry(prefix + ".starttls.required", Boolean.toString(startTls))
                            .containsEntry(prefix + ".ssl.trust", "relay.example.invalid")
                            .containsEntry(prefix + ".ssl.checkserveridentity", "true")
                            .containsEntry(inactivePrefix + ".timeout", "9123");
                    assertThat(session.getProperty(prefix + ".ssl.enable")).isEqualTo(bootSsl ? "true" : null);
                    SMTPTransport transport = (SMTPTransport) session.getTransport(mailSender.getProtocol());
                    assertThat(transport.getURLName().getProtocol()).isEqualTo(protocol);
                    assertThat(transport).isExactlyInstanceOf(
                            "smtps".equals(protocol) ? SMTPSSLTransport.class : SMTPTransport.class);
                    assertThat(transport.getStartTLS()).isEqualTo(startTls);
                    assertThat(transport.getRequireStartTLS()).isEqualTo(startTls);
                    assertThat(transport.isConnected()).isFalse();
                });
    }

    @ParameterizedTest
    @ValueSource(strings = {"provider-private-protocol", "", "SMTP"})
    void configuration_shouldRejectUnsupportedEffectiveProtocolWithoutExposingSettings(String protocol) {
        contextRunner.withPropertyValues(
                "app.notification.smtp.enabled=true",
                "spring.mail.host=provider-private-host.invalid",
                "spring.mail.username=provider-private-user",
                "spring.mail.password=diagnostic-secret",
                "spring.mail.protocol=" + protocol)
                .run(context -> {
                    assertThat(context).hasFailed();
                    assertThat(stackTrace(context.getStartupFailure()))
                            .contains("SMTP notification delivery requires protocol smtp or smtps",
                                    "spring.mail.protocol", "mail.transport.protocol")
                            .doesNotContain("provider-private", "diagnostic-secret", "ConnectException");
                });
    }

    @ParameterizedTest
    @ValueSource(booleans = {false, true})
    void configuration_shouldRejectReplacementProviderForSmtpWithoutExposingItsClassName(boolean storeProvider)
            throws NoSuchProviderException {
        Session session = Session.getInstance(new Properties());
        Provider.Type type = storeProvider ? Provider.Type.STORE : Provider.Type.TRANSPORT;
        session.setProvider(new Provider(type, "smtp", "example.PrivateProvider", null, null));
        JavaMailSenderImpl mailSender = new JavaMailSenderImpl();
        mailSender.setSession(session);

        contextRunner.withBean(JavaMailSenderImpl.class, () -> mailSender)
                .withPropertyValues("app.notification.smtp.enabled=true", "spring.mail.host=relay.example.invalid")
                .run(context -> {
                    assertThat(context).hasFailed();
                    assertThat(stackTrace(context.getStartupFailure()))
                            .contains("SMTP notification delivery requires the built-in Angus Mail transport")
                            .doesNotContain("example.PrivateProvider", "relay.example.invalid");
                });
    }

    @Test
    void configuration_shouldRejectUnavailableProviderWithoutExposingProviderDetails() throws NoSuchProviderException {
        Session session = mock(Session.class);
        when(session.getProvider("smtps")).thenThrow(new NoSuchProviderException("private-provider-details"));
        JavaMailSenderImpl mailSender = new JavaMailSenderImpl();
        mailSender.setProtocol("smtps");
        mailSender.setSession(session);

        contextRunner.withBean(JavaMailSenderImpl.class, () -> mailSender)
                .withPropertyValues("app.notification.smtp.enabled=true", "spring.mail.host=relay.example.invalid")
                .run(context -> {
                    assertThat(context).hasFailed();
                    assertThat(stackTrace(context.getStartupFailure()))
                            .contains("SMTP notification delivery requires the built-in Angus Mail transport")
                            .doesNotContain("private-provider-details", "relay.example.invalid");
                });
    }

    @Test
    void configuration_shouldApplyTimeoutsToPreconfiguredSessionWhenSenderProtocolIsUnset() {
        Properties sessionProperties = new Properties();
        sessionProperties.setProperty("mail.transport.protocol", "smtps");
        sessionProperties.setProperty("mail.smtps.auth", "true");
        sessionProperties.setProperty("mail.smtps.ssl.checkserveridentity", "true");
        Session session = Session.getInstance(sessionProperties);
        RecordingJavaMailSender mailSender = new RecordingJavaMailSender();
        mailSender.setSession(session);

        contextRunner.withBean(RecordingJavaMailSender.class, () -> mailSender)
                .withPropertyValues(
                        "app.notification.smtp.enabled=true",
                        "spring.mail.host=relay.example.invalid",
                        "spring.mail.protocol=smtp")
                .run(context -> {
                    assertThat(context).hasNotFailed();
                    assertThat(mailSender.getProtocol()).isNull();
                    assertThat(mailSender.getSession()).isSameAs(session);
                    assertThat(mailSender.selectedTransport().getURLName().getProtocol()).isEqualTo("smtps");
                    assertThat(session.getProperties())
                            .containsEntry("mail.smtps.connectiontimeout", "30000")
                            .containsEntry("mail.smtps.timeout", "30000")
                            .containsEntry("mail.smtps.writetimeout", "30000")
                            .containsEntry("mail.smtps.auth", "true")
                            .containsEntry("mail.smtps.ssl.checkserveridentity", "true")
                            .doesNotContainKey("mail.smtp.timeout");
                    assertThat(mailSender.getJavaMailProperties()).isEmpty();
                    assertThat(mailSender.connectionTested).isFalse();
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
        mailSender.setProtocol("smtp");
        mailSender.getJavaMailProperties().setProperty("mail.transport.protocol", "smtps");

        contextRunner
                .withBean(RecordingJavaMailSender.class, () -> mailSender)
                .withPropertyValues(
                        "app.notification.smtp.enabled=true",
                        "spring.mail.host=smtp.example.invalid")
                .run(context -> {
                    assertThat(context).hasNotFailed();
                    assertThat(context).hasSingleBean(SmtpNotificationSender.class);
                    assertThat(mailSender.selectedTransport().getURLName().getProtocol()).isEqualTo("smtp");
                    assertThat(mailSender.getSession().getProperty("mail.smtp.timeout")).isEqualTo("30000");
                    assertThat(mailSender.getSession().getProperty("mail.smtps.timeout")).isNull();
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
        JavaMailSender mailSender = mock(JavaMailSender.class);
        new ApplicationContextRunner()
                .withUserConfiguration(CustomSenderConfiguration.class, NotificationDeliveryConfiguration.class)
                .withBean(JavaMailSender.class, () -> mailSender)
                .withPropertyValues(
                        "app.notification.delivery.enabled=true",
                        "app.notification.smtp.enabled=true",
                        "spring.mail.protocol=unsupported")
                .run(context -> {
                    assertThat(context).hasSingleBean(NotificationSender.class);
                    assertThat(context.getBean(NotificationSender.class)).isInstanceOf(CustomNotificationSender.class);
                    assertThat(context).doesNotHaveBean(NoopNotificationSender.class);
                    assertThat(context).doesNotHaveBean(SmtpNotificationSender.class);
                    verifyNoInteractions(mailSender);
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

        Transport selectedTransport() throws NoSuchProviderException {
            return getTransport(getSession());
        }

        @Override
        public void testConnection() {
            connectionTested = true;
        }
    }
}
