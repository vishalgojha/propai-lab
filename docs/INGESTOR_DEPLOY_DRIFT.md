# Ingestor deploy drift (2026-11-30)

The live WhatsApp ingestor (Coolify app "Ingestor", PropAI Labs) was last deployed on 2026-11-26 from commit `b14c093`. Auto-deploy for it is off (capture deploys are manual).

`main` is ahead of that deploy for `services/whatsmeow-ingestor`:

- `7392282d`, `4766f1ba`, `54051a92` (2026-11-29): remove broker direct-message capture. Not deployed. It would stop the opt-in broker-contact capture approved on 2026-11-26 (see the groups-only decision record). Its authorising instruction is not recorded in the user's channel history. It needs the user's explicit decision before it ships.
- Pairing-code gate commits (default off): optional fixed pairing code limited to an allowlisted workspace broker id AND phone number.

Warning for future deploys: redeploying the ingestor from `main` ships the direct-message removal too. To ship only the pairing patch, deploy the branch `ingestor-pairing-patch` (b14c093 plus the pairing commits), then return the app to `main` only after the direct-message decision.

Tests: four ingestor tests need a local Postgres (`/tmp/propai-pairing-pg-socket:55441`) and fail without it. `TestHistorySyncAcceptsOnlyDirectChats` has a stale expectation (history import is intentionally disabled) and fails at `b14c093` as well.

## Deployed state after the pairing-gate rollout (2026-11-30 00:42 IST)

- Coolify ingestor app (egn4dqsw3xxmhb9noorm85do) now deploys branch `ingestor-pairing-patch`
  pinned to commit c7fabc1946d95def60a4e68b5f9a74dc0372a1a0 (b14c093 plus the pairing gate,
  no DM-removal commits). Do not repoint it at `main` until the DM-removal decision is made.
- Env: PAIRING_CUSTOM_CODE, PAIRING_CUSTOM_CODE_PHONES (one owner number) and
  PAIRING_CUSTOM_CODE_BROKERS (one owner broker id). Remove them to turn the gate off.
- "Consistent Container Names" is ON for this app. The ingestor is a singleton (service lock),
  so a rolling update starts a second container that cannot take the lock and Coolify rolls
  back. With the setting on, Coolify stops the old container first. A redeploy therefore
  causes a short capture gap (about a minute, sessions restore from stored credentials).
- If a redeploy ever leaves two containers (one timestamp-named), stop the app and redeploy.
  In the Stop dialog, untick "Run Docker Cleanup" (it removes unused images).
- Rollback: set the Git source SHA to b14c093421759cad765c1f9ca0f9bafbf4f9db92 on branch main,
  remove the three PAIRING_* env vars, redeploy.
