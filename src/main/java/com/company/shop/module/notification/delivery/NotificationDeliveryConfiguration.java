package com.company.shop.module.notification.delivery;

import java.util.Objects;
import java.util.Properties;

import jakarta.mail.NoSuchProviderException;
import jakarta.mail.Provider;
import jakarta.mail.Session;

import org.springframework.beans.factory.ObjectProvider;
import org.springframework.boot.autoconfigure.condition.ConditionalOnMissingBean;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.mail.autoconfigure.MailProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.mail.javamail.JavaMailSender;
import org.springframework.mail.javamail.JavaMailSenderImpl;
import org.springframework.util.StringUtils;

@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties({
        NotificationSmtpProperties.class,
        NotificationDeliveryProperties.class,
        MailProperties.class
})
public class NotificationDeliveryConfiguration {

    @Bean
    @ConditionalOnProperty(prefix = "app.notification.smtp", name = "enabled", havingValue = "true")
    @ConditionalOnMissingBean(NotificationSender.class)
    SmtpNotificationSender smtpNotificationSender(ObjectProvider<JavaMailSender> mailSenderProvider,
            MailProperties mailProperties, NotificationSmtpProperties properties,
            NotificationDeliveryProperties deliveryProperties) {
        if (!StringUtils.hasText(mailProperties.getHost())) {
            throw new IllegalStateException(
                    "SMTP notification delivery is enabled but spring.mail.host is missing or blank");
        }
        JavaMailSender mailSender = mailSenderProvider.getIfAvailable(() -> {
            throw new IllegalStateException(
                    "SMTP notification delivery is enabled but no JavaMailSender transport is configured");
        });
        configureTimeouts(mailSender, properties, deliveryProperties);
        return new SmtpNotificationSender(mailSender, properties);
    }

    private void configureTimeouts(JavaMailSender mailSender, NotificationSmtpProperties smtpProperties,
            NotificationDeliveryProperties deliveryProperties) {
        if (!(mailSender instanceof JavaMailSenderImpl javaMailSender)) {
            throw new IllegalStateException("SMTP notification delivery requires JavaMailSenderImpl for bounded timeouts");
        }
        requireShorterThanClaim(smtpProperties.connectionTimeout(), deliveryProperties.claimDuration(), "connectionTimeout");
        requireShorterThanClaim(smtpProperties.readTimeout(), deliveryProperties.claimDuration(), "readTimeout");
        requireShorterThanClaim(smtpProperties.writeTimeout(), deliveryProperties.claimDuration(), "writeTimeout");
        Session session = javaMailSender.getSession();
        // Match JavaMailSenderImpl's transport selection, including a supplied session's protocol.
        String protocol = javaMailSender.getProtocol();
        if (protocol == null) {
            protocol = Objects.requireNonNullElse(session.getProperty("mail.transport.protocol"),
                    JavaMailSenderImpl.DEFAULT_PROTOCOL);
        }
        requireSupportedTransport(session, protocol);

        Properties mailProperties = session.getProperties();
        String prefix = "mail." + protocol + ".";
        mailProperties.setProperty(prefix + "connectiontimeout",
                Long.toString(smtpProperties.connectionTimeout().toMillis()));
        mailProperties.setProperty(prefix + "timeout", Long.toString(smtpProperties.readTimeout().toMillis()));
        mailProperties.setProperty(prefix + "writetimeout", Long.toString(smtpProperties.writeTimeout().toMillis()));
    }

    private void requireSupportedTransport(Session session, String protocol) {
        String transportClass = switch (protocol) {
            case "smtp" -> "org.eclipse.angus.mail.smtp.SMTPTransport";
            case "smtps" -> "org.eclipse.angus.mail.smtp.SMTPSSLTransport";
            default -> throw new IllegalStateException("SMTP notification delivery requires protocol smtp or smtps. "
                    + "Check spring.mail.protocol or the supplied mail sender and its mail.transport.protocol setting");
        };
        String message = "SMTP notification delivery requires the built-in Angus Mail transport for the selected "
                + "protocol. Check the mail session's provider configuration or supply a custom NotificationSender";
        try {
            Provider provider = session.getProvider(protocol);
            if (provider.getType() != Provider.Type.TRANSPORT || !transportClass.equals(provider.getClassName())) {
                throw new IllegalStateException(message);
            }
        } catch (NoSuchProviderException exception) {
            throw new IllegalStateException(message);
        }
    }

    private void requireShorterThanClaim(java.time.Duration timeout, java.time.Duration claimDuration, String name) {
        if (timeout.compareTo(claimDuration) >= 0) {
            throw new IllegalStateException("SMTP " + name + " must be shorter than notification claimDuration");
        }
    }

    @Bean
    @ConditionalOnMissingBean(NotificationSender.class)
    NoopNotificationSender noopNotificationSender(NotificationDeliveryProperties deliveryProperties) {
        if (deliveryProperties.enabled()) {
            throw new IllegalStateException(
                    "Notification delivery is enabled but no delivery transport is configured");
        }
        return new NoopNotificationSender();
    }
}
