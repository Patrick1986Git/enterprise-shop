package com.company.shop.module.notification.entity;

import java.time.Instant;
import java.util.UUID;

import com.company.shop.common.model.BaseEntity;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.EnumType;
import jakarta.persistence.Enumerated;
import jakarta.persistence.Table;

@Entity
@Table(name = "notifications")
public class Notification extends BaseEntity {

    @Column(name = "type", nullable = false, length = 80)
    private String type;

    @Column(name = "recipient", nullable = false, length = 255)
    private String recipient;

    @Column(name = "subject", nullable = false, length = 255)
    private String subject;

    @Column(name = "body", nullable = false, columnDefinition = "TEXT")
    private String body;

    @Enumerated(EnumType.STRING)
    @Column(name = "status", nullable = false, length = 40)
    private NotificationStatus status;

    @Column(name = "source_event_id")
    private UUID sourceEventId;

    @Column(name = "created_at", nullable = false, updatable = false)
    private Instant createdAt;

    @Column(name = "sent_at")
    private Instant sentAt;

    @Column(name = "attempts", nullable = false)
    private int attempts;

    @Column(name = "requeue_count", nullable = false)
    private int requeueCount;

    @Column(name = "last_requeued_at")
    private Instant lastRequeuedAt;

    @Column(name = "last_requeued_by", length = 255)
    private String lastRequeuedBy;

    @Column(name = "last_error", columnDefinition = "TEXT")
    private String lastError;

    @Column(name = "last_attempt_at")
    private Instant lastAttemptAt;

    @Column(name = "next_attempt_at")
    private Instant nextAttemptAt;

    @Column(name = "claim_token")
    private UUID claimToken;

    @Column(name = "claim_expires_at")
    private Instant claimExpiresAt;

    protected Notification() {
    }

    private Notification(
            String type,
            String recipient,
            String subject,
            String body,
            UUID sourceEventId,
            Instant createdAt) {
        this.type = requireText(type, "Notification type is required");
        this.recipient = requireText(recipient, "Notification recipient is required");
        this.subject = requireText(subject, "Notification subject is required");
        this.body = requireText(body, "Notification body is required");
        this.status = NotificationStatus.PENDING;
        this.sourceEventId = sourceEventId;
        this.createdAt = java.util.Objects.requireNonNull(createdAt, "Notification creation timestamp is required");
        this.attempts = 0;
    }

    public static Notification pending(String type, String recipient, String subject, String body, UUID sourceEventId) {
        return pending(type, recipient, subject, body, sourceEventId, Instant.now());
    }

    public static Notification pending(
            String type,
            String recipient,
            String subject,
            String body,
            UUID sourceEventId,
            Instant createdAt) {
        return new Notification(type, recipient, subject, body, sourceEventId, createdAt);
    }

    public void markSent(Instant completedAt) {
        Instant now = java.util.Objects.requireNonNull(completedAt, "Notification completion timestamp is required");
        status = NotificationStatus.SENT;
        sentAt = now;
        lastAttemptAt = now;
        lastError = null;
        nextAttemptAt = null;
    }

    public void claim(UUID token, Instant now, Instant expiresAt) {
        if (status != NotificationStatus.PENDING
                && !(status == NotificationStatus.PROCESSING && !claimExpiresAt.isAfter(now))) {
            throw new IllegalStateException("Notification is not eligible for delivery");
        }
        status = NotificationStatus.PROCESSING;
        claimToken = java.util.Objects.requireNonNull(token);
        claimExpiresAt = java.util.Objects.requireNonNull(expiresAt);
        attempts++;
        lastAttemptAt = now;
        nextAttemptAt = null;
    }

    public boolean finalizeSent(UUID token, Instant completedAt) {
        if (!ownsClaim(token)) return false;
        status = NotificationStatus.SENT;
        sentAt = java.util.Objects.requireNonNull(completedAt);
        lastError = null;
        nextAttemptAt = null;
        clearClaim();
        return true;
    }

    public boolean ownsClaim(UUID token) {
        return status == NotificationStatus.PROCESSING && claimToken != null && claimToken.equals(token);
    }

    public boolean hasAttemptsRemaining(int maxAttempts) {
        return attempts < maxAttempts;
    }

    public boolean finalizeFailed(UUID token, String errorMessage, int maxAttempts, Instant nextAttempt) {
        if (!ownsClaim(token)) return false;
        lastError = errorMessage;
        sentAt = null;
        if (hasAttemptsRemaining(maxAttempts)) {
            status = NotificationStatus.PENDING;
            nextAttemptAt = nextAttempt;
        } else {
            status = NotificationStatus.FAILED;
            nextAttemptAt = null;
        }
        clearClaim();
        return true;
    }

    private void clearClaim() {
        claimToken = null;
        claimExpiresAt = null;
    }

    public void markFailed(String errorMessage, Instant failedAt) {
        this.status = NotificationStatus.FAILED;
        this.lastError = errorMessage;
        this.sentAt = null;
        this.nextAttemptAt = null;
        this.lastAttemptAt = java.util.Objects.requireNonNull(failedAt, "Notification failure timestamp is required");
    }

    public void markDeliveryAttemptFailed(
            String errorMessage,
            int maxAttempts,
            Instant nextAttemptAt,
            Instant failedAt) {
        this.attempts += 1;
        this.lastAttemptAt = java.util.Objects.requireNonNull(failedAt, "Notification failure timestamp is required");
        this.lastError = errorMessage;
        this.sentAt = null;
        if (this.attempts >= maxAttempts) {
            this.status = NotificationStatus.FAILED;
            this.nextAttemptAt = null;
        } else {
            this.status = NotificationStatus.PENDING;
            this.nextAttemptAt = nextAttemptAt;
        }
    }

    public void requeueForDelivery(String requeuedBy) {
        this.status = NotificationStatus.PENDING;
        this.attempts = 0;
        this.lastError = null;
        this.sentAt = null;
        this.nextAttemptAt = null;
        this.lastAttemptAt = null;
        this.requeueCount += 1;
        this.lastRequeuedAt = Instant.now();
        this.lastRequeuedBy = requireText(requeuedBy, "Notification requeue actor is required").trim();
    }

    public String getType() {
        return type;
    }

    public String getRecipient() {
        return recipient;
    }

    public String getSubject() {
        return subject;
    }

    public String getBody() {
        return body;
    }

    public NotificationStatus getStatus() {
        return status;
    }

    public UUID getSourceEventId() {
        return sourceEventId;
    }

    public Instant getCreatedAt() {
        return createdAt;
    }

    public Instant getSentAt() {
        return sentAt;
    }

    public int getAttempts() {
        return attempts;
    }

    public int getRequeueCount() {
        return requeueCount;
    }

    public Instant getLastRequeuedAt() {
        return lastRequeuedAt;
    }

    public String getLastRequeuedBy() {
        return lastRequeuedBy;
    }

    public String getLastError() {
        return lastError;
    }

    public Instant getLastAttemptAt() {
        return lastAttemptAt;
    }

    public Instant getNextAttemptAt() {
        return nextAttemptAt;
    }

    public UUID getClaimToken() { return claimToken; }

    public Instant getClaimExpiresAt() { return claimExpiresAt; }

    private static String requireText(String value, String message) {
        if (value == null || value.isBlank()) {
            throw new IllegalArgumentException(message);
        }
        return value;
    }
}
