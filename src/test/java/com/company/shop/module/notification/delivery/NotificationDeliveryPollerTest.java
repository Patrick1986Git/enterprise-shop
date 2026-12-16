package com.company.shop.module.notification.delivery;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import java.time.Duration;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.TaskScheduler;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.concurrent.ConcurrentTaskScheduler;

@ExtendWith(MockitoExtension.class)
class NotificationDeliveryPollerTest {

    @Mock
    private NotificationDeliveryProcessor notificationDeliveryProcessor;

    private NotificationDeliveryProperties properties;
    private NotificationDeliveryPoller poller;

    @BeforeEach
    void setUp() {
        properties = new NotificationDeliveryProperties();
        poller = new NotificationDeliveryPoller(notificationDeliveryProcessor, properties);
    }

    @Test
    void processPendingNotifications_shouldNotProcessWhenDisabled() {
        properties.setEnabled(false);

        poller.processPendingNotifications();

        verifyNoInteractions(notificationDeliveryProcessor);
    }

    @Test
    void processPendingNotifications_shouldProcessWhenEnabled() {
        properties.setEnabled(true);
        when(notificationDeliveryProcessor.processPendingBatch(properties.batchSize()))
                .thenReturn(new NotificationDeliveryResult(1, 0));

        poller.processPendingNotifications();

        verify(notificationDeliveryProcessor).processPendingBatch(properties.batchSize());
    }

    @Test
    void processPendingNotifications_shouldPassConfiguredBatchSizeWhenEnabled() {
        properties.setEnabled(true);
        properties.setBatchSize(7);
        when(notificationDeliveryProcessor.processPendingBatch(7)).thenReturn(new NotificationDeliveryResult(1, 0));

        poller.processPendingNotifications();

        verify(notificationDeliveryProcessor).processPendingBatch(7);
    }

    @Test
    void processPendingNotifications_shouldHandleEmptyResultWithoutError() {
        properties.setEnabled(true);
        when(notificationDeliveryProcessor.processPendingBatch(properties.batchSize()))
                .thenReturn(new NotificationDeliveryResult(0, 0));

        poller.processPendingNotifications();

        verify(notificationDeliveryProcessor).processPendingBatch(properties.batchSize());
    }

    @ParameterizedTest
    @CsvSource({
            "PT0.000000001S, 1",
            "5, 5000000",
            "PT2562047H47M16.854775807S, 9223372036854775807"
    })
    void scheduling_shouldPassConfiguredNanosecondsToSpringScheduler(String configuredDelay, long expectedNanos) {
        ScheduledExecutorService executor = mock(ScheduledExecutorService.class);
        new ApplicationContextRunner()
                .withUserConfiguration(SchedulingTestConfiguration.class)
                .withBean(NotificationDeliveryProcessor.class, () -> notificationDeliveryProcessor)
                .withBean(NotificationDeliveryPoller.class)
                .withBean(TaskScheduler.class, () -> new ConcurrentTaskScheduler(executor))
                .withPropertyValues("app.notification.delivery.fixed-delay=" + configuredDelay)
                .run(context -> {
                    assertThat(context.getBean(NotificationDeliveryProperties.class).fixedDelay())
                            .isEqualTo(Duration.ofNanos(expectedNanos));
                    verify(executor).scheduleWithFixedDelay(any(Runnable.class), anyLong(),
                            eq(expectedNanos), eq(TimeUnit.NANOSECONDS));
                    verifyNoInteractions(notificationDeliveryProcessor);
                });
    }

    @Configuration(proxyBeanMethods = false)
    @EnableScheduling
    @EnableConfigurationProperties(NotificationDeliveryProperties.class)
    static class SchedulingTestConfiguration {
    }
}
