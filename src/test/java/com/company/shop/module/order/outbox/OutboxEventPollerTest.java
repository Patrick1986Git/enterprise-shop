package com.company.shop.module.order.outbox;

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
class OutboxEventPollerTest {

    @Mock
    private OutboxEventProcessor outboxEventProcessor;

    private OutboxProcessingProperties properties;
    private OutboxEventPoller poller;

    @BeforeEach
    void setUp() {
        properties = new OutboxProcessingProperties();
        poller = new OutboxEventPoller(outboxEventProcessor, properties);
    }

    @Test
    void processPendingOutboxEvents_shouldNotProcessWhenDisabled() {
        properties.setEnabled(false);

        poller.processPendingOutboxEvents();

        verifyNoInteractions(outboxEventProcessor);
    }

    @Test
    void processPendingOutboxEvents_shouldProcessWithConfiguredBatchSizeWhenEnabled() {
        properties.setEnabled(true);
        properties.setBatchSize(7);
        when(outboxEventProcessor.processPendingBatch(7)).thenReturn(new OutboxEventProcessingResult(1, 0));

        poller.processPendingOutboxEvents();

        verify(outboxEventProcessor).processPendingBatch(7);
    }

    @Test
    void processPendingOutboxEvents_shouldHandleEmptyResultWithoutError() {
        properties.setEnabled(true);
        when(outboxEventProcessor.processPendingBatch(properties.batchSize()))
                .thenReturn(new OutboxEventProcessingResult(0, 0));

        poller.processPendingOutboxEvents();

        verify(outboxEventProcessor).processPendingBatch(properties.batchSize());
    }

    @ParameterizedTest
    @CsvSource({
            ", 10000000000",
            "1ns, 1",
            "5, 5000000",
            "PT2562047H47M16.854775807S, 9223372036854775807"
    })
    void scheduling_shouldPassBoundDelayToExecutor(String configuredDelay, long expectedNanos) {
        ScheduledExecutorService executor = mock(ScheduledExecutorService.class);
        ApplicationContextRunner contextRunner = new ApplicationContextRunner()
                .withUserConfiguration(SchedulingTestConfiguration.class)
                .withBean(OutboxEventProcessor.class, () -> outboxEventProcessor)
                .withBean(OutboxEventPoller.class)
                .withBean(TaskScheduler.class, () -> new ConcurrentTaskScheduler(executor));
        if (configuredDelay != null) {
            contextRunner = contextRunner.withPropertyValues("app.outbox.processing.fixed-delay=" + configuredDelay);
        }

        contextRunner.run(context -> {
            assertThat(context.getBean(OutboxProcessingProperties.class).fixedDelay())
                    .isEqualTo(Duration.ofNanos(expectedNanos));
            verify(executor).scheduleWithFixedDelay(any(Runnable.class), anyLong(),
                    eq(expectedNanos), eq(TimeUnit.NANOSECONDS));
            verifyNoInteractions(outboxEventProcessor);
        });
    }

    @Configuration(proxyBeanMethods = false)
    @EnableScheduling
    @EnableConfigurationProperties(OutboxProcessingProperties.class)
    static class SchedulingTestConfiguration {
    }
}
