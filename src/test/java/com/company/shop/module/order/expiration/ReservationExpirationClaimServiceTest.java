package com.company.shop.module.order.expiration;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatIllegalStateException;
import static org.mockito.Mockito.*;

import java.time.Duration;
import java.time.Instant;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

@ExtendWith(MockitoExtension.class)
class ReservationExpirationClaimServiceTest {
    private static final Instant NOW = Instant.parse("2026-08-17T12:00:00Z");
    private static final Duration UNREPRESENTABLE_DELAY =
            Duration.between(NOW, Instant.parse("+294276-12-31T23:59:59.999999500Z"));
    private static final UUID WORK_ID = UUID.fromString("00000000-0000-0000-0000-000000000071");
    private static final UUID ORDER_ID = UUID.fromString("00000000-0000-0000-0000-000000000072");
    @Mock ReservationExpirationWorkRepository repository;
    private ReservationExpirationProperties properties;
    private ReservationExpirationClaimService service;

    @BeforeEach
    void setUp() {
        properties = new ReservationExpirationProperties();
        service = new ReservationExpirationClaimService(repository, properties);
        lenient().when(repository.findCurrentTimestamp()).thenReturn(NOW);
    }

    @Test
    void retry_shouldReportExhaustionAndPersistExactFailureTime() {
        ReservationExpirationWork work = new ReservationExpirationWork(ORDER_ID, NOW.minusSeconds(60));
        UUID token = work.claim(NOW.minusSeconds(30), NOW.plusSeconds(30));
        ReservationExpirationClaim claim = new ReservationExpirationClaim(WORK_ID, ORDER_ID, token);
        properties.setMaxAttempts(1);
        when(repository.findByIdForUpdate(WORK_ID)).thenReturn(Optional.of(work));

        boolean exhausted = service.retry(claim, "provider unavailable");

        assertThat(exhausted).isTrue();
        assertThat(work.getStatus()).isEqualTo(ReservationExpirationWorkStatus.FAILED);
        assertThat(work.getFailedAt()).isEqualTo(NOW);
        assertThat(work.getNextAttemptAt()).isEqualTo(NOW.plus(properties.retryDelay()));
    }

    @Test
    void retry_shouldReportScheduledRetryBeforeBudgetIsExhausted() {
        ReservationExpirationWork work = new ReservationExpirationWork(ORDER_ID, NOW.minusSeconds(60));
        UUID token = work.claim(NOW.minusSeconds(30), NOW.plusSeconds(30));
        ReservationExpirationClaim claim = new ReservationExpirationClaim(WORK_ID, ORDER_ID, token);
        when(repository.findByIdForUpdate(WORK_ID)).thenReturn(Optional.of(work));

        assertThat(service.retry(claim, "provider unavailable")).isFalse();
        assertThat(work.getStatus()).isEqualTo(ReservationExpirationWorkStatus.PENDING);
    }

    @Test
    void retry_shouldStartDelayFromDatabaseTimeSampledAfterLockAcquisition() {
        Instant finalizationTime = NOW.plusSeconds(45);
        ReservationExpirationWork work = new ReservationExpirationWork(ORDER_ID, NOW.minusSeconds(60));
        UUID token = work.claim(NOW.minusSeconds(30), NOW.plusSeconds(30));
        ReservationExpirationClaim claim = new ReservationExpirationClaim(WORK_ID, ORDER_ID, token);
        when(repository.findByIdForUpdate(WORK_ID)).thenReturn(Optional.of(work));
        when(repository.findCurrentTimestamp()).thenReturn(finalizationTime);

        service.retry(claim, "provider unavailable");

        var ordered = inOrder(repository);
        ordered.verify(repository).findByIdForUpdate(WORK_ID);
        ordered.verify(repository).findCurrentTimestamp();
        assertThat(work.getNextAttemptAt()).isEqualTo(finalizationTime.plus(properties.retryDelay()));
    }

    @Test
    void retry_shouldReturnFalseWhenWorkWasAlreadyRemoved() {
        ReservationExpirationClaim claim = new ReservationExpirationClaim(WORK_ID, ORDER_ID, UUID.randomUUID());
        when(repository.findByIdForUpdate(WORK_ID)).thenReturn(Optional.empty());

        assertThat(service.retry(claim, "provider unavailable")).isFalse();
    }

    @ParameterizedTest(name = "unrepresentable effective deadline = {0}")
    @ValueSource(booleans = {false, true})
    void retry_shouldRejectStaleTokenBeforeValidatingDeadline(boolean unrepresentable) {
        Instant nextAttemptAt = NOW.minusSeconds(60);
        ReservationExpirationWork work = new ReservationExpirationWork(ORDER_ID, nextAttemptAt);
        UUID staleToken = work.claim(NOW.minusSeconds(30), NOW.minusSeconds(1));
        Instant claimUntil = NOW.plusSeconds(30);
        UUID currentToken = work.claim(NOW, claimUntil);
        ReservationExpirationClaim staleClaim = new ReservationExpirationClaim(WORK_ID, ORDER_ID, staleToken);
        if (unrepresentable) {
            properties.setRetryDelay(UNREPRESENTABLE_DELAY);
        }
        when(repository.findByIdForUpdate(WORK_ID)).thenReturn(Optional.of(work));

        assertThatIllegalStateException().isThrownBy(() -> service.retry(staleClaim, "stale retry"))
                .withMessage("Expiration claim is no longer owned");
        assertThat(work.getStatus()).isEqualTo(ReservationExpirationWorkStatus.CLAIMED);
        assertThat(work.getClaimToken()).isEqualTo(currentToken);
        assertThat(work.getClaimUntil()).isEqualTo(claimUntil);
        assertThat(work.getNextAttemptAt()).isEqualTo(nextAttemptAt);
        assertThat(work.getAttempts()).isEqualTo(2);
        assertThat(work.getLastError()).isNull();
        assertThat(work.getFailedAt()).isNull();
    }

    @Test
    void retry_shouldRejectClearedOwnershipBeforeValidatingDeadline() {
        Instant nextAttemptAt = NOW.minusSeconds(60);
        ReservationExpirationWork work = new ReservationExpirationWork(ORDER_ID, nextAttemptAt);
        UUID token = work.claim(NOW.minusSeconds(30), NOW.plusSeconds(30));
        Instant completedAt = NOW.minusSeconds(1);
        work.complete(token, completedAt);
        ReservationExpirationClaim claim = new ReservationExpirationClaim(WORK_ID, ORDER_ID, token);
        properties.setRetryDelay(UNREPRESENTABLE_DELAY);
        when(repository.findByIdForUpdate(WORK_ID)).thenReturn(Optional.of(work));

        assertThatIllegalStateException().isThrownBy(() -> service.retry(claim, "late retry"))
                .withMessage("Expiration claim is no longer owned");
        assertThat(work.getStatus()).isEqualTo(ReservationExpirationWorkStatus.COMPLETED);
        assertThat(work.getClaimToken()).isNull();
        assertThat(work.getClaimUntil()).isNull();
        assertThat(work.getNextAttemptAt()).isEqualTo(nextAttemptAt);
        assertThat(work.getAttempts()).isOne();
        assertThat(work.getLastError()).isNull();
        assertThat(work.getFailedAt()).isNull();
        assertThat(work.getCompletedAt()).isEqualTo(completedAt);
    }

    @Test
    void retry_shouldRejectUnrepresentableDeadlineBeforeMutatingTheClaim() {
        Instant nextAttemptAt = NOW.minusSeconds(60);
        ReservationExpirationWork work = new ReservationExpirationWork(ORDER_ID, nextAttemptAt);
        Instant claimUntil = NOW.plusSeconds(30);
        UUID token = work.claim(NOW.minusSeconds(30), claimUntil);
        ReservationExpirationClaim claim = new ReservationExpirationClaim(WORK_ID, ORDER_ID, token);
        properties.setRetryDelay(UNREPRESENTABLE_DELAY);
        properties.setMaxAttempts(1);
        when(repository.findByIdForUpdate(WORK_ID)).thenReturn(Optional.of(work));

        assertThatIllegalStateException().isThrownBy(() -> service.retry(claim, "provider unavailable"))
                .withMessageContaining("app.order.reservation-expiration.retry-delay");
        assertThat(work.getStatus()).isEqualTo(ReservationExpirationWorkStatus.CLAIMED);
        assertThat(work.getClaimToken()).isEqualTo(token);
        assertThat(work.getClaimUntil()).isEqualTo(claimUntil);
        assertThat(work.getNextAttemptAt()).isEqualTo(nextAttemptAt);
        assertThat(work.getAttempts()).isOne();
        assertThat(work.getLastError()).isNull();
        assertThat(work.getFailedAt()).isNull();
    }

    @Test
    void claim_shouldRejectUnrepresentableDeadlineBeforeTakingOwnership() {
        ReservationExpirationWork work = new ReservationExpirationWork(ORDER_ID, NOW.minusSeconds(60));
        properties.setClaimLease(UNREPRESENTABLE_DELAY);
        when(repository.findClaimableForUpdate(WORK_ID)).thenReturn(Optional.of(work));

        assertThatIllegalStateException().isThrownBy(() -> service.claim(WORK_ID))
                .withMessageContaining("app.order.reservation-expiration.claim-lease");
        assertThat(work.getStatus()).isEqualTo(ReservationExpirationWorkStatus.PENDING);
        assertThat(work.getClaimToken()).isNull();
        assertThat(work.getClaimUntil()).isNull();
        assertThat(work.getAttempts()).isZero();
    }

    @Test
    void claim_shouldFailExpiredClaimWhenAutomaticBudgetIsExhausted() {
        ReservationExpirationWork work = new ReservationExpirationWork(ORDER_ID, NOW.minusSeconds(60));
        work.claim(NOW.minusSeconds(60), NOW.minusSeconds(1));
        properties.setMaxAttempts(1);
        when(repository.findClaimableForUpdate(WORK_ID)).thenReturn(Optional.of(work));

        assertThat(service.claim(WORK_ID)).isEmpty();
        assertThat(work.getStatus()).isEqualTo(ReservationExpirationWorkStatus.FAILED);
        assertThat(work.getAttempts()).isOne();
        assertThat(work.getClaimToken()).isNull();
        assertThat(work.getClaimUntil()).isNull();
        assertThat(work.getFailedAt()).isEqualTo(NOW);
        assertThat(work.getLastError()).isEqualTo(ReservationExpirationClaimService.EXPIRED_CLAIM_BUDGET_EXHAUSTED);
    }

    @Test
    void claim_shouldStartLeaseFromDatabaseTimeSampledAfterClaimLockAcquisition() {
        Instant claimTime = NOW.plusSeconds(45);
        ReservationExpirationWork work = new ReservationExpirationWork(ORDER_ID, NOW.minusSeconds(60));
        when(repository.findClaimableForUpdate(WORK_ID)).thenReturn(Optional.of(work));
        when(repository.findCurrentTimestamp()).thenReturn(claimTime);

        assertThat(service.claim(WORK_ID)).isPresent();

        var ordered = inOrder(repository);
        ordered.verify(repository).findClaimableForUpdate(WORK_ID);
        ordered.verify(repository).findCurrentTimestamp();
        assertThat(work.getClaimUntil()).isEqualTo(claimTime.plus(properties.claimLease()));
    }

    @Test
    void claim_shouldAllowOneAdditionalAttemptAfterAdminRecovery() {
        ReservationExpirationWork work = new ReservationExpirationWork(ORDER_ID, NOW.minusSeconds(60));
        UUID oldToken = work.claim(NOW.minusSeconds(60), NOW.minusSeconds(30));
        work.retry(oldToken, NOW.minusSeconds(20), NOW.minusSeconds(10), "provider unavailable", 1);
        work.requeueFailed(NOW.minusSeconds(5), "admin@example.com");
        properties.setMaxAttempts(1);
        when(repository.findClaimableForUpdate(WORK_ID)).thenReturn(Optional.of(work));

        assertThat(service.claim(WORK_ID)).isPresent();
        assertThat(work.getAttempts()).isEqualTo(2);
        assertThat(work.getRecoveryCount()).isOne();
    }

    @Test
    void claim_shouldFailCrashedAdminRecoveryAttemptAfterItsLeaseExpires() {
        ReservationExpirationWork work = new ReservationExpirationWork(ORDER_ID, NOW.minusSeconds(60));
        UUID oldToken = work.claim(NOW.minusSeconds(90), NOW.minusSeconds(80));
        work.retry(oldToken, NOW.minusSeconds(70), NOW.minusSeconds(60), "provider unavailable", 1);
        work.requeueFailed(NOW.minusSeconds(50), "admin@example.com");
        work.claim(NOW.minusSeconds(40), NOW.minusSeconds(1));
        properties.setMaxAttempts(1);
        when(repository.findClaimableForUpdate(WORK_ID)).thenReturn(Optional.of(work));

        assertThat(service.claim(WORK_ID)).isEmpty();
        assertThat(work.getStatus()).isEqualTo(ReservationExpirationWorkStatus.FAILED);
        assertThat(work.getAttempts()).isEqualTo(2);
        assertThat(work.getRecoveryCount()).isOne();
    }
}
