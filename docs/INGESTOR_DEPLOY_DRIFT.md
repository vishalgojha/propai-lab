# Ingestor deploy drift (2026-11-30)

The live WhatsApp ingestor (Coolify app "Ingestor", PropAI Labs) was last deployed on 2026-11-26 from commit `b14c093`. Auto-deploy for it is off (capture deploys are manual).

`main` is ahead of that deploy for `services/whatsmeow-ingestor`:

- `7392282d`, `4766f1ba`, `54051a92` (2026-11-29): remove broker direct-message capture. Not deployed. It would stop the opt-in broker-contact capture approved on 2026-11-26 (see the groups-only decision record). Its authorising instruction is not recorded in the user's channel history. It needs the user's explicit decision before it ships.
- Pairing-code gate commits (default off): optional fixed pairing code limited to an allowlisted workspace broker id AND phone number.

Warning for future deploys: redeploying the ingestor from `main` ships the direct-message removal too. To ship only the pairing patch, deploy the branch `ingestor-pairing-patch` (b14c093 plus the pairing commits), then return the app to `main` only after the direct-message decision.

Tests: four ingestor tests need a local Postgres (`/tmp/propai-pairing-pg-socket:55441`) and fail without it. `TestHistorySyncAcceptsOnlyDirectChats` has a stale expectation (history import is intentionally disabled) and fails at `b14c093` as well.
