package com.company.shop.module.notification.delivery;

import static org.assertj.core.api.Assertions.assertThat;

import java.sql.Timestamp;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Primary;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;

import com.company.shop.module.notification.entity.Notification;
import com.company.shop.module.notification.entity.NotificationStatus;
import com.company.shop.module.notification.repository.NotificationRepository;
import com.company.shop.module.notification.service.NotificationService;
import com.company.shop.persistence.support.PostgresContainerSupport;

@SpringBootTest(properties = {
        "app.notification.delivery.claim-duration=PT300.000000499S",
        "app.notification.delivery.retry-delay=PT60.000000500S"
})
@ActiveProfiles("test")
class NotificationDeliveryConcurrencyIT extends PostgresContainerSupport {

    @Autowired
    private NotificationRepository repository;
    @Autowired
    private NotificationService notificationService;
    @Autowired
    private NotificationDeliveryProcessor processor;
    @Autowired
    private NotificationDeliveryTransactionalWorker transactionalWorker;
    @Autowired
    private NotificationDeliveryProperties properties;
    @Autowired
    private BlockingSender sender;
    @Autowired
    private JdbcTemplate jdbcTemplate;

    @BeforeEach
    void clean() {
        sender.reset();
        jdbcTemplate.update("DELETE FROM notification_admin_action_logs");
        jdbcTemplate.update("DELETE FROM notifications");
    }

    @Test
    void blockedExternalSend_shouldExposeCommittedClaimAndAllowUnrelatedProgress() throws Exception {
        Notification x = save("x@example.com");
        Notification y = save("y@example.com");
        jdbcTemplate.update("UPDATE notifications SET created_at = ? WHERE id = ?",
                Timestamp.from(Instant.now().minusSeconds(2)), x.getId());
        jdbcTemplate.update("UPDATE notifications SET created_at = ? WHERE id = ?",
                Timestamp.from(Instant.now().minusSeconds(1)), y.getId());
        sender.blockRecipient(x.getRecipient());

        CompletableFuture<NotificationDeliveryResult> workerA = CompletableFuture.supplyAsync(
                () -> processor.processPendingBatch(1));
        assertThat(sender.awaitBlocked()).isTrue();

        Map<String, Object> durableX = row(x.getId());
        assertThat(durableX.get("status")).isEqualTo("PROCESSING");
        assertThat(durableX.get("claim_token")).isNotNull();
        assertThat(durableX.get("claim_expires_at")).isNotNull();

        NotificationDeliveryResult workerB = processor.processPendingBatch(1);
        assertThat(workerB.sentCount()).isEqualTo(1);
        assertThat(row(y.getId()).get("status")).isEqualTo("SENT");
        assertThat(row(x.getId()).get("status")).isEqualTo("PROCESSING");
        assertThat(transactionalWorker.claimBatch(1)).isEmpty();

        sender.release();
        assertThat(workerA.get(10, TimeUnit.SECONDS).sentCount()).isEqualTo(1);
        assertThat(row(x.getId()).get("status")).isEqualTo("SENT");
    }

    @Test
    void blockedFirstSend_shouldNotPreclaimOrLaterResendSecondNotification() throws Exception {
        Notification x = save("batch-x@example.com");
        Notification y = save("batch-y@example.com");
        jdbcTemplate.update("UPDATE notifications SET created_at = ? WHERE id = ?",
                Timestamp.from(Instant.now().minusSeconds(2)), x.getId());
        jdbcTemplate.update("UPDATE notifications SET created_at = ? WHERE id = ?",
                Timestamp.from(Instant.now().minusSeconds(1)), y.getId());
        sender.blockRecipient(x.getRecipient());

        CompletableFuture<NotificationDeliveryResult> workerA = CompletableFuture.supplyAsync(
                () -> processor.processPendingBatch(2));
        assertThat(sender.awaitBlocked()).isTrue();

        assertThat(row(x.getId()).get("status")).isEqualTo("PROCESSING");
        assertThat(row(y.getId()).get("status")).isEqualTo("PENDING");
        assertThat(sender.sentRecipients()).doesNotContain(y.getRecipient());

        assertThat(processor.processPendingBatch(1).sentCount()).isEqualTo(1);
        assertThat(row(y.getId()).get("status")).isEqualTo("SENT");

        sender.release();
        assertThat(workerA.get(10, TimeUnit.SECONDS).sentCount()).isEqualTo(1);
        assertThat(sender.sentRecipients()).containsOnlyOnce(y.getRecipient());
    }

    @Test
    void expiredClaim_shouldBeReownedAndRejectBothStaleFinalizers() {
        Notification notification = save("recover@example.com");
        ClaimedNotification oldClaim = transactionalWorker.claimBatch(1).getFirst();
        jdbcTemplate.update("UPDATE notifications SET claim_expires_at = ? WHERE id = ?",
                Timestamp.from(databaseTime().minusSeconds(300)), notification.getId());

        ClaimedNotification newClaim = transactionalWorker.claimBatch(1).getFirst();

        assertThat(newClaim.token()).isNotEqualTo(oldClaim.token());
        Map<String, Object> recovered = row(notification.getId());
        assertThat(recovered.get("status")).isEqualTo("PROCESSING");
        assertThat(recovered.get("claim_token")).isEqualTo(newClaim.token());
        assertThat(((Number) recovered.get("attempts")).intValue()).isEqualTo(2);
        assertThat(((Timestamp) recovered.get("claim_expires_at")).toInstant()).isAfter(databaseTime());

        assertThat(transactionalWorker.finalizeSuccess(notification.getId(), oldClaim.token())).isFalse();
        assertThat(transactionalWorker.finalizeFailure(notification.getId(), oldClaim.token(), "stale")).isFalse();
        Map<String, Object> afterStaleFinalizers = row(notification.getId());
        assertThat(afterStaleFinalizers.get("status")).isEqualTo("PROCESSING");
        assertThat(afterStaleFinalizers.get("claim_token")).isEqualTo(newClaim.token());
        assertThat(afterStaleFinalizers.get("last_error")).isNull();

        assertThat(transactionalWorker.finalizeSuccess(notification.getId(), newClaim.token())).isTrue();
        Map<String, Object> finalized = row(notification.getId());
        assertThat(finalized.get("status")).isEqualTo("SENT");
        assertThat(finalized.get("claim_token")).isNull();
        assertThat(finalized.get("claim_expires_at")).isNull();
    }

    @Test
    void exhaustedExpiredClaim_shouldBecomeFailedWithoutAnotherSend() {
        Notification notification = save("exhausted@example.com");
        transactionalWorker.claimBatch(1);
        jdbcTemplate.update("UPDATE notifications SET attempts = ?, claim_expires_at = ? WHERE id = ?",
                properties.maxAttempts(), Timestamp.from(databaseTime().minusSeconds(300)), notification.getId());

        assertThat(transactionalWorker.claimBatch(1)).isEmpty();

        Map<String, Object> failed = row(notification.getId());
        assertThat(failed.get("status")).isEqualTo("FAILED");
        assertThat(failed.get("claim_token")).isNull();
        assertThat(failed.get("claim_expires_at")).isNull();
        assertThat(sender.sentRecipients()).isEmpty();
    }

    @Test
    void claimAndRetryTiming_shouldFollowPostgresDespiteSkewedApplicationClock() {
        Notification notification = save("database-time@example.com");
        Instant beforeClaim = databaseTime();

        ClaimedNotification claim = transactionalWorker.claimBatch(1).getFirst();
        Instant afterClaim = databaseTime();
        Map<String, Object> claimed = row(notification.getId());
        Instant lastAttemptAt = ((Timestamp) claimed.get("last_attempt_at")).toInstant();
        Instant claimExpiresAt = ((Timestamp) claimed.get("claim_expires_at")).toInstant();

        assertThat(lastAttemptAt).isBetween(beforeClaim, afterClaim);
        assertThat(claimExpiresAt).isEqualTo(lastAttemptAt.plusSeconds(300));
        assertThat(lastAttemptAt).isBefore(ClockSkewConfiguration.APPLICATION_TIME.minusSeconds(60));

        Instant beforeFailure = databaseTime();
        assertThat(transactionalWorker.finalizeFailure(notification.getId(), claim.token(), "retry")).isTrue();
        Instant afterFailure = databaseTime();
        Map<String, Object> retried = row(notification.getId());
        Instant nextAttemptAt = ((Timestamp) retried.get("next_attempt_at")).toInstant();

        Duration persistedRetryDelay = Duration.ofSeconds(60).plusNanos(1_000);
        assertThat(nextAttemptAt).isBetween(
                beforeFailure.plus(persistedRetryDelay), afterFailure.plus(persistedRetryDelay));
        assertThat(retried.get("status")).isEqualTo("PENDING");
        assertThat(retried.get("attempts")).isEqualTo(1);
        assertThat(retried.get("claim_token")).isNull();
        assertThat(transactionalWorker.claimBatch(1)).isEmpty();
    }

    @Test
    void finalProviderFailure_shouldCommitTerminalStateAndRejectFurtherFinalization() {
        Notification notification = save("final-failure@example.com");
        jdbcTemplate.update("UPDATE notifications SET attempts = ? WHERE id = ?",
                properties.maxAttempts() - 1, notification.getId());
        ClaimedNotification claim = transactionalWorker.claimBatch(1).getFirst();
        Object claimedAt = row(notification.getId()).get("last_attempt_at");

        assertThat(transactionalWorker.finalizeFailure(notification.getId(), claim.token(), "terminal")).isTrue();
        assertThat(transactionalWorker.finalizeSuccess(notification.getId(), claim.token())).isFalse();
        assertThat(transactionalWorker.claimBatch(1)).isEmpty();

        Map<String, Object> failed = row(notification.getId());
        assertThat(failed.get("status")).isEqualTo("FAILED");
        assertThat(failed.get("attempts")).isEqualTo(properties.maxAttempts());
        assertThat(failed.get("last_attempt_at")).isEqualTo(claimedAt);
        assertThat(failed.get("last_error")).isEqualTo("terminal");
        assertThat(failed.get("next_attempt_at")).isNull();
        assertThat(failed.get("claim_token")).isNull();
        assertThat(failed.get("claim_expires_at")).isNull();
    }

    @Test
    void creationAndIdempotentReplay_shouldUseAndPreservePostgresTime() {
        UUID sourceEventId = UUID.randomUUID();
        Instant beforeCreation = databaseTime();

        Notification created = notificationService.createOrderPlacedNotification(
                UUID.randomUUID(), "creation-time@example.com", java.math.BigDecimal.TEN, sourceEventId);
        repository.flush();
        Instant afterCreation = databaseTime();

        assertThat(created.getCreatedAt()).isBetween(beforeCreation, afterCreation);
        assertThat(created.getCreatedAt()).isBefore(ClockSkewConfiguration.APPLICATION_TIME.minusSeconds(60));
        assertThat(repository.findOldestActionableAt()).contains(created.getCreatedAt());
        assertThat(repository.findOldestActionableAgeSeconds()).isBetween(0.0, 10.0);

        Notification replayed = notificationService.createOrderPlacedNotification(
                UUID.randomUUID(), "ignored@example.com", java.math.BigDecimal.ONE, sourceEventId);

        assertThat(replayed.getId()).isEqualTo(created.getId());
        assertThat(replayed.getCreatedAt()).isEqualTo(created.getCreatedAt());
        assertThat(repository.count()).isOne();
    }

    private Notification save(String recipient) {
        return repository.saveAndFlush(Notification.pending("ORDER_PLACED_EMAIL", recipient, "Order placed",
                "Your order has been placed.", UUID.randomUUID()));
    }

    private Map<String, Object> row(UUID id) {
        return jdbcTemplate.queryForMap("""
                SELECT status, claim_token, claim_expires_at, attempts, last_error, last_attempt_at, next_attempt_at
                FROM notifications WHERE id = ?
                """, id);
    }

    private Instant databaseTime() {
        return jdbcTemplate.queryForObject("SELECT clock_timestamp()", Timestamp.class).toInstant();
    }

    @TestConfiguration
    static class SenderConfiguration {
        @Bean
        @Primary
        BlockingSender blockingSender() {
            return new BlockingSender();
        }
    }

    @TestConfiguration
    static class ClockSkewConfiguration {
        private static final Instant APPLICATION_TIME = Instant.parse("2099-01-01T00:00:00Z");

        @Bean
        @Primary
        Clock skewedApplicationClock() {
            return Clock.fixed(APPLICATION_TIME, ZoneOffset.UTC);
        }
    }

    static final class BlockingSender implements NotificationSender {
        private volatile String blockedRecipient;
        private volatile CountDownLatch entered;
        private volatile CountDownLatch release;
        private final java.util.concurrent.CopyOnWriteArrayList<String> sentRecipients =
                new java.util.concurrent.CopyOnWriteArrayList<>();

        void reset() {
            blockedRecipient = null;
            entered = new CountDownLatch(1);
            release = new CountDownLatch(1);
            sentRecipients.clear();
        }

        void blockRecipient(String recipient) {
            blockedRecipient = recipient;
        }

        boolean awaitBlocked() throws InterruptedException {
            return entered.await(10, TimeUnit.SECONDS);
        }

        void release() {
            release.countDown();
        }

        List<String> sentRecipients() {
            return List.copyOf(sentRecipients);
        }

        @Override
        public void send(Notification notification) {
            if (notification.getRecipient().equals(blockedRecipient)) {
                entered.countDown();
                try {
                    if (!release.await(10, TimeUnit.SECONDS)) {
                        throw new IllegalStateException("Timed out waiting to release deterministic sender");
                    }
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                    throw new IllegalStateException("Interrupted while waiting to release deterministic sender", ex);
                }
            }
            sentRecipients.add(notification.getRecipient());
        }
    }
}
