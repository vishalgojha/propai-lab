# pairing-proof

Isolated, single-shot test runner: does WhatsApp accept a fixed custom 8-character pairing code (PROPLIVE) through whatsmeow, and does the post-pair unlink work?

Not wired into production. Random codes in `services/whatsmeow-ingestor` are unchanged. Nothing here deploys, restarts or touches existing sessions. It uses its own throwaway sqlite store in a temp dir.

## Files
- `lifecycle.go`, `lifecycle_test.go`: the state machine and fake-client tests (stdlib only, run with `go test ./...`).
- `whatsmeow-test.patch`: test-only patch to the pinned whatsmeow (f376da267f95): `PairPhoneWithCode`, `DisableAppStateSync`, `DisableMessageProcessing` (drops message nodes before decrypt or ack).
- `live.go`, `main_live.go` (build tag `live`), `build.sh`: build against a patched copy.

## Lifecycle
connect, wait ready, request code ONCE (no retry, ever), publish `code_ready` with the code, wait for pairing up to 150 s. After pairing: reconnect, `Logout` (server-side remove-device), report `unlink: confirmed` only if the server call succeeded. On timeout, cancel or SIGTERM after pairing: bounded 15 s unlink on a fresh context before keys are deleted. Always disconnect, delete store and sidecars, report leftover count. Failure to unlink is `unlink_failed` and means the owner removes the device in WhatsApp > Linked devices.

## Live status
`STATUS_FILE` (atomic JSON) and `GET http://STATUS_ADDR/status`. The owner enters the code only when `code_ready` is true. Fields carry no secrets (the code is the fixed test code).

## Run (only with the owner ready)
```
./build.sh
PAIR_ARMED=yes PAIR_PHONE=<digits> PAIR_CODE=PROPLIVE STATUS_ADDR=127.0.0.1:8099 STATUS_FILE=./status.json ./pairing-proof
```
Run it under a supervisor that stays attached and whose operator can read the status endpoint. Each run is one request; WhatsApp rate-limits pairing-code requests per number.

## Open questions (live test and review)
Phone acceptance of O and I, PairSuccess, Logout result, and the fixed-code security note (a public fixed code has no secrecy; how the phone chooses between pending requests is unknown).

## Service deployment notes
`Dockerfile` builds the live binary. Set `PAIR_ARMED=yes` only when the owner is ready; otherwise the container refuses and exits. After a run the process stays up serving the final status and never exits, so no restart policy can send a second request. Stop the service after reading the result. Set `STATUS_TOKEN` (header `X-Status-Token`) so the status endpoint is not open. Set restart policy to "no" if the platform allows it.
