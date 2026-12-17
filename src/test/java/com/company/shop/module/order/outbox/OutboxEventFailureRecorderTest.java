package com.company.shop.module.order.outbox;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatIllegalStateException;
import static org.mockito.Mockito.inOrder;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.time.Duration;
import java.time.Instant;
import java.util.Optional;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.InOrder;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

@ExtendWith(MockitoExtension.class)
class OutboxEventFailureRecorderTest {

    private static final Instant ATTEMPT_TIME = Instant.parse("2026-09-07T12:00:00Z");
    private static final Instant NEAR_TIMESTAMP_LIMIT = Instant.parse("+294276-12-31T23:59:59.999998Z");

    @Mock
    private OutboxEventRepository outboxEventRepository;

    private OutboxProcessingProperties properties;
    private OutboxEventFailureRecorder recorder;

    @BeforeEach
    void setUp() {
        properties = new OutboxProcessingProperties();
        properties.setRetryDelay(Duration.ofSeconds(30));
        recorder = new OutboxEventFailureRecorder(outboxEventRepository, properties);
    }

    @Test
    void recordRetryableFailure_shouldScheduleRetryBeforeMaxAttempts() {
        UUID eventId = UUID.randomUUID();
        OutboxEvent event = pendingEvent();
        when(outboxEventRepository.findDuePendingByIdForUpdateSkipLocked(eventId)).thenReturn(Optional.of(event));
        when(outboxEventRepository.findCurrentTimestamp()).thenReturn(ATTEMPT_TIME);

        OutboxEventProcessingOutcome outcome = recorder.recordRetryableFailure(eventId, new IllegalStateException("handler failed"));

        assertThat(outcome).isEqualTo(OutboxEventProcessingOutcome.FAILED);
        assertThat(event.getStatus()).isEqualTo(OutboxEventStatus.PENDING);
        assertThat(event.getAttempts()).isEqualTo(1);
        assertThat(event.getLastError()).isEqualTo("handler failed");
        assertThat(event.getLastAttemptAt()).isEqualTo(ATTEMPT_TIME);
        assertThat(event.getNextAttemptAt()).isEqualTo(ATTEMPT_TIME.plusSeconds(30));
        assertThat(event.getDeadLetterReason()).isNull();
        InOrder calls = inOrder(outboxEventRepository);
        calls.verify(outboxEventRepository).findDuePendingByIdForUpdateSkipLocked(eventId);
        calls.verify(outboxEventRepository).findCurrentTimestamp();
        calls.verifyNoMoreInteractions();
    }

    @Test
    void recordRetryableFailure_shouldAcceptLastRoundableDeadline() {
        UUID eventId = UUID.randomUUID();
        OutboxEvent event = pendingEvent();
        properties.setRetryDelay(Duration.ofNanos(1_499));
        when(outboxEventRepository.findDuePendingByIdForUpdateSkipLocked(eventId)).thenReturn(Optional.of(event));
        when(outboxEventRepository.findCurrentTimestamp()).thenReturn(NEAR_TIMESTAMP_LIMIT);

        assertThat(recorder.recordRetryableFailure(eventId, new IllegalStateException("handler failed")))
                .isEqualTo(OutboxEventProcessingOutcome.FAILED);

        assertThat(event.getLastAttemptAt()).isEqualTo(NEAR_TIMESTAMP_LIMIT);
        assertThat(event.getNextAttemptAt()).isEqualTo(Instant.parse("+294276-12-31T23:59:59.999999499Z"));
    }

    @Test
    void recordRetryableFailure_shouldRejectDeadlineThatRoundsOutsideTimestampRangeBeforeMutation() {
        UUID eventId = UUID.randomUUID();
        OutboxEvent event = pendingEvent();
        properties.setRetryDelay(Duration.ofNanos(1_500));
        when(outboxEventRepository.findDuePendingByIdForUpdateSkipLocked(eventId)).thenReturn(Optional.of(event));
        when(outboxEventRepository.findCurrentTimestamp()).thenReturn(NEAR_TIMESTAMP_LIMIT);

        assertThatIllegalStateException()
                .isThrownBy(() -> recorder.recordRetryableFailure(eventId, new IllegalStateException("handler failed")))
                .withMessageContaining("app.outbox.processing.retry-delay")
                .withMessageContaining("finite PostgreSQL timestamp range");

        assertThat(event.getStatus()).isEqualTo(OutboxEventStatus.PENDING);
        assertThat(event.getAttempts()).isZero();
        assertThat(event.getLastAttemptAt()).isNull();
        assertThat(event.getNextAttemptAt()).isNull();
        assertThat(event.getLastError()).isNull();
    }

    @Test
    void recordRetryableFailure_shouldDeadLetterAtMaxAttempts() {
        UUID eventId = UUID.randomUUID();
        OutboxEvent event = pendingEvent();
        event.scheduleRetry("first", ATTEMPT_TIME.minusSeconds(120), ATTEMPT_TIME.minusSeconds(90));
        event.scheduleRetry("second", ATTEMPT_TIME.minusSeconds(90), ATTEMPT_TIME.minusSeconds(60));
        when(outboxEventRepository.findDuePendingByIdForUpdateSkipLocked(eventId)).thenReturn(Optional.of(event));
        when(outboxEventRepository.findCurrentTimestamp()).thenReturn(NEAR_TIMESTAMP_LIMIT);

        OutboxEventProcessingOutcome outcome = recorder.recordRetryableFailure(eventId, new IllegalStateException("final failure"));

        assertThat(outcome).isEqualTo(OutboxEventProcessingOutcome.FAILED);
        assertThat(event.getStatus()).isEqualTo(OutboxEventStatus.DEAD_LETTER);
        assertThat(event.getAttempts()).isEqualTo(3);
        assertThat(event.getLastError()).isEqualTo("final failure");
        assertThat(event.getDeadLetterReason()).isEqualTo("Max attempts exceeded");
        assertThat(event.getNextAttemptAt()).isNull();
        assertThat(event.getLastAttemptAt()).isEqualTo(NEAR_TIMESTAMP_LIMIT);
    }

    @Test
    void recordNonRetryableFailure_shouldDeadLetterImmediately() {
        UUID eventId = UUID.randomUUID();
        OutboxEvent event = pendingEvent();
        when(outboxEventRepository.findDuePendingByIdForUpdateSkipLocked(eventId)).thenReturn(Optional.of(event));
        when(outboxEventRepository.findCurrentTimestamp()).thenReturn(NEAR_TIMESTAMP_LIMIT);

        OutboxEventProcessingOutcome outcome = recorder.recordNonRetryableFailure(
                eventId,
                new NonRetryableOutboxEventException("bad payload"));

        assertThat(outcome).isEqualTo(OutboxEventProcessingOutcome.FAILED);
        assertThat(event.getStatus()).isEqualTo(OutboxEventStatus.DEAD_LETTER);
        assertThat(event.getAttempts()).isEqualTo(1);
        assertThat(event.getLastError()).isEqualTo("bad payload");
        assertThat(event.getDeadLetterReason()).isEqualTo("Non-retryable processing failure");
        assertThat(event.getLastAttemptAt()).isEqualTo(NEAR_TIMESTAMP_LIMIT);
        assertThat(event.getNextAttemptAt()).isNull();
    }

    @Test
    void recordFailure_shouldSkipAfterAnotherProcessorChangedEvent() {
        UUID eventId = UUID.randomUUID();
        when(outboxEventRepository.findDuePendingByIdForUpdateSkipLocked(eventId)).thenReturn(Optional.empty());

        OutboxEventProcessingOutcome outcome = recorder.recordRetryableFailure(eventId, new IllegalStateException("failed"));

        assertThat(outcome).isEqualTo(OutboxEventProcessingOutcome.SKIPPED);
        verify(outboxEventRepository, never()).findCurrentTimestamp();
    }

    private OutboxEvent pendingEvent() {
        return OutboxEvent.pending("Order", UUID.randomUUID(), "OrderPlaced", "{}");
    }
}
