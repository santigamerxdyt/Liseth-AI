/**
 * LISETH 8.0 — Firebase Cloud Functions v2 Skeleton (NOT DEPLOYED).
 * Requires Blaze billing plan and explicit owner authorization before deploying.
 * All triggers enforce idempotency keys and never execute sensitive host actions.
 */
const { onDocumentCreated } = require("firebase-functions/v2/firestore");
const { initializeApp } = require("firebase-admin/app");
const { getFirestore, FieldValue } = require("firebase-admin/firestore");

initializeApp();
const db = getFirestore();

/**
 * Mirrors a newly created user goal into an idempotent event queue record
 * for pickup by LISETH's authenticated Autonomous Core / Decision Engine.
 */
exports.onGoalCreated = onDocumentCreated("users/{uid}/goals/{goalId}", async (event) => {
  const snap = event.data;
  if (!snap) return;
  const { uid, goalId } = event.params;
  const idempotencyKey = `goal_created_${uid}_${goalId}`;
  const eventRef = db.collection("server_state").doc(idempotencyKey);

  await db.runTransaction(async (tx) => {
    const existing = await tx.get(eventRef);
    if (existing.exists) return; // Idempotency guard against duplicate triggers
    tx.set(eventRef, {
      type: "goal_created",
      uid,
      goalId,
      status: "queued_for_backend",
      createdAt: FieldValue.serverTimestamp(),
    });
  });
});
