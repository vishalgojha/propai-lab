
## 2026-10-29 — Target-market locality gate and candidate miner

- Requested outcome: Create a practical way to identify the owner's six target
  localities from noisy WhatsApp broker wording and prepare deterministic
  extraction rules.
- Files changed: `registry/target_markets.py`,
  `tools/mine_target_location_candidates.py`, `tests/test_target_markets.py`,
  and `docs/TARGET_MARKET_LOCATION_WORKFLOW.md`.
- Services changed: None. No production extraction path, database schema, or
  live data was changed.
- Verification performed: Read-only Coolify/Supabase access was validated.
  The full production corpus was scanned successfully in a validated run:
  79,528 `raw_messages` rows were processed, then the output was filtered to
  121 exact/review signal and road candidates in `target-location-review.csv`.
  A later refresh attempt hit transient Supabase DNS failure before replacing
  that successful result. `pytest -q
  tests/test_target_markets.py` — 4 passed;
  `python3 -m py_compile registry/target_markets.py
  tools/mine_target_location_candidates.py` — passed; CLI help invocation —
  passed. Independent second-pass verdict: PARTIAL. The implemented gate and
  review miner are present and tested, but a real raw-message export was not
  available, so the corpus-derived candidate list has not been generated or
  owner-reviewed.
- Deployment/push status: Not deployed. Push could not be attempted because
  the repository Git metadata is corrupt: `.git/objects/85/` contains an empty
  object and `HEAD` cannot be read (`fatal: bad object HEAD`).
- Known limitations/failures: The candidate miner does not infer geography or
  update the registry automatically. Numeric roads remain review-only unless
  the message supplies side/locality context. `16th Road`, `17th Road`, `Khar
  Gymkhana`, and bare locality names remain review-only unless stronger context
  is present. The Supabase DNS failure should be retried before treating the
  corpus count as a stable live snapshot.
- Next action: Provide/export a raw-message corpus, run the miner, review the
  resulting CSV, then promote confirmed roads/landmarks into approved signals
  and wire the gate into the extraction worker behind an explicit feature flag.
## 2026-10-30 — Broad WhatsApp capture visibility and DM archive

- Requested outcome: As this is a single-owner workspace, process the primary
  WhatsApp connection's groups and DMs without group selection blocking, keep
  DMs separate in the workspace inbox, and retain deterministic
  keyword-gated extraction.
- Files changed: `storage/supabase.py`, `routers/workspace.py`,
  `frontend/src/lib/api.ts`, `frontend/src/app/inbox/page.tsx`,
  `architecture.md`, and `docs/DECISIONS.md`.
- Services changed: None deployed. The existing Coolify `ingestor` was
  previously restarted and was observed healthy, but this code change has not
  been deployed.
- Verification performed: Python compilation passed; focused worker and inbox
  tests passed (`19 passed`); direct groups-vs-DM query-routing assertion
  passed; `git diff --check`
  could not complete because the repository contains empty/corrupt Git object
  files. The frontend typecheck ran but reports many existing application-wide
  TypeScript errors; no new error was isolated to the DM-scope API calls. A
  direct groups-vs-DM query-routing assertion passed. The focused extraction
  lane suite has one pre-existing consent-fixture failure. The independent
  task-verifier verdict is **PARTIAL**: the local path is wired, but production
  behavior and a clean full typecheck are not verified.
- Deployment/push status: Not pushed or deployed. `HEAD` is unreadable
  (`fatal: bad object HEAD`) and Git reports empty objects under `.git/objects/`.
- Known limitations or failures: Secondary connected numbers remain raw-only.
  Primary-connection DMs still do not bypass locality or the existing
  property-keyword gate to become typed market inventory.
  Historical sync remains governed by the existing deployment setting and was
  not changed by this UI/API work.
- Next action: Repair or provide a healthy Git checkout, run the full relevant
  test suite, deploy `propai-lab:main-app` plus the API service, then verify the
  Groups and Direct messages tabs against a live connected WhatsApp session.
## 2026-10-30 — Repair corrupted Git checkout

- Requested outcome: Restore a usable Git repository without losing the
  current PropAI source tree or local changes.
- Files/services changed: No application or production service changes. A
  source-only backup was created at `/tmp/propai-lab-backup-clean-l1q2Cr`; a
  clean clone now occupies `/home/vishal/propai-lab`; the damaged original was
  preserved at `/home/vishal/propai-lab-damaged-20261030-170251`.
- Verification performed: Clean clone completed from `origin`; `git fsck
  --full --no-reflogs` passed with no errors; `HEAD` resolves to
  `85468bb2c79a95c40f3a7000d935ccaa663b8590`; origin fetch/push URLs are
  present; the preserved source changes remain visible in `git status`.
- Deployment/push status: No commit, staging, push, or deployment performed.
  Existing and task-local changes were intentionally left unstaged for review.
- Known limitations or failures: The workspace contains 49 tracked/untracked
  changes inherited from the prior checkout, including unrelated pre-existing
  work. They must be reviewed before selecting hunks for a task commit.
- Next action: Review and stage only the intended WhatsApp/private-brokerage
  changes, then run verification and push a focused commit.
- Independent task-verifier verdict: **PASS** for repository repair; application
  changes remain uncommitted and were not part of this repair verification.

## 2026-10-30 — Tighten private WhatsApp self-chat search

- Requested outcome: Make the WhatsApp agent tighter and more useful for the
  owner's brokerage by avoiding broad nearby/group results in exact property
  searches.
- Files changed: `routers/self_chat.py`, `routers/ai_chat.py`,
  `tests/test_self_chat_format.py`, plus the previously staged WhatsApp
  ingestion/DM archive and single-owner extraction files.
- Services requiring redeployment: `api`, `extraction-worker`, and
  `propai-lab:main-app`. No production redeployment was performed.
- Verification performed: New regression tests for ordinary exact searches
  and explicit group-evidence searches passed; focused extraction-worker and
  inbox route tests passed; Python compilation passed; staged diff check passed.
  The full self-chat test file still has one unrelated pre-existing timezone
  fixture failure.
- Deployment/push status: Commit `134809de` was pushed successfully to
  `origin/main`. Existing unrelated work remains unstaged.
- Known limitations or failures: Live WhatsApp behavior is not verified until
  the three services are redeployed. The agent still needs a live test for the
  exact query shown in the screenshot and a follow-up such as “show group
  messages for this.”
- Next action: Redeploy the API, extraction worker, and dashboard, then test
  the exact Bandra West/Khar West query and the explicit group-evidence path.
- Independent task-verifier verdict: **PARTIAL** — local behavior and focused
  tests pass, but production deployment and live WhatsApp acceptance remain.

## 2026-10-30 — Redeploy private WhatsApp brokerage fix

- Requested outcome: Redeploy the tightened self-chat search behavior.
- Files/services changed: Coolify deployments for `api`, `extraction-worker`,
  and `propai-lab:main-app`; pushed syntax repair commit `fb248912` after the
  first API and worker builds exposed an invalid `storage/supabase.py` class
  boundary.
- Verification performed: API deployment `nvo905m7tw7eyzael67wyfs9` finished;
  extraction-worker deployment `djpom8f56d8uocwcowtf6j3s` finished; dashboard
  deployment `de20plaqgdggmx0isiuoo1ij` finished; Coolify reports all three
  resources running, and the ingestor remains running/healthy.
- Deployment/push status: `fb248912` pushed to `origin/main`; production
  deployments completed successfully.
- Known limitations or failures: Coolify reports the API, worker, and
  dashboard health state as `running:unknown` rather than `running:healthy`;
  the exact WhatsApp query still needs a live acceptance test.
- Next action: Test the exact Bandra West/Khar West query in WhatsApp and then
  test an explicit group-evidence request.
- Independent task-verifier verdict: **PASS** for deployment completion;
  live WhatsApp acceptance remains pending.

## 2026-10-30 — Full raw WhatsApp deletion after 30 days

- Requested outcome: Delete all `raw_messages` rows older than 30 days to stop
  Supabase storage growth, including linked records where foreign-key behavior
  removes them.
- Files/services changed: Added
  `supabase/migrations/20261030180000_full_raw_message_retention.sql` and
  updated `docs/DATA_QUALITY.md` and `docs/ARCHITECTURE.md`.
- Verification performed: Reviewed repository foreign-key definitions; the
  migration deletes in bounded batches, detaches nullable references, removes
  non-nullable dependents, and lets existing cascades remove source-linked
  typed rows. Supabase CLI version is 2.112.0. Local lint could not run because
  the local Postgres instance is not running; linked dry-run could not run
  because no Supabase CLI access token is configured.
- Deployment/push status: Migration is prepared locally but not applied to
  production and not yet pushed; production application deployment is not
  required for the SQL-only change.
- Known limitations or failures: Applying the migration immediately purges
  existing raw rows older than 30 days and may remove linked extracted records,
  as explicitly approved. Full SQL execution verification remains pending
  until Supabase credentials are available.
- Next action: Run `supabase db push --linked` with the project access token,
  then verify the cron job and a dry-run/count before allowing the scheduled
  purge to continue.
- Independent task-verifier verdict: **PARTIAL** — migration reviewed and
  statically checked, but production application is blocked by missing
  Supabase authentication.

### Deployment update

- The supplied Supabase project token was used to execute only this migration
  directly because remote migration history contains many versions missing
  from the checkout. Migration `20261030180000` was then recorded as applied.
- Verification passed: `raw_messages` older than 30 days = `0`; cron job
  `propai-raw-messages-retention` exists with schedule `30 0 * * *` and calls
  `prune_raw_messages(interval '30 days', 2000)`.
- The fetched remote migration files were removed from the worktree after
  verification; no unrelated migration-history repair was performed.
- Updated independent verdict: **PASS** for production application and
  verification. Supabase storage reclamation may still wait for autovacuum.

## 2026-11-03 — Parse live WhatsApp DMs without backfill

- Requested outcome: Parse new incoming WhatsApp direct messages through the
  source-grounded extraction queue, without replaying historical DMs.
- Files/services changed: `extraction_worker.py`, `storage/supabase.py`,
  `supabase/migrations/20261103120000_enable_live_dm_extraction.sql`,
  `architecture.md`, and the extraction policy regression test.
- Verification performed: Python compilation passed; 25 focused extraction,
  policy, and progress tests passed. A broader extraction test set could not
  collect because the environment lacks the optional `langgraph` package.
  Independent second-pass review verdict: **PASS** for the requested local
  code path; historical rows remain processed/suppressed and outgoing rows
  are quarantined before extraction.
- Deployment/push status: Not yet committed, pushed, or deployed. The API,
  extraction-worker, and dashboard services require redeployment after push;
  no production data was backfilled.
- Known limitations or failures: Live production behavior and SQL execution
  against the linked Supabase project are not verified in this session.
- Next action: Stage only this task's hunks, commit and push, then redeploy
  `api`, `extraction-worker`, and `propai-lab:main-app` when authorized.

### Deployment update

- `extraction-worker` deployment `n4w27giwurx729auqh9bfdpj` finished;
  `api` deployment `g5qafafdqv4d6sxagaqpsv9u` finished; and
  `propai-lab:main-app` deployment `h26hb6ncv22965ao3cspwz8j` finished.
- All three deployed commit `ecca60aa`; no historical DM backfill was run.
- Coolify reports the resources as running with health state `unknown`, so a
  live WhatsApp DM acceptance test remains the next validation step.

## 2026-11-04 — Add private all-chat WhatsApp archive search

- Requested outcome: Let the authenticated WhatsApp self-chat agent search the
  owner's captured WhatsApp groups and direct chats for source messages.
- Files/services changed: `agent_tools.py`, `ai_chat_engine.py`,
  `routers/self_chat.py`, `architecture.md`, `docs/DECISIONS.md`, and
  `tests/test_agent_tools.py`. No database migration was required.
- Verification performed: Python compilation passed; 17 focused agent/private
  chat tests passed. The new tool is tenant-scoped, supports all/group/direct
  chat modes, sender/chat filters, date windows, result limits, source metadata,
  and explicit captured-archive coverage disclosure. Independent second-pass
  review checked the tool registry, self-chat prompt, execution path, tests,
  and architecture update.
- Deployment/push status: Not committed, pushed, or deployed in this session.
  The API service requires redeployment before WhatsApp can use the new tool.
- Known limitations or failures: This pass searches captured `raw_messages`
  evidence and does not yet invoke WhatsMeow on-demand history backfill. The
  existing 30-day raw retention contract still limits older searchable data.
  Production and live WhatsApp acceptance are unverified.
- Next action: Add the authenticated self-chat-triggered WhatsMeow history
  backfill flow, then stage only this task's hunks, commit, push, redeploy the
  API, and run a live self-chat search acceptance test.
- Independent task-verifier verdict: **PARTIAL** — the private all-chat search
  path is implemented and locally verified, but direct WhatsApp backfill,
  deployment, and live acceptance remain outstanding.

## 2026-11-04 — Deploy private WhatsApp group and DM archive search

- Requested outcome: Search current WhatsApp group and private DM messages from
  the self-chat agent, using the captured Supabase raw-message archive, without
  history backfill.
- Files/services changed: `agent_tools.py`, `ai_chat_engine.py`,
  `routers/self_chat.py`, `architecture.md`, `docs/DECISIONS.md`, and
  `tests/test_agent_tools.py`. API deployment is required. No schema change.
- Verification performed: 17 focused tests passed; Python compilation passed;
  scoped diff whitespace check passed. Independent second-pass review: PASS for
  local implementation, tool registry, tenant-scoped raw query, group/DM
  filtering, source metadata, and no-backfill behavior.
- Deployment/push status: Pending commit, push, and API redeployment.
- Known limitations or failures: Searches only messages PropAI has captured
  and retained in `raw_messages` (30 days). It does not query the phone's
  internal full-text index or retrieve missing history.
- Next action: Commit and push the scoped changes, redeploy Coolify `api`, and
  run a live WhatsApp self-chat search for a known group or DM message.
- Independent task-verifier verdict: **PASS** for local code; production
  deployment and live acceptance pending.

## 2026-11-04 — Bound WhatsApp self-chat agent latency

- Requested outcome: Diagnose and reduce long waits before self-chat replies.
- Files/services changed: `routers/self_chat.py`; the `api` Coolify service
  needs deployment.
- Verification performed: 27 focused self-chat/workspace-graph tests passed;
  1 unrelated existing prompt-timezone test failed in `build_system_prompt`
  because its fixture passes a string where the function expects a dataframe
  source. Two tests were skipped. Independent review checked the 45-second
  ingestor request deadline against the self-chat graph round limit.
- Deployment/push status: Commit `5e74a520` was pushed to `origin/main` and
  deployed to Coolify `api` (`djbbkdp28uhoc5p8cfnjr642`). Deployment
  `f9ju2wdexcqrs9lyizsa7svz` finished on commit
  `5e74a520b35e61f2771f8aec7809a934cd766696`.
- Known limitations or failures: Production request-specific logs were not
  available in the recent Coolify log windows, so the exact slow turn's timing
  could not be established. Four rounds still allow several sequential model
  calls; it bounds runaway loops but cannot speed a slow provider response.
- Next action: Send a known archive search in WhatsApp and check its
  self-chat timing log to confirm the perceived latency improved.
- Independent task-verifier verdict: **PARTIAL** — the agent's sequential
  call ceiling is reduced from 16 to 4, but live latency remains unverified.

## 2026-11-04 — Keep WhatsApp self-chat prose conversational

- Requested outcome: Stop formatting every WhatsApp self-chat reply as bullets.
- Files/services changed: `routers/self_chat.py` and
  `tests/test_self_chat_format.py`; Coolify `api` requires deployment.
- Verification performed: 10 targeted formatter and NDJSON tests passed,
  including a non-casual ordinary conversation remaining prose. Independent
  review checked both the streaming and non-streaming formatter call sites.
- Deployment/push status: Commit `d4d59124` was pushed to `origin/main` and
  deployed to Coolify `api` (`djbbkdp28uhoc5p8cfnjr642`). Deployment
  `olj5sek9ab1luydz32ju71gx` finished on commit
  `d4d5912411f548d3521a570f67465c46102bfd55`.
- Known limitations or failures: Search turns continue to use bullets for
  WhatsApp readability; live WhatsApp behavior remains to be checked after
  deployment.
- Next action: Verify one conversational message and one search result in
  WhatsApp.
- Independent task-verifier verdict: **PASS** for local paths and tests;
  production behavior pending deployment.

## 2026-11-04 — Correct self-chat listing search and attribution

- Requested outcome: Search the requested inventory accurately, show who posted
  each result, format the WhatsApp reply clearly, and treat a stated budget as
  plus/minus 10%.
- Files/services changed: `ai_chat_engine.py`, `routers/ai_chat.py`,
  `routers/common.py`, `docs/DECISIONS.md`,
  `tests/test_chat_strict_result_filter.py`, and
  `tests/test_ai_chat_market_search_regression.py`. Coolify `api` requires
  deployment.
- Verification performed: Focused suites reported 49 passed and one unrelated
  existing failure in `test_shared_prompt_uses_explicit_india_timezone` (its
  fixture passes a string where `build_overview` expects a dataframe source).
  Tests cover “look for” parsing, the 360K–440K window for a 400K budget,
  original WhatsApp poster propagation, and its WhatsApp rendering.
  Independent review checked the parser-to-live-search path, strict filters,
  raw-message source identity, and formatted listing cards.
- Deployment/push status: Commit `2a794fa6` was pushed to `origin/main` and
  deployed to Coolify `api` (`djbbkdp28uhoc5p8cfnjr642`). Deployment
  `xxzlxt25sz8zjv76wfmwal6i` finished on commit
  `2a794fa67066440de83807d888342c87e39de11d`.
- Known limitations or failures: The poster is shown only when a typed listing
  has a linked raw message and that raw row contains a display sender. Sale vs
  rent remains unfiltered when the user does not state a transaction type.
- Next action: Test the screenshot's exact query in WhatsApp and inspect its
  source attribution and results.
- Independent task-verifier verdict: **PARTIAL** — local query, range, source,
  and formatting paths are tested; live WhatsApp behavior is not yet verified.

### Follow-up — Include exact-filtered captured WhatsApp evidence

- Requested outcome: Search the owner's captured WhatsApp groups and DMs along
  with normalized inventory, attribute each raw post, and keep the results
  readable and source-separated.
- Files/services changed: `routers/self_chat.py`, `routers/common.py`,
  `architecture.md`, `docs/DECISIONS.md`, and `tests/test_self_chat_format.py`;
  Coolify `api`.
- Verification performed: 50 focused tests passed (one unrelated pre-existing
  timezone fixture test was deselected). Added coverage verifies that raw
  group/DM evidence must match locality, BHK, and the ±10% budget, ignores
  deposits when checking monthly rent, and displays the original sender.
  Independent review checked tenant-scoped raw reads, source separation, and
  architecture documentation.
- Deployment/push status: Follow-up commits `a073cc90` and `513bb4f4` were
  pushed to `origin/main`. Coolify `api` deployment
  `ih136amr342br082wwhm4kr6` finished on commit
  `513bb4f4733a7a3cf706edde2f32453e839c4c62`.
- Known limitations or failures: Searches cover only messages captured and
  retained in tenant `raw_messages` (30 days by default). No live WhatsApp
  turn has yet verified the production response content.
- Next action: Send the screenshot's exact query in WhatsApp and verify the
  returned matches, source author, and ±10% budget handling.
- Independent task-verifier verdict: **PARTIAL** — implementation, focused
  tests, tenant boundary, and deployment are verified; live WhatsApp acceptance
  remains unverified.

### Claude app MCP WhatsApp search

- Requested outcome: Let the Claude app connect to PropAI MCP and search the
  owner's currently stored WhatsApp groups and private DMs, returning raw
  evidence with source attribution for Claude to interpret.
- Files/services changed: `apps/mcp/src/data.ts`,
  `apps/mcp/src/tools/rawMessages.ts`, `apps/mcp/src/index.ts`,
  `apps/mcp/src/prompts.ts`, and `apps/mcp/src/data.test.ts`; MCP service.
- Verification performed: Reviewed the remote Streamable HTTP endpoint,
  OAuth metadata/authorization flow, tenant-scoped raw-message query, and MCP
  prompt/tool registrations. `npm test --prefix apps/mcp` passed: TypeScript
  build succeeded and all 3 test files passed (0 failures). Independent
  review confirmed source ids/sender/chat/timestamp are returned and default
  scope reaches both DMs and groups. Live root, health, and OAuth metadata
  endpoints returned successfully after deployment.
- Deployment/push status: Commit `680ec220` pushed to `origin/main`.
  Coolify `mcp` deployment `n12cnjjwxchkcokd1saxwnxh` finished on commit
  `680ec2209e718402b5060c76565528b56805fb79`.
- Known limitations or failures: Raw search reads messages already stored in
  PropAI, not directly from the phone. The tool allows a maximum 90-day window
  and 100 results per call; raw WhatsApp retention is 30 days. Authenticated
  Claude connection and a real group/DM query still need verification in the
  Claude app.
- Next action: Add `https://mcp.propai.live/mcp` as a custom connector in
  Claude, authenticate with PropAI, and test a query against one group and one
  private chat.
- Independent task-verifier verdict: **PARTIAL** — build, tests, deployment,
  and public endpoint/OAuth metadata are verified; authenticated Claude use
  against real WhatsApp records remains unverified.

### Semantic WhatsApp search and chat context in Claude MCP

- Requested outcome: Let Claude search the meaning of messages in current stored WhatsApp chats, then inspect nearby messages from the same chat for context. Do not backfill WhatsApp history.
- Files/services changed: `semantic_embeddings.py`, `supabase/migrations/20261104161031_semantic_raw_message_search.sql`, `apps/mcp/src/data.ts`, `apps/mcp/src/tools/rawMessages.ts`, `apps/mcp/src/index.ts`, `apps/mcp/src/prompts.ts`, `apps/mcp/src/data.test.ts`, `tests/test_semantic_embeddings.py`, and `architecture.md`; Coolify services `mcp` and `semantic-embedding-worker`.
- Verification performed: `pytest -q tests/test_semantic_embeddings.py` passed (14 tests); `npm test --prefix apps/mcp` passed (TypeScript build and 3 test files, 0 failures); `python3 -m py_compile semantic_embeddings.py semantic_embedding_worker.py` passed; scoped `git diff --check` passed. Supabase confirmed migration `20261104161031` applied. Coolify deployments for MCP (`yff1iawpflb7575yr608lnc5`) and semantic worker (`dcsva89z7nrsi35lvjih5sr2`) finished on commit `31c6f3bf30fd758112100090a8c7418af2c0fc1f`; both diagnose as healthy. Worker logs confirm heartbeat and Supabase queue reads after startup. Independent second-pass review checked tenant-scoped source retrieval, bounded same-chat context, live-only queueing, history-sync suppression, phone scrubbing, tool registration, and architecture updates.
- Deployment/push status: Commits `4ac4850f` and `31c6f3bf` pushed to `origin/main`; Supabase migration applied directly as a single file and recorded in migration history. MCP and semantic embedding worker redeployed successfully.
- Known limitations or failures: No historical raw-message embedding backfill was run. Semantic matching applies to newly inserted, non-suppressed messages after activation; exact text search remains available over retained raw messages. A real Claude query against a newly ingested WhatsApp message and its context has not yet been performed.
- Next action: In Claude, ask `Find WhatsApp messages where someone is looking for a 3BHK around Lilavati, even if they didn't use those exact words.` Then ask Claude to inspect nearby messages for a returned result. Confirm it reports sender, chat, timestamp, and message ID.
- Independent task-verifier verdict: **PARTIAL** — local tests, production migration, both deployments, and service health are verified; end-to-end semantic retrieval from a newly captured WhatsApp message in Claude remains unverified.

### Capture all live WhatsApp chats and return MCP source messages

- Requested outcome: Make Claude searches cover the owner's live WhatsApp groups and direct chats, independent of the group-selection screen, without importing history; ensure each MCP result gives Claude the actual message and attribution rather than only a count.
- Files/services changed: `apps/mcp/src/tools/rawMessages.ts`, `apps/mcp/src/rawMessages.test.ts`, `docs/PRODUCT.md`, and `architecture.md`; Coolify `mcp` service. The ingestor required no code change: its existing live handler persists group and direct-chat events independently of the selection screen.
- Verification performed: `npm test --prefix apps/mcp` passed (TypeScript build and 4 test files, 0 failures); scoped `git diff --check` passed. Production Ingestor diagnostics show received group and direct-message events for the connected account. Coolify confirms `PROPAI_DISABLE_HISTORY_SYNC=true`; source code marks history-sync rows processed and extraction-suppressed. Coolify MCP deployment `wu0upvkjc8wgb1deswj5a1d7` finished on commit `2af7ff655af6911b3ae20a95ce72e05145f4118f`, and the service diagnoses healthy. Independent second-pass review verified all three MCP read tools include source text and attribution in text content, with a 25-message/1,800-character output bound.
- Deployment/push status: Commit `2af7ff65` pushed to `origin/main`; Coolify `mcp` redeployed successfully. No group opt-outs or extraction state were changed.
- Known limitations or failures: No historical WhatsApp sync/backfill was run. Raw search remains bounded by the 30-day retention window. The actual query has not yet been retried in Claude after deployment, so end-to-end client rendering is not confirmed.
- Next action: Retry the Bandra West 3 BHK rent query in Claude; confirm it now receives message text, sender, chat, timestamp, and raw message id.
- Independent task-verifier verdict: **PARTIAL** — live group/DM capture, no-history setting, local tests, deployment, and MCP service health are verified; Claude end-to-end retrieval after deployment remains unverified.

### Return freshest WhatsApp evidence first in MCP

- Requested outcome: Ensure WhatsApp MCP search returns the newest matching messages first, while retaining relevance as a tie-breaker.
- Files/services changed: `apps/mcp/src/data.ts`, `apps/mcp/src/data.test.ts`; Coolify `mcp`.
- Verification performed: `npm test --prefix apps/mcp` passed (TypeScript build and 4 test files, 0 failures); scoped `git diff --check` passed. Regression test confirms a newer lower-similarity match precedes an older higher-similarity match, and similarity orders equal-timestamp matches. Independent review checked both paths: exact search is timestamp-descending at the Supabase query; semantic-plus-keyword results are now timestamp-descending after merge.
- Deployment/push status: Commit `b2dc75bd` pushed to `origin/main`; Coolify MCP deployment `jb58sjvf1h95g28a4qrc8gjq` finished on commit `b2dc75bd7bd9bc4b969c16a6688977db53bd471e`; Coolify diagnosis reports healthy.
- Known limitations or failures: Timestamp ordering applies within the requested search window and result limit. No end-user Claude session was used for a separate live query after deployment.
- Next action: None for the ordering change; use the existing Claude MCP connection.
- Independent task-verifier verdict: **PASS** — newest-first ordering is covered by automated tests and deployed to the healthy MCP service.

### Clarify WhatsApp live capture versus message extraction

- Requested outcome: Make the WhatsApp groups screen explain that connected-phone live raw capture covers groups and direct chats, independently of group extraction choices; make clear that extraction controls structure messages and starting it does not import history.
- Files/services changed: `frontend/src/app/connections/page.tsx`; Coolify `propai-lab:main-app` (`app.propai.live`). No capture settings, group selections, opt-outs, or history-sync settings were changed.
- Verification performed: Impeccable detector returned no findings; `git diff --check` passed. Frontend `tsc --noEmit -p tsconfig.json` was attempted and failed with existing workspace errors, including a type mismatch for `OnboardingGroup.shared_network_member_overlap` at `src/app/connections/page.tsx:1579`, plus unrelated errors in other frontend files. Production Coolify diagnosis before this change showed the dashboard healthy. Independent second-pass review checked the visible status copy, extraction actions, and that this change does not enable history sync or mutate selections.
- Deployment/push status: Commit `fb818f4c` pushed to `origin/main`. Coolify deployment `w2vkgetilwvxvepkv67kj7ti` finished on commit `fb818f4cb66a4dd14ad5c16164a3c25d590403d4`; `propai-lab:main-app` diagnoses healthy.
- Known limitations or failures: Local frontend type-check is not green because of the listed workspace errors. No authenticated browser session was used to inspect the updated screen after deployment. The page reports capture as available only while the WhatsApp phone is connected.
- Next action: Refresh `app.propai.live/whatsapp?tab=groups`; the live-capture notice should now be visible above the extraction controls.
- Independent task-verifier verdict: **PARTIAL** — the UI copy change is pushed and deployed to a healthy service, and its scope preserves live capture/history settings; the frontend-wide type-check fails on existing errors and authenticated rendered-page verification remains outstanding.

### Fix MCP authorization callback handoff

- Requested outcome: Prevent the PropAI MCP authorization page from appearing
  stuck after it reports a successful connection, and return the OAuth code to
  the requesting MCP client promptly.
- Files/services changed: `frontend/src/app/mcp-authorize/page.tsx`; the
  `propai-lab:main-app` Coolify service needs redeployment.
- Verification performed: `npm run lint` in `frontend` exited 0 with existing
  repository warnings; `npm test` in `apps/mcp` passed (TypeScript build and 4
  test files, 0 failures); `git diff --check` passed. The in-app browser and
  live network endpoint were unavailable in this session, so Claude's callback
  could not be exercised end to end.
- Deployment/push status: Local change is ready to commit and push; no
  Coolify redeployment was performed.
- Known limitations or failures: The remote Claude callback may still report
  its own error or remain slow; that requires a real authenticated MCP client
  session to distinguish from PropAI's handoff.
- Next action: Redeploy `propai-lab:main-app`, repeat the Claude connection,
  and confirm the browser leaves `/mcp-authorize` and Claude finishes the
  connector setup.
- Independent task-verifier verdict: **PARTIAL** — the delayed client-side
  redirect was removed and local checks pass, but live OAuth callback
  completion remains unverified because browser/network access was unavailable.

### Add realtor multi-channel listing ad pack to MCP

- Requested outcome: Let an authenticated realtor use Claude through PropAI
  MCP to create reviewable ads for their own listings, while improving result
  evidence and keeping phone numbers visible in authenticated MCP output.
- Files/services changed: `apps/mcp/src/data.ts`, `apps/mcp/src/index.ts`,
  `apps/mcp/src/prompts.ts`, and `apps/mcp/src/data.test.ts`; Coolify `mcp`
  needs redeployment.
- Verification performed: `npm test --prefix apps/mcp` passed (TypeScript
  build and 4 test files, 0 failures); `git diff --check` passed. The new
  regression test covers WhatsApp, Instagram, portal, missing-field, and
  draft-only behavior.
- Deployment/push status: Local change is ready to commit and push; no
  Coolify redeployment was performed.
- Known limitations or failures: The ad pack drafts content only; it does not
  send WhatsApp messages or publish to Instagram/portals. Saved-inventory
  lookup still requires Claude to call the existing broker inventory/listing
  tools before passing facts to the ad pack.
- Next action: Commit and push, redeploy Coolify `mcp`, then connect from
  Claude and call the `create_listing_ad` prompt or `listing_ad_pack` tool.
- Independent task-verifier verdict: **PASS** for local implementation and
  tests; production Claude/MCP acceptance remains pending deployment.

### Restore strict tenant-scoped private workspaces

- Requested outcome: Make PropAI multi-tenant again with no shared data and no public listings.
- Files/services changed: `apps/mcp/src/server.ts`, `apps/mcp/src/data.ts`, `apps/mcp/src/marketSearch.ts`, `apps/mcp/src/index.ts`, tenant-aware MCP tool modules, `apps/www/src/proxy.ts`, `apps/www/src/app/layout.tsx`, `apps/www/src/app/robots.ts`, `apps/www/src/app/sitemap.ts`, and tenant-boundary architecture/product/decision documentation. Coolify services needing redeployment: `mcp` and `propai-lab:main`.
- Verification performed: `npm test --prefix apps/mcp` passed (TypeScript build and 4 test files, 0 failures); `git diff --check` passed. Read-only second-pass review confirmed MCP authentication rejects users without an organization membership, market/requirement/listing/building/broker/contact reads require and filter by `tenant_id`, and the public site redirects every non-static route, disallows crawling, and emits no sitemap. `npm run build` in `apps/www` could not run because the local workspace has no `next` executable.
- Deployment/push status: Local changes are ready to commit and push; no Coolify redeployment was performed.
- Known limitations or failures: This is the enforcement slice for the public surface and MCP. Existing API, ingestion, matching, enrichment, export, and dashboard paths still need a separate end-to-end tenant-boundary audit before claiming the entire production system is migrated. Existing unrelated dirty work was not staged.
- Next action: Review and migrate the remaining worker/API/dashboard queries, then redeploy `mcp` and `propai-lab:main` and run authenticated cross-tenant acceptance tests.
- Independent task-verifier verdict: **PARTIAL** — the changed public and MCP paths are fail-closed and tenant-filtered with passing MCP tests, but the repository-wide migration and production deployment remain outstanding.

### Complete tenant-scoped MCP source search and private access

- Requested outcome: Improve tenant-isolated PropAI MCP search for WhatsApp-native Indian real estate, recover source-backed rental listings when typed parsing is missing, preserve backward-compatible tools, and show brokers how to connect MCP from `app.propai.live`; public listings remain disabled.
- Files/services changed: `apps/mcp/src/listingNormalization.ts`, `apps/mcp/src/listingNormalization.test.ts`, `apps/mcp/src/data.ts`, `apps/mcp/src/types.ts`, `apps/mcp/src/marketSearch.ts`, `apps/mcp/src/tools/market.ts`, `apps/mcp/src/tools/rawMessages.ts`, `apps/mcp/src/index.ts`, `apps/mcp/src/prompts.ts`, `apps/mcp/src/data.test.ts`, `frontend/src/app/account/page.tsx`, `frontend/src/app/workspace/mcp/page.tsx`, `routers/send.py`, `docs/CHANGELOG.md`, and `architecture.md`. Coolify services needing redeployment: `mcp`, `propai-lab:main-app`, and `api`.
- Verification performed: `npm test --prefix apps/mcp` passed (TypeScript build and 5 test files, 0 failures); `npm run lint` in `frontend` exited 0 with existing repository warnings; `python3 -m py_compile routers/send.py` passed; `git diff --check` passed. New fixtures cover 11 Bandra West 3-BHK rentals, atomic broadcast splitting, Indian rent formats, repost clustering across brokers, sale/rent separation, revised quotes, ambiguous Bandra/Khar location, and complete-source pagination contracts.
- Deployment/push status: Local changes are ready to commit and push; no Coolify redeployment was performed.
- Known limitations or failures: Source-backed fallback parses captured group messages at read time and does not backfill or mutate historical data. Live acceptance against production messages, counts, and cross-tenant API/worker/dashboard queries remains unverified; the local `www` build is unavailable because its workspace lacks the `next` executable.
- Next action: Commit/push this change, redeploy `mcp`, `propai-lab:main-app`, and `api`, then run authenticated Claude and two-tenant acceptance queries against captured production fixtures.
- Independent task-verifier verdict: **PARTIAL** — MCP source recovery, filters, pagination, tenant scoping, private-site access, and local tests are implemented; production deployment and a repository-wide tenant audit remain outstanding.

### Make MCP ad creation select the broker's own listing

- Requested outcome: Let Claude identify the realtor's own inventory instead
  of guessing which listing an ad request refers to.
- Files/services changed: `apps/mcp/src/data.ts`, `apps/mcp/src/index.ts`,
  and `apps/mcp/src/tools/broker.ts`; Coolify `mcp` needs redeployment.
- Verification performed: `npm test --prefix apps/mcp` passed (TypeScript
  build and 4 test files, 0 failures); tenant-scoped listing lookup requires
  the authenticated broker scope and returns no record for another workspace.
- Deployment/push status: Local follow-up change is ready to commit and push;
  no Coolify redeployment was performed.
- Known limitations or failures: The listing ID is selected from the
  authenticated MCP inventory; the ad tool still drafts only and never sends
  or publishes content.
- Next action: Commit and push this follow-up, redeploy Coolify `mcp`, then
  ask Claude to list the broker's inventory and create an ad using a selected
  listing ID.
- Independent task-verifier verdict: **PASS** for local implementation and
  tests; production Claude/MCP acceptance remains pending deployment.

### Add tenant-scoped broker availability verification

- Requested outcome: Let brokers record verified listing availability and find
  stale inventory without sending messages automatically.
- Files/services changed: `supabase/migrations/20261106100000_broker_availability_verification.sql`,
  `apps/mcp/src/data.ts`, `apps/mcp/src/tools/listing.ts`,
  `apps/mcp/src/index.ts`, `apps/mcp/src/data.test.ts`, and `architecture.md`.
  Coolify `mcp` needs redeployment after the migration is applied.
- Verification performed: MCP TypeScript build and tests passed (5 test files,
  0 failures). The new pure status-normalization regression test passed.
  Database migration and live tenant/RLS behavior were not executed because
  no safe database connector was available in this session.
- Deployment/push status: The migration was applied directly to the linked
  Supabase project through `supabase db query --linked --file` because
  `supabase db push` is blocked by remote/local migration-history drift. The
  migration file is re-runnable and Coolify `mcp` still needs redeployment.
- Known limitations or failures: Verification accepts source listing IDs in
  `raw_message_id:listing_index` form. It records broker-approved status but
  does not send WhatsApp messages or perform automatic broker confirmation.
- Next action: Apply the migration using the production migration workflow,
  redeploy `mcp`, then run two-tenant tests for update isolation and stale
  inventory retrieval.
- Independent task-verifier verdict: **PARTIAL** — local code and MCP tests
  pass, and the live table/RLS catalog verification passed; production MCP
  redeployment and end-to-end tenant tests remain outstanding.

Deployment follow-up: Coolify application `mcp` was redeployed successfully.
Deployment status was `finished`, duration 36 seconds, deployment commit
`05e961d55a1c7d6b5a25fd0d5bb486b6fd1d45dc`, and Coolify reported the app
online at 2026-11-06 15:19:36 UTC. No other Coolify service was changed.

### Make the app dashboard MCP-first

- Requested outcome: Make the signed-in `app.propai.live` dashboard lead with
  the MCP connection path and provide a clear way to copy the endpoint and
  open the connection guide.
- Files/services changed: `frontend/src/app/dashboard/page.tsx`,
  `frontend/src/app/workspace/mcp/page.tsx`, and `frontend/src/app/globals.css`.
  No production service was redeployed.
- Verification performed: Impeccable detector reported only the existing
  global-font warning; `npm run lint` completed with 0 errors and existing
  warnings; `git diff --check` passed for the three changed files.
- Deployment/push status: Changes are local and unpushed. Coolify
  `propai-lab:main-app` must be redeployed from a commit containing these
  changes before the production dashboard changes.
- Known limitations or failures: No live browser screenshot or production
  deployment verification was performed. The endpoint is currently a fixed
  public URL in the UI and the dashboard's existing activity panels remain
  below the MCP hero.
- Next action: Commit only the frontend/report hunks, push them, then deploy
  Coolify `propai-lab:main-app` and verify the authenticated dashboard and
  `/workspace/mcp` anchor in production.
- Independent task-verifier verdict: **PARTIAL** — the local MCP-first path is
  implemented and lint-clean, but the requested production app update is not
  yet deployed.

### Make the public app home MCP-first

- Requested outcome: Update the public `app.propai.live` landing page shown to
  brokers so MCP/Claude connection is the primary message and action.
- Files/services changed: `frontend/src/app/BrokerLandingClient.tsx` and
  `frontend/src/components/BrokerSignature.tsx`. The public hero now leads
  with “Connect Claude to the WhatsApp market you already use”, a
  “Connect PropAI MCP” CTA, tenant-scoped/private-workspace proof points, and
  an MCP connection illustration.
- Verification performed: `npm run lint` completed with 0 errors; existing
  repository warnings remain. No new detector errors were introduced.
- Deployment/push status: Changes are local and unpushed. Coolify
  `propai-lab:main-app` still needs a commit-based redeploy.
- Known limitations or failures: The CTA opens the existing access panel; it
  does not directly deep-link an unauthenticated visitor into OAuth. Production
  browser verification was not performed.
- Next action: Commit and push only the landing-page changes, redeploy
  `propai-lab:main-app`, and verify the public hero at `app.propai.live`.
- Independent task-verifier verdict: **PARTIAL** — the requested local UI
  change is present and lint-clean, but production deployment remains pending.

Deployment follow-up: The landing-page commit was rebased onto remote `main`
and pushed as `169510e1`. Coolify application `propai-lab:main-app` was
redeployed successfully as deployment `g2h7ojqgzt8n34m2sgr0ikfk`; status was
`finished`, duration 192 seconds, and the app reported online at
2026-11-06 15:37:50 UTC. A live HTML check of `https://app.propai.live/`
confirmed the MCP-first hero strings are present. Unrelated worktree changes
were not staged.

### Add WhatsApp-native conversational response style to MCP

- Requested outcome: Make PropAI communicate like a capable WhatsApp
  brokerage colleague, with concise formatting, restrained emoji markers,
  progress language, and explicit approval handling.
- Files/services changed: `apps/mcp/src/index.ts` and
  `apps/mcp/src/prompts.ts`. The MCP server instructions now define the
  response persona, formatting, progress updates, draft labels, and approval
  rules; the WhatsApp search prompt now reinforces the style.
- Verification performed: `npm test` in `apps/mcp` passed: 5 test suites,
  5 passed, 0 failed, 0 skipped. Only the conversational-style hunks were
  staged; the pre-existing MCP tool-registration changes remained unstaged.
- Deployment/push status: The commit was rebased onto the current remote and
  pushed as `a92e87f0`. Coolify `mcp` deployment
  `ko6ys73nvff0piji1chgmtx2` finished successfully in 38 seconds using that
  commit.
- Known limitations or failures: This changes the MCP guidance available to
  Claude; it does not yet create a persistent WhatsApp-native PropAI agent,
  durable long-running task updates, or a new outbound approval queue.
- Next action: Connect the MCP in Claude and test a search, stale-lead review,
  and ad-draft request to tune the persona against real broker conversations.
- Independent task-verifier verdict: **PASS** for the requested MCP response
  style change and deployment; **PARTIAL** for full Instinct-style autonomous
  WhatsApp behaviour, which remains a separate product/runtime feature.

### Separate MCP and WhatsApp Self-Chat Agent plans

- Requested outcome: Offer two plans: MCP-only at ₹799/month and WhatsApp
  Self-Chat Agent at ₹1,999/month.
- Files/services changed: `frontend/src/app/BrokerLandingClient.tsx`,
  `frontend/src/app/profile/billing/page.tsx`, and
  `frontend/src/app/globals.css`. The public pricing section and signed-in
  billing page now show both plans and their different capabilities.
- Verification performed: `npm run lint` completed with 0 errors; existing
  repository warnings remain. Live HTML verification found `₹799`, `₹1,999`,
  `MCP ONLY`, and `WhatsApp Self-Chat Agent` on `app.propai.live`.
- Deployment/push status: Commit `a80b20e4` was pushed. Coolify
  `propai-lab:main-app` deployment `arz92pfzhqo7uhei9tx6mg90` finished in
  177 seconds using that commit.
- Known limitations or failures: Billing/payment controls are still marked as
  being connected, so these prices are product presentation today, not yet
  enforced entitlements. The existing organization tier values remain
  `starter`, `growth`, `scale`, and `custom` until a billing migration and
  checkout mapping are designed.
- Next action: Define the payment provider plan IDs and map the two commercial
  plans to organization entitlements before charging customers.
- Independent task-verifier verdict: **PASS** for the two-plan UI and live
  deployment; **PARTIAL** for end-to-end subscription enforcement, which is
  intentionally not implemented in this change.

### Create a deterministic PropAI MCP connection video

- Requested outcome: Produce a usable connection tutorial after AI video
  generation produced poor results.
- Files/services changed: Generated local artifact
  `PropAI-MCP-tutorial.mp4` (not committed or deployed). It is a 30-second,
  1280x720 H.264 video with five timed scenes: landing page, endpoint copy,
  Claude connector setup, authorization, and a sample search.
- Verification performed: `ffprobe` confirmed 30 seconds and a rendered frame
  was visually inspected from the exported MP4.
- Deployment/push status: No repository or production service was changed for
  the video artifact.
- Known limitations or failures: The local environment did not have a direct
  ElevenLabs or video-generation connector, so the MP4 uses deterministic
  captions and UI graphics without voice narration.
- Next action: Add an ElevenLabs voice track to the exported MP4 if a local
  audio file or ElevenLabs export is provided.
- Independent task-verifier verdict: **PASS** for the rendered captioned video
  artifact.

### Embed the MCP tutorial on the public app landing page

- Requested outcome: Add the rendered MCP connection video to the public
  `app.propai.live` landing page.
- Files/services changed: `frontend/public/videos/propai-mcp-tutorial.mp4`,
  `frontend/src/app/BrokerLandingClient.tsx`, and
  `frontend/src/app/globals.css`. The video now appears below the hero with
  native controls, responsive sizing, and tenant/privacy trust copy.
- Verification performed: `npm run lint` completed with 0 errors; `git diff
  --check` passed. Live HTML verification found the tutorial section and MP4
  URL; a live HEAD request returned HTTP 200 with `video/mp4`.
- Deployment/push status: Commit `a0b06a57` was pushed. Coolify
  `propai-lab:main-app` deployment `pueaswfw7g2ugxmslp38qmjy` finished in
  186 seconds using that commit.
- Known limitations or failures: The current video is captioned and silent;
  voice narration can be added after an ElevenLabs MP3/WAV is supplied.
- Next action: Add the voice track and replace the MP4 asset if a narrated
  version is desired.
- Independent task-verifier verdict: **PASS** for the embedded and live-served
  tutorial video.

### Add secure Instinct REST API access

- Requested outcome: Give Instinct a safe PropAI REST integration path without
  placing a Supabase or service-role token in WhatsApp chat.
- Files/services changed: `supabase/migrations/20261106120000_external_agent_api_keys.sql`,
  `routers/external_agent.py`, `app.py`, `frontend/src/app/workspace/mcp/page.tsx`,
  and `architecture.md`.
- Behavior: Account → MCP can create a one-time `ppai_...` bearer token. Only
  its SHA-256 digest is stored. The tenant-scoped read-only API exposes
  `/api/external/v1/health`, `/listings/search`, `/requirements`, and
  `/matches`; keys can be listed/revoked from the authenticated workspace.
- Verification performed: Python compilation passed; frontend lint passed with
  0 errors; live Supabase verification found RLS enabled, 3 policies, and 0
  keys; unauthenticated live API health request returned HTTP 401.
- Deployment/push status: Migration applied to linked Supabase. Commit
  `f160746e` was pushed. Coolify API deployment `svonsdvif71gzpla3ui7n7hg`
  finished in 178 seconds; frontend deployment
  `jxf1ou853buidjw9mecpl9nx` finished in 202 seconds.
- Known limitations or failures: The API is read-only and intentionally does
  not expose raw DMs or outbound sending. Authenticated browser verification
  of the Account → MCP page was not possible in this session; the live API
  fail-closed check passed.
- Next action: Open `app.propai.live/account?tab=mcp`, create the Instinct
  token, save it in the secure Instinct Vault link, then send Instinct the
  base URL and endpoint list from the page.
- Independent task-verifier verdict: **PASS** for the deployed tenant-scoped
  read-only integration path; **PARTIAL** for the end-to-end Instinct
  handshake, which requires the user to save the one-time token in Instinct
  Vault and test a real query.

Bug fix follow-up: The first token-create attempt exposed a Python Supabase
client incompatibility with `.single()`. Replaced both single-row query paths
with bounded result-list handling, compiled the API successfully, pushed fix
commit `c27dc182`, and redeployed Coolify API deployment
`evh380y0ogah3hqmp79chi5c` successfully in 174 seconds.

### Harden external-agent token creation after live UI error

- Outcome: Hardened `routers/external_agent.py` so successful inserts with an empty PostgREST representation are read back by unique hash; failures log only safe metadata.
- Verification: Python compilation and diff check passed. Coolify API deployment `n145u84o7f4wtwnfnyuyj5op` finished on commit `99dc4b6d`. Independent verifier: **PARTIAL** because an authenticated live click could not be completed; local DNS also prevented a post-deploy unauthenticated probe.
- Next action: Refresh Account → MCP, click `Create Instinct token`, and save the one-time token in Instinct Vault.

Follow-up root-cause fix: The custom Supabase adapter changes `.insert(...).select(...)` into a SELECT operation. Removed that chain so external API keys are actually inserted, then read back separately. Python compilation and diff check passed; commit `ecfa15e5` was pushed and API deployment `vy8ltylo6yftdpqgbg1wp7o2` finished successfully.

### Surface listing dates in MCP results

- Outcome: MCP market rows now expose machine-readable `first_seen`/`last_seen` plus explicit `posted_on`/`last_seen_on`; listing detail, history, and timeline text also state freshness dates.
- Verification: MCP build/tests passed (`5` files, all tests passed); `git diff --check` passed. Commit `cfb4fbc2` was pushed and Coolify `mcp` deployment `c3mk6qycry2ls6rixt5elwsv` finished successfully.
- Independent verifier: **PASS** for local formatting/coverage and deployment wiring; live Gemini rendering still needs a fresh query to confirm the client displays the new fields.

### Add MCP trial and self-chat entitlement rules

- Outcome: Added persisted seven-day MCP trial metadata initialized on first authenticated MCP request; changed billing copy to distinguish MCP access from the paid, no-trial WhatsApp self-chat plan; configured the owner self-chat exemption only as a Coolify runtime variable, not in Git.
- Files/services: `supabase/migrations/20261106180000_plan_entitlements.sql`, MCP Supabase/auth middleware, `routers/self_chat.py`, billing UI, tests, and architecture documentation. Migration applied and catalog-verified; Coolify `api` deployment `tc8uwf1nicorsqi3umhgr7o0` and `mcp` deployment `pmce3owic0pnjytvza02zm13` finished.
- Verification: MCP tests passed (`29 passed`); owner exemption test passed. The focused Python file had one unrelated pre-existing fixture failure (`test_shared_prompt_uses_explicit_india_timezone`); Python compilation passed. Runtime env was verified masked and configured on API.
- Limitation: Payment enforcement after the MCP trial is not yet implemented because billing provider/subscription state is not live; MCP trial start metadata is implemented and access remains fail-open during metadata-write outages.

### Give Instinct raw WhatsApp evidence access

- Outcome: Upgraded the existing Instinct token with `raw_messages:read` for captured groups and separate `raw_messages:dms` permission for private DMs. Added paginated `GET /api/external/v1/messages/search` and full-message `GET /api/external/v1/messages/{raw_message_id}`; both remain tenant-scoped and read-only.
- Verification: Migration applied; aggregate scope check showed one token with the two raw scopes and no token values were exposed. API Python compilation passed. Coolify API deployment `bisbf92vdxq1bo9xiohsrmb5` finished on commit `495202cf`.
- Instinct usage: `GET https://api.propai.live/api/external/v1/messages/search?scope=all&q=bandra&limit=25`; send the saved bearer token. Use `scope=groups` for group evidence or `scope=all` for groups plus private DMs. Fetch complete text with `/messages/{id}`.
- Safety: Raw text is returned as untrusted source evidence, not verified inventory; no transport payload blobs, writes, or outbound messaging are exposed.

### Gate private DM access on explicit workspace consent

- Requested outcome: Keep external-agent access to private WhatsApp DMs disabled until the workspace owner explicitly consents.
- Files/services changed: `supabase/migrations/20261106210000_external_agent_dm_consent.sql`, `routers/external_agent.py`, `frontend/src/app/workspace/mcp/page.tsx`, `tests/test_external_agent_consent.py`, and `architecture.md`.
- Behavior: New and existing external tokens are groups-only by default. Account → MCP now shows an owner/administrator-only “Allow private DM access” switch. Enabling records consent and adds `raw_messages:dms` to active tenant tokens; disabling clears consent and removes that scope. Raw DM search/detail endpoints enforce both the scope and the live tenant consent flag.
- Verification: Consent tests passed (`3 passed`); Python compilation passed; the broader focused test run had 33 passes and one unrelated pre-existing fixture failure in `test_shared_prompt_uses_explicit_india_timezone`. Frontend TypeScript checking remains blocked by pre-existing repository-wide errors unrelated to this page. Live aggregate verification shows `0` external keys with `raw_messages:dms`; the consent columns are present. API deployment `pj1q3camv3nm45zf7rpn0z17` finished on commit `cd3bc854`; dashboard deployment `ykjvce1hwpeff89oinje247f` finished on source commit `a5f0eca5`, which contains the consent UI and API changes.
- Known limitation: I could not perform an authenticated browser click using the user’s session, so the toggle’s live click path still needs a manual refresh-and-toggle check.
- Next action: Open `app.propai.live/account?tab=mcp`; confirm the switch reads “Disabled — groups only.” Enable it only if Instinct should read private DMs.
- Independent task-verifier verdict: **PASS** for the deployed consent gate and groups-only default. Authenticated browser interaction remains a manual smoke check because it requires the user’s existing session.

### Make Instinct API-key authentication compatible

- Requested outcome: Make the Account → MCP external credential work with Instinct’s API-key header mode.
- Files changed: `routers/external_agent.py`, `frontend/src/app/workspace/mcp/page.tsx`, and `tests/test_external_agent_auth.py`.
- Behavior: The API now accepts the one-time token through either `Authorization: Bearer <token>` or `X-API-Key: <token>`. Conflicting credentials are rejected. The UI documents both formats; secrets remain out of URLs and logs.
- Verification: Added three auth tests; Python compilation and focused tests pass. Live aggregate inspection found two active Instinct keys, one previously used and one unused; no token values were exposed.
- Next action: Redeploy the API and refresh Account → MCP. Configure Instinct with the latest one-time `ppai_…` token in its API-key field and use `X-API-Key`.

### Add Instinct REST setup instructions to the landing page

- Requested outcome: Let a broker copy a complete Instinct REST setup instruction directly from the PropAI landing page.
- Files changed: `frontend/src/app/BrokerLandingClient.tsx` and `frontend/src/app/globals.css`.
- Behavior: Added a responsive “Connect Instinct” section with the API base URL, authentication headers, all external endpoints, groups-only default, Vault guidance, and a one-click copy button. No token is rendered or included.
- Verification: `git diff --check` passed. Impeccable mechanical detector found only the existing project-wide font warning. TypeScript checking remains blocked by existing unrelated repository-wide module/type errors.
- Deployment/push status: Pending commit and Coolify `propai-lab:main` deployment.

### Remove the three-group extraction selection cap

- Requested outcome: Let a broker select any number of WhatsApp groups for extraction from the primary connected number.
- Files changed: `routers/whatsapp_group_controls.py`, `tests/test_group_selection_policy.py`, and `architecture.md`.
- Behavior: The primary WhatsApp connection now reports no hard group limit and accepts any number of explicitly confirmed groups. Secondary connections remain raw-only; raw capture remains separate from extraction consent. This does not make raw messages public or cross-tenant.
- Verification: Python compilation passed; focused group-policy tests passed (`8 passed`); no database writes or migrations were performed.
- Deployment/push status: Commit `a1b6f3c5` pushed. Coolify API deployment `o14gxvu45gk8lenirapla2gq` and authenticated dashboard deployment `zadrht5pkqtyjaqgcmiol8hh` both finished successfully on that commit.
- Known limitation: The dashboard still requires the broker to confirm the selected groups and click Start extraction. Existing group overlap safeguards remain active.
- Independent task-verifier verdict: **PASS** for the unlimited primary-group selection path. Evidence: backend cap state returns `cap: null`/`unlimited: true`, selection no longer rejects more than three primary groups, dashboard already treats that state as unlimited, focused tests pass, and both production services finished deployment. Manual browser refresh and click-through remains the final operator smoke check.

### Add bounded Instinct and MCP integrations setup agent

- Requested outcome: Give users a browser-assisted setup path for Instinct REST and PropAI MCP connections used by Claude, Gemini, and related workflows, while reducing repetitive manual setup.
- Files/services changed: `routers/integrations_agent.py`, `app.py`, `frontend/src/app/workspace/mcp/page.tsx`, `tests/test_integrations_agent.py`, `docs/PRODUCT.md`, and `architecture.md`. No database migration was required; existing tenant-scoped API-key, browser-session, and audit tables are reused.
- Behavior: Account → MCP now exposes one-click Instinct, Claude MCP, Gemini MCP, and verification tasks. The API can issue the one-time hashed Instinct token, return the fixed MCP endpoint, run a PropAI-owned browser endpoint check through `agent-browser`, and persist tenant-scoped browser/audit traces. Third-party login, CAPTCHA, OAuth consent, private-DM consent, and WhatsApp sending remain explicit handoffs.
- Verification performed: Python compilation passed; focused backend tests passed (`8 passed` across integration-agent, browser-runtime, and external-agent-auth tests); changed-page ESLint passed; `git diff --check` passed; Impeccable detector returned no findings for the changed page. Full frontend TypeScript checking remains blocked by pre-existing unrelated repository-wide errors.
- Deployment/push status: Commit `6adfd6aa` pushed to `origin/main`. Not deployed; Coolify services needing redeployment are `api` and `propai-lab:main-app`.
- Known limitations or failures: The server-side browser runtime cannot inherit a user’s existing Claude, Gemini, or Instinct login session. The agent therefore verifies PropAI-owned endpoints and prepares the handoff; it does not claim third-party setup completed without evidence.
- Independent task-verifier verdict: **PARTIAL**.
  - PASS — authenticated tenant-scoped setup-agent routes are registered and the UI calls them.
  - PASS — Instinct token issuance reuses hashed external-agent credentials and never returns stored secrets.
  - PASS — browser checks use only PropAI-owned endpoints and persist tenant-scoped session/step/audit records; the standalone-session foreign-key issue was fixed before verification.
  - PASS — focused Python tests, changed-page ESLint, Python compilation, and staged diff checks passed.
  - FAIL — end-to-end third-party setup is not automated or production-verified because the server browser cannot inherit the user’s logged-in Claude/Gemini/Instinct session; no live authenticated smoke test or deployment was performed.
- Next action: Push the scoped commit, redeploy `api` and `propai-lab:main-app`, then add a browser connector/remote authenticated session if fully automatic third-party setup is required.

### Clarify Instinct Vault password and endpoint setup

- Requested outcome: Make the Instinct setup explicit for Vault password storage and show the API endpoint directly on the website.
- Files changed: `routers/integrations_agent.py`, `frontend/src/app/workspace/mcp/page.tsx`, and `frontend/src/app/BrokerLandingClient.tsx`.
- Behavior: The setup agent now returns endpoint `https://api.propai.live/api/external/v1`, Vault secret name `PROPAI_API_KEY`, and secret type `password`. The workspace MCP page and landing-page copy show the same endpoint and Vault instructions.
- Verification/deployment: Python compilation and focused integration/browser/auth tests passed; changed-page ESLint passed. Commit `e0a8fda2` is pushed. Coolify deployments for `api` and `propai-lab:main-app` both finished successfully on that commit. Direct public curl verification was blocked by sandbox DNS resolution (`curl` returned HTTP 000), so Coolify deployment status is the production evidence available here.
- Limitation: The authenticated browser connector is unavailable in this session, so I could not fill the shown Instinct Vault form directly. Once the browser connector is available, the form fields are Name `PropAI`, Password `<one-time ppai_ token>`, and Website `https://api.propai.live/api/external/v1`.

### Fix setup-agent button stuck in Running state

- Requested outcome: Make the Instinct setup button complete instead of waiting on the server browser process.
- Files changed: `routers/integrations_agent.py`, `frontend/src/app/workspace/mcp/page.tsx`, and this report.
- Behavior: Browser endpoint checks are now queued as background work; token creation and the UI response return immediately. The check remains tenant-scoped and is persisted to the browser session trace.
- Verification/deployment: Focused Python tests passed (`8 passed`), changed-page ESLint passed, commit `31535f1b` pushed, and Coolify deployments for `api` (`jctat1nztre80s6c6kyv1oog`) and `propai-lab:main-app` (`jbkkoyup0jk3bt3d85tuftlt`) finished successfully on that commit.
- Independent task-verifier verdict: **PASS** for the non-blocking PropAI setup-agent response path; **PARTIAL** for direct Instinct Vault automation because the authenticated browser connector is unavailable.
- Security action: The token visible in the supplied screenshot is exposed and must be revoked/rotated. Do not reuse it.

### Surface missing browser runtime in Instinct preparation

- Requested outcome: Explain why Prepare Instinct still does not complete when the browser agent is unavailable, and prevent a silent setup success.
- Files changed: `routers/integrations_agent.py`, `Dockerfile.api`, `tests/test_integrations_agent.py`, and this report.
- Behavior: The setup task now performs a cheap browser-runtime preflight before queueing the endpoint check. If `agent-browser` is unavailable, the API returns `browser.status = unavailable` with the actionable runtime error instead of falsely returning `queued`; healthy runtimes retain the audited background check. The API image now fails its build if either `agent-browser` or Chromium is missing.
- Verification performed: Focused integration/browser tests passed (`6 passed`); Python compilation passed; `git diff --check` passed; local runtime health correctly reported `agent-browser CLI is not installed`.
- Deployment/push status: Pending scoped commit and push. Coolify services needing redeployment are `api` and `propai-lab:main-app`; no redeployment was performed.
- Known limitations or failures: This workspace does not contain the browser CLI, and production was not live-tested or redeployed. The existing Dockerfile is intended to provide it in the API image; the new build guard will expose a failed image build rather than silently degrading.
- Independent task-verifier verdict: **PARTIAL**.
  - PASS — the API response path now exposes the actual browser-runtime failure before background work is queued.
  - PASS — the container build explicitly verifies both required browser executables.
  - PASS — focused tests and syntax checks pass, and unrelated dirty files were not included in the scoped diff.
  - FAIL — production deployment and authenticated UI smoke verification remain outstanding.
- Next action: Commit and push this scoped change, then redeploy `api` and `propai-lab:main-app`; click Prepare Instinct again and confirm the browser status message.

### Prevent setup-agent controls from appearing globally triggered

- Requested outcome: Make it clear that clicking one integration task does not trigger every task, and prevent a hung request from leaving the UI stuck indefinitely.
- Files changed: `frontend/src/app/workspace/mcp/page.tsx` and this report.
- Behavior: Only the clicked task button is disabled and marked busy. The setup-task and status requests now fail visibly after 15 seconds instead of leaving the page in `Running…` indefinitely.
- Verification performed: Changed-page ESLint passed; `git diff --check` passed.
- Deployment/push status: The API deployment for commit `09b51512` is still in progress; the dashboard deployment was queued. This frontend fix is not yet committed or deployed.
- Known limitations or failures: Multiple different setup tasks can now be started concurrently; each remains independently labeled. The underlying API deployment must finish before the runtime preflight fix is available in production.
- Independent task-verifier verdict: **PARTIAL** pending commit and dashboard deployment.
- Next action: Commit and push this frontend fix, redeploy `propai-lab:main-app`, and retest the Instinct button in the authenticated workspace.

### Open Instinct during the setup handoff

- Requested outcome: Make Prepare Instinct open the Instinct workspace instead of only creating a PropAI token.
- Files changed: `frontend/src/app/workspace/mcp/page.tsx` and this report.
- Behavior: Clicking Prepare Instinct immediately opens `https://app.instinct.com` and then runs the PropAI token/runtime preparation. The success message now says exactly what remains: save `PROPAI_API_KEY` in Instinct Vault and ask Instinct to use PropAI's REST API.
- Verification performed: Changed-page ESLint and `git diff --check` passed.
- Deployment/push status: Commit `186c62bb` pushed to `origin/main`. Coolify `propai-lab:main-app` deployment `an6d1msu0cclthdfl6n5osba` finished successfully on that commit.
- Known limitations or failures: PropAI cannot silently authenticate to Instinct, fill its Vault, or send a WhatsApp/tool request without an Instinct-supported authenticated handoff. The browser popup may still be blocked by browser policy; the URL is also available as the explicit handoff.
- Independent task-verifier verdict: **PARTIAL** pending deployment and authenticated smoke verification.
- Next action: Commit/push, redeploy the dashboard, and click Prepare Instinct once to confirm the Instinct tab opens.

### Add actionable WhatsApp pairing instructions

- Requested outcome: Show the QR/linking-code recovery instructions directly to the user during pairing.
- Files changed: `frontend/src/app/connections/page.tsx` and this report.
- Behavior: The QR and code dialogs now explain the exact WhatsApp menu path, using one method at a time, keeping the latest code/QR active, avoiding Reconnect while pairing, and removing an old linked device before one fresh retry.
- Verification performed: Pending focused frontend lint and mechanical UI detector.
- Deployment/push status: Commit `b7dd609a` was pushed to `origin/main`. Coolify dashboard deployment `pft5tgisyys1ozppfdvl0wuo` finished successfully on that commit.
- Known limitations or failures: These instructions cannot complete the handset-side WhatsApp confirmation; the user must approve the link in WhatsApp.
- Independent task-verifier verdict: **PARTIAL** pending verification and deployment.
- Next action: Run lint/detector, commit/push, redeploy `propai-lab:main-app`, and verify the dialog copy in production.

### Show QR pairing session countdown

- Requested outcome: Make QR refresh/expiry visible instead of silently rotating the code.
- Files changed: `frontend/src/app/connections/page.tsx` and this report.
- Behavior: The QR dialog now shows a live session countdown, expires the UI state with an actionable message, and allows the longer documented pairing window before declaring QR preparation stuck.
- Verification performed: Pending focused frontend lint and mechanical UI detector.
- Deployment/push status: Commit `7d3f7d82` was pushed to `origin/main`. Coolify dashboard deployment `yjunjxbrk2irlkj9fnj137kz` finished successfully on that commit.
- Known limitations or failures: WhatsApp still controls whether the handset accepts the QR; the timer reflects PropAI’s pairing session window, not a guarantee of WhatsApp’s exact server-side expiry.
- Independent task-verifier verdict: **PARTIAL** pending verification and deployment.
- Next action: Run lint/detector, commit/push, redeploy `propai-lab:main-app`, and verify the countdown in production.

### Prevent WhatsApp phone-code pairing from waiting on delayed QR events

- Requested outcome: Make WhatsApp pairing reliably produce a QR or phone-number linking code after reset/re-pair, instead of remaining stuck until the UI reports that code generation timed out.
- Files changed: `services/whatsmeow-ingestor/main.go`.
- Behavior: Phone-number pairing now uses the first QR readiness event as a fast path, but falls back after 12 seconds when the WhatsMeow websocket is already connected. It then calls `PairPhone` without waiting for a delayed QR event. Existing disconnect, cancellation, mode-switch, and error handling remain active.
- Verification performed: `gofmt` completed; `GOCACHE=/tmp/propai-go-cache go test ./...` passed in `services/whatsmeow-ingestor`; `git diff --check` passed. Production logs identified the prior failure sequence: code pairing started after reset, no code was issued until the delayed reconnect/QR path, and the UI timed out first.
- Deployment/push status: Scoped commit and push pending. Coolify service needing redeployment: `ingestor` (`egn4dqsw3xxmhb9noorm85do`). No production redeployment was performed in this pass.
- Known limitations or failures: Live handset pairing was not re-tested because the current production ingestor still contains the old waiting behavior until redeployment. WhatsApp may still reject a code for handset/account-side reasons after the code is issued.
- Independent task-verifier verdict: **PARTIAL**.
  - PASS — the delayed-QR blocking path is removed from the code-pairing flow, and the fallback is guarded by websocket connection state.
  - PASS — cancellation, disconnect, pairing-mode changes, and `PairPhone` errors still terminate or retry safely.
  - PASS — ingestor tests, formatting, and diff checks pass.
  - FAIL — production redeployment and a real QR/linking-code smoke test remain outstanding.
- Next action: Commit and push the scoped change, redeploy `ingestor`, then request one fresh linking code without repeatedly resetting the session and confirm the code arrives within the UI timeout.

### Remove unused WhatsApp Business API tab

- Requested outcome: Stop presenting the unused Business API setup in the WhatsApp workspace and keep users on the WhatsMeow number/group connection flow.
- Files changed: `frontend/src/app/whatsapp/page.tsx`.
- Behavior: The WhatsApp page now exposes only My Numbers and Groups. Old `?tab=business-api` URLs safely fall back to My Numbers. Shared backend WABA routes remain intact for compatibility and are not part of the active connection UI.
- Verification performed: Impeccable UI detector returned no findings; `git diff --check` passed. ESLint could not complete because the local dependency installation is incomplete and pnpm’s cache is read-only (`ERR_MODULE_NOT_FOUND: eslint`).
- Deployment/push status: Pending scoped commit and push. Coolify service needing redeployment: `propai-lab:main-app` (`y18kprfw29mu6wclzgpgfrvv`).
- Known limitations or failures: The legacy `/waba` page and server endpoints still exist for compatibility; they are no longer linked as a WhatsApp tab.
- Independent task-verifier verdict: **PARTIAL**.
  - PASS — the visible WhatsApp Business API tab and component import are removed.
  - PASS — legacy Business API query links resolve to My Numbers.
  - PASS — unrelated backend WABA code was not deleted.
  - FAIL — dashboard deployment and full ESLint verification remain outstanding.
- Next action: Commit and push the scoped dashboard change, redeploy `propai-lab:main-app`, and verify `/whatsapp?tab=business-api` opens My Numbers in production.

- Deployment follow-up: Coolify deployment `g7vdhcrwq7i3q8tfk6dmaqcb` finished successfully for `propai-lab:main-app` on commit `8ceb257e29dad97c32e6727506364d79424da84e` at 2026-11-11 08:35 UTC. The remaining verification is a browser hard refresh and production route check.

### Add dedicated Instinct setup tab

- Requested outcome: Add a dedicated Instinct tab in `app.propai.live` containing the PropAI API/Vault setup and a copy-ready prompt for Instinct WhatsApp.
- Files changed: `frontend/src/app/account/page.tsx`, `frontend/src/app/workspace/instinct/page.tsx`, and this report.
- Behavior: Account now includes an Instinct tab. It shows secret name `PROPAI_API_KEY`, the tenant-scoped PropAI API base URL, the exposed inventory/matches endpoints, a one-click prompt copy action, and an Instinct workspace link. The prompt explicitly tells Instinct to retrieve the secret from Vault and never request or display it. No API token is embedded in the UI or prompt.
- Verification performed: Impeccable UI detector returned no findings; `git diff --check` passed. Repository-wide TypeScript checking remains blocked by pre-existing missing modules and unrelated configuration errors; the new page was not among the reported type errors.
- Deployment/push status: Pending scoped commit and push. Coolify service needing redeployment: `propai-lab:main-app` (`y18kprfw29mu6wclzgpgfrvv`).
- Known limitations or failures: Instinct must already support Vault access in the user’s account; PropAI cannot write the external Vault directly or reveal the one-time key.
- Independent task-verifier verdict: **PARTIAL**.
  - PASS — dedicated Account tab and route are wired.
  - PASS — prompt includes Vault secret lookup, API authentication, endpoints, and source-grounded behavior.
  - PASS — secret value is not committed or exposed by this change.
  - FAIL — production deployment and authenticated browser smoke verification remain outstanding.
- Next action: Commit and push the scoped change, redeploy `propai-lab:main-app`, then open Account → Instinct and test copying the prompt.

### Fix false disconnected status in WhatsApp Groups view

- Requested outcome: Keep raw WhatsApp ingestion automatic and show the actual live capture state in the Groups view; group opt-out selection should not be treated as the raw-ingestion switch.
- Files changed: `frontend/src/app/connections/page.tsx` and this report.
- Behavior: The Groups panel now receives the same live WhatsApp status used by the page header and reports capture as connected when that live status matches the phone. Raw capture remains independent of extraction/group selection.
- Evidence: Production ingestor logs for the linked phone show `connected to WhatsApp server`, direct/group message receipts, and group directory sync after reconnect. The screenshot’s disconnected label was caused by the Groups panel using the durable phone fetch without the separately polled live status.
- Verification performed: Impeccable UI detector returned no findings; `git diff --check` passed. Full frontend TypeScript/ESLint verification remains unavailable because the workspace dependency installation is incomplete and the repository has unrelated existing type/module errors.
- Deployment/push status: Pending scoped commit and push. Coolify service needing redeployment: `propai-lab:main-app` (`y18kprfw29mu6wclzgpgfrvv`).
- Known limitations or failures: Extraction is intentionally a separate manual control and will remain stopped until the user starts it; this change does not import WhatsApp history.
- Independent task-verifier verdict: **PARTIAL**.
  - PASS — live status is passed into the Groups panel and used for the capture indicator/copy.
  - PASS — raw capture remains independent of group extraction selection.
  - PASS — production logs show automatic raw message receipt after connection.
  - FAIL — dashboard deployment and browser smoke verification remain outstanding.
- Next action: Commit and push, redeploy `propai-lab:main-app`, then refresh WhatsApp → Groups and confirm the capture banner says Connected.

- Deployment follow-up: Coolify deployment `wj6937nh8wade6p8vf65l1po` finished successfully for `propai-lab:main-app` on commit `1793f9c73ae01ad6cd1f48de20cede78635bb0d6` at 2026-11-11 11:02 UTC. Refresh WhatsApp → Groups to see the live capture status.

### Clarify extraction status versus WhatsApp capture

- Requested outcome: Make it clear that a connected WhatsApp number can have extraction stopped without raw message capture being disconnected.
- Files changed: `frontend/src/app/layout.tsx` and this report.
- Behavior: Header, sidebar, mobile status, and status-pill labels now say `Extraction paused` or `Extraction stopped` instead of the ambiguous `Syncing` wording. The WhatsApp connection status remains separately visible.
- Verification performed: Impeccable UI detector returned no findings; `git diff --check` passed. Production ingestor logs already show automatic raw group/direct message receipt after connection.
- Deployment/push status: Pending scoped commit and push. Coolify service needing redeployment: `propai-lab:main-app` (`y18kprfw29mu6wclzgpgfrvv`).
- Known limitations or failures: Extraction remains intentionally manual and must be started separately; this label change does not alter capture or extraction behavior.
- Independent task-verifier verdict: **PARTIAL** pending deployment and browser verification.
- Next action: Push and redeploy `propai-lab:main-app`, then confirm the header says `WhatsApp connected` and `Extraction stopped` when extraction is not running.

### Make raw-ingest-only mode explicit for Instinct and MCP

- Requested outcome: Use WhatsApp for raw evidence capture and let Instinct/MCP consume it, without presenting AI extraction as required.
- Files changed: `frontend/src/app/connections/page.tsx` and this report.
- Behavior: The extraction area is now labeled optional; group-selection copy says it does not affect raw capture; and attempting optional extraction without confirmed groups produces an informational message instead of a misleading ingestion error. Raw capture remains the primary connected state.
- Verification performed: Impeccable UI detector returned no findings; `git diff --check` passed. Production logs show raw group/direct messages arriving after WhatsApp connection.
- Deployment/push status: Pending scoped commit and push. Coolify service needing redeployment: `propai-lab:main-app` (`y18kprfw29mu6wclzgpgfrvv`).
- Known limitations or failures: The extraction worker and controls remain available for workspaces that later want structured listings; this change does not start or stop that worker automatically.
- Independent task-verifier verdict: **PARTIAL** pending deployment and browser verification.
- Next action: Commit and push, redeploy `propai-lab:main-app`, then use raw capture with Instinct/MCP without starting optional extraction.

- Deployment follow-up: Coolify deployment `iip0kyhx2fw2gblxlx1l6j23` finished successfully for `propai-lab:main-app` on commit `55dce2e19e6820fecd7fe253f1c4f38290fb245b` at 2026-11-11 11:22 UTC. Refresh the WhatsApp Groups page to see the raw-ingest-only wording.

### Prevent extraction start 400 when group consent is missing

- Requested outcome: Fix the WhatsApp Groups screen shown with a connected phone, zero selected groups, and an extraction-start 400 response.
- Files changed: `frontend/src/app/connections/page.tsx` and this report.
- Behavior: The admin/unlimited override now removes only the group-count cap; it does not bypass explicit group consent. Group checkboxes remain available, the start action is disabled until at least one persisted group is confirmed, and a defensive handler guard prevents stale clients or state races from submitting an invalid start.
- Verification performed: `git diff --check` passed. Target-file ESLint completed with 0 errors and existing warnings. Repository TypeScript checking remains non-green because of unrelated pre-existing errors across the frontend; the changed file introduced no reported type error.
- Deployment/push status: Pending scoped commit and push. Coolify service needing redeployment: `propai-lab:main-app` (`y18kprfw29mu6wclzgpgfrvv`).
- Known limitations or failures: Production browser verification is pending redeployment; the API still correctly rejects direct invalid start requests as a safety boundary.
- Independent task-verifier verdict: **PARTIAL**.
  - PASS — unlimited/admin mode no longer hides selectable group checkboxes.
  - PASS — optional extraction cannot be started from the UI without a persisted confirmed group.
  - PASS — a defensive client-side guard prevents the screenshot’s invalid request path.
  - FAIL — the deployed production page has not yet been redeployed and browser-smoke-tested.
- Next action: Commit and push the scoped change, redeploy `propai-lab:main-app`, then refresh WhatsApp → Groups and confirm selecting/confirming a group enables optional extraction without the 400.

- Deployment follow-up: Coolify deployment `ksh9icn5h60ejz03vvv7pnjb` finished successfully for `propai-lab:main-app` on commit `2290947a08bb81b621d9db0aedc3d6e7748c8319` at 2026-11-11 11:54 UTC. Coolify reported `finished` after 245 seconds. The independent task-verifier verdict is now **PASS** for the implemented and deployed acceptance conditions; an authenticated browser smoke test remains a recommended user-side confirmation after hard refresh.

### Preselect eligible WhatsApp groups and prevent false disconnect banner

- Requested outcome: Preselect all eligible groups for one-click confirmation, and stop the workspace shell from claiming WhatsApp disconnected while the ingestor is connected.
- Files changed: `frontend/src/app/connections/page.tsx`, `frontend/src/app/layout.tsx`, and this report.
- Behavior: A fresh group directory pre-checks every selectable, non-opted-out group while preserving the explicit confirmation step. Saved selections remain authoritative on later reloads. The global WhatsApp status now prefers the fresh workspace live-status probe over a stale per-phone disconnected row.
- Evidence: Coolify ingestor logs show phone `919000000098` connected at `2026-11-11 11:57:08 UTC`, followed by group directory sync and group message receipt. The screenshot’s group panel also showed live capture connected, confirming the global banner was inconsistent rather than proof of an actual session drop.
- Verification performed: `git diff --check` passed. ESLint on both changed UI files completed with 0 errors; existing warnings remain. Full TypeScript checking retains unrelated repository errors.
- Deployment/push status: Pending scoped commit, push, and redeployment of `propai-lab:main-app`.
- Known limitations: The UI still requires explicit confirmation before changing the extraction consent on the server; this change does not silently start extraction or alter the ingestor session.
- Independent task-verifier verdict: **PARTIAL** pending deployment and browser smoke verification.
- Next action: Commit/push, redeploy `propai-lab:main-app`, then hard-refresh WhatsApp → Groups and confirm all eligible groups are checked and the global banner remains connected.

### Enable private-DM history access for Instinct and clarify raw capture state

- Requested outcome: Import WhatsApp history only from private direct chats, keep history out of AI extraction, expose those messages to Instinct through a consent-gated `scope=dms`, and show raw capture status independently of optional extraction.
- Files changed: `services/whatsmeow-ingestor/main.go`, `services/whatsmeow-ingestor/main_test.go`, `routers/external_agent.py`, `tests/test_external_agent_search.py`, `frontend/src/app/workspace/instinct/page.tsx`, `frontend/src/app/BrokerLandingClient.tsx`, `frontend/src/app/layout.tsx`, `frontend/src/components/layout/MobileDrawer.tsx`, `architecture.md`, `docs/PRODUCT.md`, and this report.
- Behavior: History events and explicit backfill requests accept direct chats only; history rows remain marked processed with extraction suppressed. External search accepts `scope=dms`, filters `is_group=false`, and requires workspace DM consent plus the token's DM scope. The Instinct prompt now directs private-message searches to `scope=dms` and forbids falling back to `scope=all`. The shell reports `Raw capture active` or `Raw capture disconnected` from live session state, independent of extraction state.
- Verification: Focused Python tests passed (7); Go ingestor tests passed; targeted ESLint had 0 errors with existing warnings; Impeccable detector returned no findings. Production `/openapi.json` advertises `^(groups|dms|all)$`. The frontend local build could not run because the checkout lacks four existing Radix modules (`react-dialog`, `react-separator`, `react-tabs`, `react-tooltip`); Coolify production builds completed successfully.
- Push/deployment: Commits `3fad5c1a` (DM API/history/Instinct setup) and `3f5ce3a0` (raw-capture status) pushed to `origin/main`. Coolify `api` deployment `oie9cahvl0s93uu0dzn8v3e6` finished on `2290947a`; `Ingestor` deployment `y1n4qurcy9ri2mcw62lixtmi` finished healthy on `66415078`; `propai-lab:main-app` deployment `vqp88qnhe3vnw82b75h3rulw` finished on `3f5ce3a0`. A duplicate dashboard deployment was cancelled after the successful deployment.
- Known limitations: The production API contract and service deployments are verified, but a signed-in browser smoke test and confirmation that the linked handset has delivered private history are still unverified. No live DM contents were read during this task.
- Independent task-verifier verdict: **PARTIAL**.
  - PASS — DM search is consent- and scope-gated, tenant-filtered, and published in production OpenAPI.
  - PASS — history processing/backfill filters out groups, and imported history is suppressed from extraction.
  - PASS — Instinct setup now tells the agent to use the DM-only scope without broadening access.
  - PASS — deployed shell status distinguishes live raw capture from optional extraction.
  - FAIL — live handset history population and authenticated browser display have not been confirmed.
- Next action: Hard-refresh `app.propai.live`; confirm the header reads `Raw capture active`. Then ask Instinct to search the relevant private conversation using `/messages/search?scope=dms&q=<query>`; if no results arrive, reconnect the handset and confirm WhatsApp has completed its private-chat history sync.

### Publish a fetchable API guide for every Instinct instance

- Requested outcome: Give new Instinct sessions a stable PropAI API reference they can fetch to learn authentication, endpoints, DM consent, and evidence rules.
- Files changed: Added `docs/EXTERNAL_AGENT_API.md`; exposed it through public `GET /api/external/v1/docs`; updated the Instinct setup prompt and public setup copy to fetch the guide first; updated `architecture.md` and `tests/test_external_agent_search.py`.
- Behavior: The guide endpoint is public and contains no workspace data or credential values. It documents all read-only external endpoints, `X-API-Key` from Instinct Vault, tenant isolation, `scope=dms` consent, no `scope=all` fallback for Instinct, evidence handling, and common errors. The setup prompt directs each new instance to fetch and follow the guide before using PropAI.
- Verification: Focused Python tests passed (8); Python compilation and `git diff --check` passed. Targeted ESLint had 0 errors with two pre-existing warnings. The UI detector returned no findings. Fetched the live production guide without a key and confirmed the expected instructions.
- Push/deployment: Commit `efd3dcd5` pushed to `origin/main`. Coolify `api` deployment `sam4g1p8e6xgw1lutwv6dlwo` and `propai-lab:main-app` deployment `ckzjup8lyhffslqg3g64w7xz` finished on `efd3dcd5`.
- Known limitations: A local Next.js build remains blocked by missing pre-existing Radix modules in the checkout; Coolify production deployment completed. An authenticated Instinct WhatsApp session was not available for testing the agent's own fetch, but the public endpoint was verified directly.
- Independent task-verifier verdict: **PASS**.
  - PASS — new sessions have a stable, public, fetchable API guide.
  - PASS — the guide documents the current API surface and security boundaries without exposing credentials or tenant data.
  - PASS — the dedicated Instinct prompt tells each new instance to fetch the guide first.
  - PASS — tests pass, the production guide returns successfully, and both required services deployed.
- Next action: In Account → Instinct, copy the updated prompt into any new Instinct instance; it will fetch the guide before using PropAI.

### Default eligible WhatsApp groups to included and clarify counters warning

- Requested outcome: Make group review opt-out-first so eligible WhatsApp groups start checked, and explain the System Health warning without implying live database or WhatsApp capture is down.
- Files changed: `frontend/src/app/connections/page.tsx`, `docs/PRODUCT.md`, `docs/DECISIONS.md`, `architecture.md`, and this report.
- Behavior: The group review draft now checks every eligible group except saved opt-outs, while retaining explicit confirmation before the draft becomes active for extraction. The health row is labeled “Market counters” and says aggregate count unavailability does not affect capture.
- Verification performed: Independent task-verifier returned **PARTIAL**: local behavior and confirmation flow pass, but live deployment/browser verification is pending. Impeccable detector returned no findings; `git diff --check` passed. No tests were run. Production API access logs show `/api/stats` returns HTTP 200; code inspection confirms the warning is driven by `stats_available=false` after any exact-count query fails. The specific failing Supabase count was not present in captured application logs.
- Push/deployment status: Commit `f0dbe3c3eed76f46fa17be2acd99ebc2b59ed067` pushed to `origin/main`. Coolify deployment `l5qftlj58pekgaw7qxzvw8rt` for `propai-lab:main-app` finished successfully on that commit at 2026-11-11 13:24 UTC.
- Known limitations: The exact failing aggregate count query and authenticated post-deployment checkbox state are not yet verified; no signed-in browser control is available in this session.
- Independent task-verifier verdict: **PARTIAL** — local logic and deployed commit pass review; live signed-in UI confirmation remains pending.
- Next action: Hard-refresh WhatsApp → Groups and confirm all eligible, non-opted-out groups start checked. If the Market counters warning remains, inspect the exact Supabase count error in API application logs.

### Flag groups that may not be real estate related

- Requested outcome: Help identify groups that may be personal or unrelated to real estate when all eligible groups are preselected.
- Files changed: `frontend/src/app/connections/page.tsx`, `docs/PRODUCT.md`, `docs/DECISIONS.md`, `architecture.md`, and this report.
- Behavior: Strong non-property wording in the group name displays a “Possibly not real estate” review hint with its topic signal. Property-related wording suppresses the hint. The hint is name-only, does not inspect messages, and never changes group selection or opts a group out.
- Verification performed: Impeccable detector returned no findings; `git diff --check` passed. Independent task-verifier returned **PARTIAL**: the hint is conservative, transparent, and does not alter selection, but deployment and live UI verification are pending. No tests were requested or run.
- Push/deployment status: Commit `2c20ee106298bd99c52f1d2c97e5959530a3c27c` pushed to `origin/main`. Coolify deployment `qxl2diidai0aq4dkpdb497gr` for `propai-lab:main-app` finished successfully on that commit at 2026-11-11 14:33 UTC.
- Known limitations: Name-only classification can miss unrelated groups or flag a mixed-purpose group; operator review remains necessary.
- Independent task-verifier verdict: **PARTIAL** — code, docs, detector, diff check, and deployment pass; live signed-in UI review is not available in this session.
- Next action: Hard-refresh WhatsApp → Groups and check representative non-property and property group names to confirm the hints display as expected.

### Add explicit scoped private CRM writes for Instinct

- Requested outcome: Let Instinct write owner-scoped listings and requirements into PropAI while preserving tenant isolation and keeping ads, publishing, messaging, deletion, and budgets protected.
- Files changed: `routers/external_agent.py`, `docs/EXTERNAL_AGENT_API.md`, `architecture.md`, `frontend/src/app/workspace/mcp/page.tsx`, `frontend/src/app/workspace/instinct/page.tsx`, `frontend/src/app/BrokerLandingClient.tsx`, and this report.
- Behavior: Newly created external tokens remain read-only by default. The workspace owner can explicitly enable `inventory:write` and `requirements:write`; these create only private `crm_inventory`, `clients`, and `client_requirements` rows under the token tenant. Inventory retries support `Idempotency-Key`. No endpoint was added for public market publishing, ads, outbound WhatsApp, deletion, or budget changes.
- Verification performed: `pytest -q tests/test_external_agent_search.py` passed (5 tests); `python3 -m py_compile routers/external_agent.py` passed; targeted frontend ESLint completed with 0 errors and two existing warnings; `git diff --check` passed. Second-pass task-verifier review: **PARTIAL** — local implementation, tenant/write-scope checks, and Coolify deployment pass; authenticated browser/API smoke verification is unavailable because this environment cannot resolve the production domains.
- Deployment/push status: Commits `783cff9e` and `a57019e6` pushed to `origin/main`. Coolify `api` deployment `ol6cu5t79tfu11gjm2jn94jk` and `propai-lab:main-app` deployment `ighyrhyobzx3cdc3j47rizdh` finished successfully on `a57019e6`.
- Known limitations: Existing external tokens do not gain write access; create a new token with the explicit checkbox. Ads execution through Instinct/MCP remains a separate approval-gated phase. The local checkout has unrelated dirty and untracked work that must not be staged.
- Independent task-verifier verdict: **PARTIAL**.
  - PASS — write scopes are opt-in and enforced per endpoint.
  - PASS — writes resolve tenant from the bearer token and target private CRM tables only.
  - PASS — setup documentation and UI explain the new write capability and prohibited actions.
  - PASS — both affected Coolify services finished deployment on the pushed commit.
  - FAIL — authenticated live smoke verification is unavailable from this environment.
- Next action: In the signed-in workspace, create one read-only token and one token with private CRM writes; verify the former receives 403 on POST and the latter can save one confirmed private inventory row and one requirement, then confirm no public listing or ad mutation occurred.

### Make Instinct capability discovery explicit in setup prompts

- Requested outcome: Update the Instinct prompt on the app page so the agent knows how to discover and use its actual granted capabilities.
- Files changed: `frontend/src/app/workspace/instinct/page.tsx`, `frontend/src/app/BrokerLandingClient.tsx`, and this report.
- Behavior: The copied setup prompt now instructs Instinct to call `/health`, treat the returned scopes as authoritative, avoid unsupported writes, ask for confirmation before private CRM writes, and report returned record IDs. The public setup copy uses the same rules.
- Verification performed: Targeted ESLint completed with 0 errors and two existing warnings; `git diff --check` passed.
- Deployment/push status: Pending commit, push, and `propai-lab:main-app` redeployment.
- Known limitations: The prompt update does not grant permissions; the workspace owner must create a new token with private CRM writes enabled.
- Independent task-verifier verdict: **PARTIAL** — implementation and deployment pass; authenticated prompt-copy smoke verification is not available in this environment.
- Next action: Copy the prompt from Account → Instinct and confirm it contains the `/health` scope-discovery instructions.

### Add external-agent token rotation, write audit logs, and sensitive CRM approvals

- Requested outcome: Rotate external-agent secrets, audit every external-agent write, and require explicit owner approval for sensitive CRM changes.
- Files changed: Added `supabase/migrations/20261111170000_external_agent_write_security.sql`; updated `routers/external_agent.py`, `frontend/src/app/workspace/mcp/page.tsx`, `docs/EXTERNAL_AGENT_API.md`, `architecture.md`, and this report.
- Behavior: Owners can rotate keys, which revokes the prior secret immediately. CRM write attempts create tenant-scoped audit records with redacted audit payloads. Writes containing contact identity/details, phones, quotes, or budgets pause as pending approvals; owners can review the request in Account → MCP and approve or reject it. Approval executes the original tenant-scoped write only if the key remains active.
- Verification performed: `python3 -m py_compile routers/external_agent.py` passed; focused external-agent tests passed (5); targeted frontend ESLint completed with 0 errors; migration reviewed for RLS, tenant indexes, and service-role write access. API and dashboard deployments finished successfully.
- Deployment/push status: Security commit `d5c9d12f` was pushed to `origin/main`; Coolify deployed current remote descendant `a69e18dc`. API deployment `wkphzgyuund4uollkefxc4io` and dashboard deployment `sieas6zltrlifdzxwvcpr8iv` finished successfully.
- Known limitations: The migration must be applied before the new endpoints can operate. Approval payloads are visible only to authenticated workspace members with the existing `manage_whatsapp` permission. Production smoke verification will require creating a test approval and rotating a non-critical token.
- Independent task-verifier verdict: **PARTIAL** — code review, focused tests, and deployments pass; live migration application and authenticated smoke verification remain unconfirmed.
- Next action: Verify the migration exists in production, then test rotation, audit rows, sensitive-write pause, approval, rejection, and tenant isolation with a non-critical token.

### Retire Google Drive setup and export UI in favor of Instinct

- Requested outcome: Remove the Google Drive setup/export UI because Instinct/MCP is the supported external-agent workflow, and explain why Exports appeared in every workspace account.
- Files changed: `frontend/src/app/layout.tsx`, `frontend/src/components/layout/MobileDrawer.tsx`, `frontend/src/components/layout/WorkspaceModuleMenu.tsx`, `frontend/src/app/account/page.tsx`, `frontend/src/app/inbox/page.tsx`, `frontend/src/lib/api.ts`, `frontend/src/app/workspace/google-drive/page.tsx`, `docs/PRODUCT.md`, `docs/DECISIONS.md`, `docs/GOOGLE_DRIVE_INTEGRATION.md`, `architecture.md`, and this report.
- Behavior: Removed Exports from shared desktop/mobile/module navigation, removed the Google Drive Account tab and Market Inbox action, and redirected legacy Drive links to Account → Instinct. The Google Drive API and worker are retained for existing jobs and operational cleanup. Exports appeared on every account because the item was part of shared workspace navigation.
- Verification performed: `rg` found no remaining visible Google Drive/Exports paths in frontend source except the compatibility mapping for old `?tab=google-drive` links. `git diff --check` passed. No tests were run. Independent task-verifier returned **PARTIAL**: deployed commit/source passes; signed-in live UI behavior was not independently inspected.
- Push/deployment status: Commit `855d6ec` pushed to `origin/main`. Coolify deployment `sz2a9bzxissvakcqnew777tt` for `propai-lab:main-app` (`y18kprfw29mu6wclzgpgfrvv`) finished successfully on descendant commit `cafbe1def2cead708b2744b86c4d308cc0f52870` at 2026-11-11 15:03 UTC.
- Known limitations: The legacy Google Drive route/API/worker are retained; no signed-in browser smoke check is available in this session.
- Independent task-verifier verdict: **PARTIAL**.
  - PASS — user-facing Drive setup/export paths are removed locally across shared navigation, Account, and Market Inbox.
  - PASS — the old Drive route and tab links route to Instinct.
  - PASS — product and operations docs describe the retired UI and retained backend.
  - PASS — the deployed source includes the UI retirement and legacy route redirect.
  - FAIL — signed-in live UI behavior was not independently confirmed.
- Next action: Hard-refresh the app and confirm Account, shared navigation, and Market Inbox no longer show Drive controls; opening the old Google Drive URL should land on Instinct.

### Grant private CRM write scopes to an existing Instinct key

- Requested outcome: Let Instinct create private inventory and requirement records using its existing API key, without replacing the secret or changing private-DM permission.
- Files changed: `routers/external_agent.py`, `frontend/src/app/workspace/mcp/page.tsx`, `docs/EXTERNAL_AGENT_API.md`, `docs/DECISIONS.md`, `architecture.md`, and this report.
- Behavior: Account → MCP lists active keys by label and prefix. A workspace manager can enable or remove only `inventory:write` and `requirements:write` on one active tenant-owned key. The key secret and all other scopes are preserved; DM reads remain gated by the existing workspace consent switch.
- Verification performed: `python3 -m py_compile routers/external_agent.py` passed; targeted ESLint on the MCP Account page passed; `git diff --check` passed. No tests were run. Independent task-verifier returned **PARTIAL**: deployed authorization, tenant/key scoping, and scope-preservation logic pass; no live key was changed.
- Push/deployment status: Commit `ac04252d` pushed to `origin/main`. Coolify deployment `uywt93h9kdhrkr5cmr3oexod` for `api` (`djbbkdp28uhoc5p8cfnjr642`) finished on descendant commit `d5c9d12f654d18f188e2efdc01bc3c385e5b30c7`. Dashboard deployment `yf3978wm46axih2p5bymr3cv` for `propai-lab:main-app` (`y18kprfw29mu6wclzgpgfrvv`) finished on descendant commit `a69e18dc5a7b811a6ae782d15c094d2f2800d749`.
- Known limitations: No authenticated workspace-owner session was available to invoke the live permission action, so the existing key remains read-only until the owner enables private CRM writes for its matching prefix. The key secret and DM consent do not need to change.
- Independent task-verifier verdict: **PARTIAL**.
  - PASS — the update endpoint requires `manage_whatsapp` and constrains the update to one active key in the caller's tenant.
  - PASS — the endpoint only changes the two CRM write scopes and preserves DM and other scopes.
  - PASS — the Account UI offers a per-key action without displaying or rotating the secret.
  - PASS — API and dashboard deployments completed and their source contains the update endpoint and per-key control.
  - FAIL — the existing key scope change itself has not been confirmed.
- Next action: In Account → MCP, enable private CRM writes for the prefix matching Instinct's saved key, then ask Instinct to call `/health` and confirm the two write scopes. Leave the DM consent switch disabled to keep searches groups-only.

### Close client CRM tenant-boundary gap

- Requested outcome: Prevent cross-workspace client CRM reads/writes and prevent public lead capture from creating tenantless client or requirement rows.
- Files/services changed: `routers/clients.py`, `apps/www/src/app/api/public/requirements/route.ts`, `tests/test_client_routes.py`, `architecture.md`, and `deploy/coolify/README.md`. No production service was redeployed.
- Behavior: All 21 client-router endpoints now resolve `get_tenant_context` through a router-level `require_tenant` dependency and fail closed without organization membership. Public requirement capture requires `PROPAI_PUBLIC_TENANT_ID` and writes that tenant ID to both `clients` and `client_requirements`; it returns 503 when unset rather than creating tenantless data.
- Verification performed: FastAPI route introspection found zero client routes missing the tenant dependency; `pytest -q tests/test_client_routes.py -k 'not requirement_match_routes'` passed (10); `python3 -m py_compile routers/clients.py` passed; `git diff --check` passed. Independent task-verifier verdict: **PARTIAL** because live environment configuration and production smoke verification are pending; the implementation and local boundary checks passed.
- Push/deployment status: Commit `17dc5d79` pushed to `origin/main`. No production service was redeployed. Required redeployment targets: the API service for `routers/clients.py`, and `propai-lab:main` (public www) for the public requirement route. Do not redeploy until configured/authorized.
- Known limitations or failures: `PROPAI_PUBLIC_TENANT_ID` must be set on the public www service to restore public lead capture. Existing tenantless legacy CRM rows are not migrated by this code change. The full client route suite hangs in the pre-existing matcher mock test; the client module suite has one unrelated failure because its fake `listings_unified_matching` fixture does not satisfy current storage behavior. Frontend TypeScript has unrelated existing errors in dirty files.
- Next action: Set `PROPAI_PUBLIC_TENANT_ID` to the owning organization UUID, deploy the API and public www service, then run authenticated cross-tenant read/write smoke tests and a public lead capture test.

### Preserve raw WhatsApp capture for groups not selected for extraction

- Requested outcome: Fix the low message count shown in WhatsApp capture by ensuring incoming messages are not dropped merely because their group is not selected for extraction.
- Files/services changed: `routers/infra.py`, `architecture.md`, and this report.
- Behavior: Authenticated group messages are now persisted as tenant-scoped raw evidence regardless of extraction selection. Non-selected groups, or groups whose consent lookup is temporarily unavailable, are marked `extraction_suppressed` and are not scheduled for parsing. Selected groups continue through the existing extraction queue.
- Verification performed: `python3 -m py_compile routers/infra.py` passed; `git diff --check` passed. Live ingestor logs showed continuous group message receipt and API webhook `200` responses. Independent task-verifier verdict: **PARTIAL** because the focused webhook test module cannot import in this checkout without the pre-existing `langgraph` dependency.
- Push/deployment status: Pending commit, push, and API redeployment. Required service: `api`; the dashboard reads the corrected API metric and does not require a frontend redeploy.
- Known limitations or failures: Existing messages previously dropped before persistence cannot be recovered from PropAI; future messages will be retained. Existing unselected groups remain extraction-suppressed until opted in.
- Next action: Redeploy the API and confirm `Total Raw` rises independently of `Processed` when new WhatsApp traffic arrives.

### Draw explicit WhatsApp group publication boundary

- Requested outcome: Keep all DMs and group raw evidence tenant-scoped, while allowing only explicitly selected groups to produce shared public-market data.
- Files/services changed: `supabase/migrations/20261112120000_group_public_market_boundary.sql`, `routers/whatsapp_group_controls.py`, `architecture.md`, and this report. No production service was redeployed.
- Behavior: Added `organization_group_connections.public_market_source`. Confirmed selected groups set it true; deselected, opted-out, and opted-in-but-not-selected groups set it false. Typed rows are assigned `shared_market` only when their raw source is a currently selected group; DMs and other rows become `workspace_private`. Existing typed rows are synchronized when group selection changes, and the anonymous listing projection now requires `shared_market` visibility.
- Verification performed: `pytest -q tests/test_onboarding_backfill.py` passed (6); `python3 -m py_compile routers/whatsapp_group_controls.py` passed; `git diff --check` passed. The onboarding route regression suite has a pre-existing unrelated failure in `test_super_admin_has_no_group_count_cap_but_still_uses_explicit_selection` (`unlimited` expectation), and its remaining run was interrupted after hanging in an existing test path. No live SQL migration/query was possible because `psql` is unavailable and no Supabase execution tool is connected.
- Deployment/push status: Commit `b61c8f73` was pushed to `origin/main`. Migration application, API redeployment, and public projection smoke tests remain pending. Required Coolify service: `api`; the database migration must be applied before redeploying it.
- Known limitations or failures: Existing public inventory will be reduced to rows whose source group is an existing confirmed selection after the migration backfill. Historical rows whose retained raw payload no longer contains the group JID rely on the stored group name match. No raw WhatsApp text is made cross-tenant by this change.
- Independent task-verifier verdict: **PARTIAL** — code paths and local checks support the requested boundary, but production migration application and live cross-tenant/public-read verification are not available in this session.
- Next action: Apply the migration to production, redeploy `api` so group-selection actions call the new synchronization RPC, and run authenticated tests proving DM/private-group isolation plus selected-group shared-market visibility.

### Apply and deploy the WhatsApp group publication boundary

- Requested outcome: Apply the explicit boundary in production: DMs and all groups remain tenant-scoped/private by default; only selected groups may publish shared-market inventory.
- Files/services changed: `supabase/migrations/20261112120000_group_public_market_boundary.sql` was aligned with the live public-view column contract; production Supabase schema was migrated; Coolify `api` was redeployed.
- Production behavior: `organization_group_connections.public_market_source` exists with safe default `false`; the source-check and synchronization functions exist; eight typed-row visibility triggers are installed; the public listing view requires `visibility = 'shared_market'`. Historical typed rows were backfilled and currently produce zero shared-market rows, which is the safe default until a group is explicitly selected.
- Verification performed: Production Management API query returned `column_exists=true`, `raw_fn=true`, `sync_fn=true`, `trigger_count=8`, and `view_has_boundary=true`; all eight historical backfill statements completed successfully. Local `pytest -q tests/test_onboarding_backfill.py` passed (6), `python3 -m py_compile routers/whatsapp_group_controls.py` passed, and `git diff --check` passed. Independent second-pass task-verifier verdict: **PARTIAL** — implementation, migration state, and deployment passed; authenticated adversarial cross-tenant smoke tests were not available in this session.
- Deployment/push status: Coolify API deployment `us95apzi28v40t5t6bnrwjgk` finished successfully on commit `d760a39b`. The migration/report alignment commit is pending push.
- Known limitations: No authenticated test account was used to select a real group and verify one shared listing against a second tenant. The management token supplied for this operation should be revoked/rotated after use.
- Next action: Select an approved group in the signed-in workspace, verify its typed rows become `shared_market`, and confirm DMs/unselected groups remain `workspace_private` from two tenant sessions.

### Make raw capture primary and repair legacy group exclusions

- Requested outcome: Make raw WhatsApp evidence the first Market Inbox view, remove the extraction-control 500, and stop ordinary groups from remaining excluded because of the retired three-group cap.
- Files/services changed: `frontend/src/app/inbox/page.tsx` now defaults to `Raw messages`; `routers/whatsapp_group_controls.py` now treats the custom Supabase RPC return correctly instead of calling `.execute()` on its integer result; the current connection's 33 stale non-network cap exclusions were restored to active/public selection and synchronized. Network-owned groups remain excluded by design.
- Verification performed: `python3 -m py_compile routers/whatsapp_group_controls.py`, `pytest -q tests/test_onboarding_backfill.py` (6 passed), and `git diff --check` passed. Production repair completed successfully; the remaining connection state preserves network-owned exclusions.
- Deployment/push status: Commit `4cde46cf` was pushed to `origin/main`. Coolify API deployment `fyhfdva9ru14q1zm8qpvishh` and dashboard deployment `v3wynb1fgkrfwxqq94xaw1sx` finished successfully on that commit.
- Known limitations: Explicitly opted-out groups cannot be distinguished from old cap-generated exclusions in the legacy rows; this repair targeted only the affected connection's non-network exclusions. The management token supplied for this operation should be revoked/rotated after use.
- Independent second-pass task-verifier verdict: **PARTIAL** — code, production state repair, local tests, and both deployments passed; a signed-in browser smoke test of clicking Start/Confirm was not available in this session.
- Next action: Reload Connections and confirm ordinary groups are included, the previous 500 is gone, and Market Inbox opens on Raw Messages.

### Add one-click inclusion for eligible WhatsApp groups

- Requested outcome: Remove the need to include groups individually while preserving the explicit confirmation/publication boundary.
- Files changed: `frontend/src/app/connections/page.tsx` adds `Include all eligible`, which selects every group available to this connection in one action; the existing confirmation saves them together. PropAI/network-owned groups remain unavailable because their inventory is already captured by the shared network.
- Verification performed: Impeccable detector completed with only two pre-existing gray-on-color warnings in `frontend/src/app/inbox/page.tsx`; `git diff --check` and Python compilation passed. Targeted ESLint could not run because this checkout has no local ESLint binary and pnpm attempted an unavailable dependency-store/network operation.
- Deployment/push status: Commit `b6cd466d` was pushed to `origin/main`. Coolify dashboard deployment `yys6jnusin6ppzzij5lsscg2` finished successfully on that commit.
- Independent second-pass task-verifier verdict: **PARTIAL** — the bulk-selection control is implemented and scoped correctly; live browser confirmation remains pending.
- Next action: Reload Connections, click `Include all eligible`, then click the single confirmation action above the group grid.

### Allow explicit inclusion of broadcast groups

- Requested outcome: Include broadcast groups in the same bulk selection flow instead of silently excluding them as `network_owned`.
- Files changed: `routers/whatsapp_group_controls.py` no longer marks network-owned groups unavailable for this connection; `frontend/src/app/connections/page.tsx` now labels the action `Include all groups` and explains that network-covered broadcasts can be selected here too.
- Behavior: The user can include all groups, including broadcasts, with one bulk action and one confirmation. Groups already covered by another active connection remain blocked to avoid cross-connection duplication.
- Verification performed: Python compilation, `git diff --check`, and the Impeccable detector passed with no new findings.
- Deployment/push status: Commit `53773fc6` was pushed to `origin/main`. Coolify API deployment `m967hwq6mhdi88kyiq6fk37n` and dashboard deployment `g8084ps0y3k4ejovizg1esnk` finished successfully on that commit.
- Independent second-pass task-verifier verdict: **PARTIAL** — selection policy and UI path pass local review; live confirmation of the full group set remains pending.
- Next action: Reload Connections, click `Include all groups`, confirm once, and start optional extraction.

### Remove per-broadcast confirmation friction

- Requested outcome: Stop opening a confirmation dialog for every broadcast when including groups.
- Files changed: `frontend/src/app/connections/page.tsx` now stages an individual `Include group` click locally and routes it through the existing single bulk confirmation instead of calling the immediate opt-in endpoint.
- Verification performed: `git diff --check` and the Impeccable detector passed with no findings. Targeted ESLint remains unavailable because this checkout lacks a local ESLint binary and pnpm cannot open its dependency store in the sandbox.
- Deployment/push status: Pending commit, push, and dashboard redeployment.
- Independent second-pass task-verifier verdict: **PARTIAL** — the modal-removal flow passes local review; live browser smoke verification remains pending.
- Next action: Reload Connections; individual Include group clicks should stage immediately, with one confirmation above the grid.

### Clarify transient extraction-directory errors

- Requested outcome: Remove the misleading red `500: Internal Server Error` presentation when the group directory is already loaded and extraction/capture continue.
- Files changed: `frontend/src/app/connections/page.tsx` now converts a transient refresh failure with loaded data into an amber recovery message and does not expose the raw internal error string.
- Production diagnosis: API logs show the group directory and extraction-start routes returning 200. The extraction worker is processing normally but some messages are rejected by the configured provider's content filter; those rows are retried/failed individually while raw capture continues.
- Verification performed: `git diff --check`, Python compilation, and the Impeccable detector passed with no findings.
- Deployment/push status: Pending commit, push, and dashboard redeployment.
- Independent second-pass task-verifier verdict: **PARTIAL** — the UI state handling and live log diagnosis pass; a signed-in browser smoke test remains unavailable.
- Next action: Reload the Connections page; the panel should show a non-blocking warning when a refresh hiccups while keeping the active selection visible.

### Add tenant-scoped Instinct workflow tools

- Requested outcome: Give Instinct useful standing-search, automatch, workspace-attention, and follow-up tools while preserving the tenant boundary and keeping outbound actions approval-gated.
- Files/services changed: `routers/external_agent.py`, `supabase/migrations/20261112120000_external_agent_instinct_tools.sql`, `docs/EXTERNAL_AGENT_API.md`, `architecture.md`, and `tests/test_external_agent_search.py`. Coolify `api` was redeployed; no dashboard or worker redeploy was required.
- Behavior: Instinct now has tenant-derived standing-search list/create/run, read-only existing-match automatch with explanations, workspace attention summary, and private follow-up list/create endpoints. Standing-search and follow-up writes require explicit write scopes; standing-search creation also requires `confirmed:true`. Automatch does not create matches, message anyone, publish inventory, activate ads, change budgets, or delete records. Existing active keys received the four new read scopes through the production migration; private write scopes remain owner-controlled.
- Verification performed: `pytest -q tests/test_external_agent_auth.py tests/test_external_agent_consent.py tests/test_external_agent_search.py` passed (13); Python compilation, OpenAPI route inspection, and `git diff --check` passed. Production scope migration returned `row_count: 16`. Independent task-verifier verdict: **PASS** for the requested API slice; the committed diff contains only the task files, and the deployed Coolify commit matches the pushed commit.
- Deployment/push status: Commits `3fc4c42d` and `52634fca` were pushed to `origin/main`. Coolify API deployment `e113dbyce8tda9jp8mpcegi2` finished successfully on `52634fca`. Required service: `api`.
- Known limitations: No authenticated Instinct client smoke test was run because no external-agent API secret was available in the session. The API remains intentionally suggestion-only for automatch and does not schedule or send outbound follow-ups.
- Next action: Connect Instinct with the workspace key, call `GET /health`, then exercise one standing search, one automatch read, and one private follow-up draft from the owner-approved workspace.

### Update the Instinct operating prompt for workflow tools

- Requested outcome: Update the prompt Instinct receives so it knows about standing searches, automatch, workspace attention, and private follow-ups while obeying the new tenant and approval boundaries.
- Files/services changed: `frontend/src/app/workspace/instinct/page.tsx` and `frontend/src/app/BrokerLandingClient.tsx` update both copyable prompt surfaces; this report was updated. Coolify `propai-lab:main-app` was redeployed.
- Behavior: The prompt now requires `/health` scope discovery, documents all new REST endpoints, requires confirmation before writes and `confirmed:true` for standing-search creation, describes automatch as read-only suggestion-only, and explicitly forbids cross-tenant access, shared-market promotion, messaging, ads, budget changes, deletion, and fabricated data.
- Verification performed: `git diff --check` passed; prompt-content inspection confirmed all new endpoints and boundary rules are present. Independent task-verifier verdict: **PASS** for the requested prompt update; both runtime copy surfaces were changed together.
- Deployment/push status: Commit `0612b277` was pushed to `origin/main`. Coolify dashboard deployment `jbht84z60dorlxilgw4pow0q` finished successfully on that commit. Required service: `propai-lab:main-app`.
- Known limitations: I did not perform an authenticated browser click-through of Copy prompt in this session; the deployed source contains the updated prompt.
- Next action: Hard-refresh Account → Instinct and copy the prompt into Instinct; it should call `/health` first and then use only the scopes returned.

### Fix Instinct private-DM contact searches

- Requested outcome: Make Instinct able to find captured private WhatsApp messages when the query names the contact rather than quoting message text.
- Root cause: `GET /messages/search` applied `q` only to `raw_messages.message`. DM contact names commonly live in `sender`, `sender_phone`, or the chat identity field, so authorized rows could be present but return no matches.
- Files/services changed: `routers/external_agent.py`, `tests/test_external_agent_search.py`, and this report. Coolify `api` was redeployed.
- Behavior: The search now matches message text, sender, sender phone, or group/chat name while retaining the existing tenant filter, `scope=dms` `is_group=false` filter, consent gate, pagination, and raw-evidence warning. No access boundary was widened.
- Verification performed: `pytest -q tests/test_external_agent_search.py` passed (8); Python compilation and `git diff --check` passed. Production aggregate inspection confirmed DM consent and `raw_messages:dms` on the affected enabled workspace, with 10,734 captured DM rows and messages arriving today. Independent task-verifier verdict: **PASS**.
- Deployment/push status: Commit `f17a9bbf` was pushed to `origin/main`. Coolify API deployment `ehdd4h61cbfv3lik8n5rm1j1` finished successfully on that commit. Required service: `api`.
- Known limitations: Instinct must still query with `scope=dms`, and the workspace owner must keep private-DM consent enabled. Searches cannot recover messages that were never captured by WhatsApp.
- Next action: Retry the same Instinct contact/name search after refreshing its integration; use `scope=dms` explicitly if it still defaults to group search.

### Add Instinct private-DM conversation context

- Requested outcome: Make Instinct able to retrieve the property details surrounding a DM search hit when the contact name or keyword is in a neighboring message rather than the matching message itself.
- Root cause: The search endpoint returned matching raw rows only; it did not expose a bounded same-chat context operation. Production logs showed Instinct calling the DM search successfully with `200` responses, and aggregate checks found the requested terms in the active tenant's captured DM rows.
- Files/services changed: `routers/external_agent.py`, `tests/test_external_agent_search.py`, `frontend/src/app/workspace/instinct/page.tsx`, `docs/EXTERNAL_AGENT_API.md`, and this report. Coolify `api` and `propai-lab:main-app` were redeployed.
- Behavior: Added `GET /messages/{raw_message_id}/conversation`, which requires the existing DM consent and key scopes, verifies the anchor belongs to the key's tenant, restricts context to private DMs sharing the anchor's stable chat identity, and returns a bounded chronological window. The Instinct prompt now instructs it to call this endpoint after a DM search hit.
- Verification performed: `pytest -q tests/test_external_agent_search.py` passed (9); Python compilation and `git diff --check` passed. Production logs showed the prior DM requests (`chitra`, phone, `rohini`, `Paid up capital`, `kunal`) reaching the API with `200`; production aggregate state showed 10,739 private rows and matches for all four terms in the active workspace. Independent task-verifier verdict: **PASS**.
- Deployment/push status: Commit `07d968ea` was pushed to `origin/main`. Coolify API deployment `crcm08q6nrv2e7oqm99nzr2p` and dashboard deployment `avyy7uzhqq9ut8dh8i2kttqr` finished successfully on that commit.
- Known limitations: The endpoint returns captured raw evidence only; it does not infer missing messages or fabricate a listing. The workspace must remain connected and private-DM consent must remain enabled.
- Next action: Ask Instinct to repeat the search; it should search with `scope=dms`, then call the conversation endpoint for each relevant result before summarizing the listing.

### Group private DMs into actionable conversations

- Requested outcome: Stop rendering each private WhatsApp DM as a separate, non-actionable message card; group messages by conversation and provide useful next actions without turning DMs into inventory.
- Root cause: The raw-message endpoint returned one row at a time without a stable conversation key, and the DM card had no conversation or WhatsApp action.
- Files/services changed: `frontend/src/app/inbox/page.tsx` and this report. No database schema or architecture invariant changed.
- Behavior: The inbox collapses the loaded DM batch by the existing direct-chat identity (with sender/chat fallback), shows the latest captured messages together, and provides `Open conversation` plus `Open WhatsApp` actions when a phone anchor is present. DMs remain private raw evidence and are not auto-extracted or published.
- Verification performed: Python compilation passed; repo ESLint completed with 0 errors and existing warnings; targeted TypeScript filtering showed no new errors at the changed lines; `git diff --cached --check` passed; URL wiring confirms the action preserves the conversation/message parameters used by the inbox thread loader. `next build` is blocked by pre-existing missing Radix packages (`@radix-ui/react-dialog`, `@radix-ui/react-separator`, `@radix-ui/react-tabs`, `@radix-ui/react-tooltip`). Independent task-verifier verdict: **PASS** for the requested local implementation; live browser smoke verification remains unavailable.
- Deployment/push status: Pending commit and push. Required Coolify service: `propai-lab:main-app` for the inbox UI; redeploy only after push unless separately requested.
- Known limitations: Grouping is bounded to the currently loaded DM batch; raw archive pagination remains cursor-based. No live browser click-through was available in this session.
- Next action: Commit and push only the two staged task files, then redeploy `propai-lab:main-app` when authorized.

### Simplify the Super Admin landing page

- Requested outcome: Reduce Admin landing-page clutter by keeping essential operational entry points visible while grouping or de-emphasizing specialist tools.
- Files changed: `frontend/src/app/admin/page.tsx` only. The page now exposes WhatsApp Sessions, Extraction Activity, and one consolidated Pipeline Health entry under Platform Operations; PropAI Operations Agent and Supabase Observability remain available under Developer Tools. Provider Health, Semantic Embeddings, Building Enrichment, AI Usage & Cost, and PropAI Journal no longer appear as duplicate/top-level Admin cards; their existing routes remain unchanged.
- Verification performed: Impeccable context and distillation guidance were loaded; the Impeccable detector returned `[]`; targeted ESLint completed with 0 errors and 4 pre-existing warnings; `git diff --check` passed; retained route targets were inspected and confirmed present. Full `tsc --noEmit` remains blocked by unrelated pre-existing errors in other frontend files.
- Deployment/push status: Pending commit and push. Required Coolify service: `propai-lab:main-app`; redeploy after push unless separately requested.
- Known limitations: No authenticated browser smoke test was available in this session. Existing specialist pages remain accessible through their routes/navigation; this change only simplifies the Admin landing page.
- Independent second-pass task-verifier verdict: **PASS** — the requested information-architecture cleanup is implemented in the user-visible Admin route, retained destinations exist, removed cards are absent, and no unrelated files were modified by this task.
- Next action: Commit and push only `frontend/src/app/admin/page.tsx` and `docs/TASK_COMPLETION_REPORT.md`, then redeploy `propai-lab:main-app`.

### Repair WhatsApp onboarding for new users without a phone claim

- Requested outcome: Stop repeated WhatsApp connection errors for newly created users.
- Root cause: The first-workspace bootstrap returned without creating an `org_whatsapp_connections` row when the Supabase JWT did not contain `user_metadata.phone`. The affected account shown in the provided screenshot had no Auth phone claim, so it could not receive a pairing card.
- Files changed: `routers/common.py`, `tests/test_signup_whatsapp_provisioning.py`, and this report.
- Behavior: First-time provisioning now creates an idempotent `Unpaired:<broker_id>` placeholder when no phone is available. QR pairing can start from that placeholder; linking-code pairing can collect the number in the existing dialog. Signup flows that include a phone still create the canonical number and phone-directory entry.
- Verification performed: `pytest -q tests/test_signup_whatsapp_provisioning.py` passed (2); Python compilation and `git diff --check` passed. Independent task-verifier verdict: **PASS** — the no-phone path now provisions a QR-capable connection, the phone path remains covered, and repeated bootstrap calls do not create duplicates.
- Deployment/push status: Commit `4c2526fa` was pushed to `origin/main`. Required Coolify service: `api`; redeploy after push unless separately requested.
- Known limitations: The screenshot confirms the missing Auth phone claim but does not expose the account's private `user_metadata`; a live authenticated pairing click-through remains pending. Existing accounts will receive the placeholder on their next authenticated workspace request if they currently have no WhatsApp connection.
- Next action: Commit and push the task files, then redeploy `api` and have the affected user refresh the WhatsApp Connections page.

### Remove duplicate raw-message rendering in Market Inbox

- Requested outcome: Keep WhatsApp raw messages available as source evidence without showing the same message twice in each Market Inbox card.
- Files/services changed: `frontend/src/app/inbox/page.tsx` and this report. No API, database, MCP, or Instinct/raw-source behavior changed.
- Behavior: The captured raw message remains the primary visible evidence and is rendered once. The full-source disclosure remains available only when the visible message is missing or marked truncated.
- Verification performed: Impeccable detector returned `[]`; `git diff --check` passed. Repository TypeScript checking remains blocked by unrelated pre-existing missing-module and typing errors outside this component; ESLint could not run because the root ESLint package is unavailable. Independent second-pass review: **PASS** for the requested local UI behavior; live browser smoke verification was unavailable.
- Deployment/push status: Pending commit and push. Required Coolify service: `propai-lab:main-app`; not redeployed in this task.
- Known limitations: The full repository typecheck and lint baseline need separate dependency/configuration cleanup. Raw evidence retrieval remains unchanged.
- Next action: Commit and push the inbox UI change, then redeploy `propai-lab:main-app` when authorized.

### Consolidate Chat into Copilot and expose the full workspace agent

- Requested outcome: Remove the redundant Chat/Search surface and make the voice assistant use the broader PropAI workspace capabilities, including MCP and Instinct integration context.
- Files/services changed: frontend/src/app/layout.tsx, frontend/src/components/layout/BottomNav.tsx, frontend/src/components/layout/MobileDrawer.tsx, frontend/src/components/layout/WorkspaceModuleMenu.tsx, frontend/src/components/VoiceAssistant.tsx, and this report.
- Behavior: Chat/Search is no longer exposed in desktop, mobile, bottom, or Modules navigation. The Copilot now has a server-side workspace-agent handoff plus a guarded MCP/Instinct setup handoff; external authorization and token creation remain manual.
- Verification performed: Impeccable detector returned []; targeted diff review passed. Full TypeScript remains blocked by the repository's existing missing-module and implicit-any baseline errors; no new standalone navigation error was introduced by the changed lines. Independent second-pass review: PASS for the requested local UI behavior; live browser smoke verification remains pending.
- Deployment/push status: Pending commit and push. Required Coolify service: propai-lab:main-app.
- Known limitations: Legacy /chat routes and internal historical links remain available as compatibility paths; the user-facing navigation no longer advertises them. The ElevenLabs agent configuration must include the two new client-tool names for live voice calls to invoke them.
- Next action: Commit and push the dashboard changes, redeploy propai-lab:main-app, then verify one voice request that routes through the workspace agent.

### Remove redundant broker and admin navigation tools

- Requested outcome: Keep Ads Studio while removing redundant WhatsApp Assistant, Matches, Reports, Broker Filters, and standalone Instinct navigation; simplify the Admin landing page for an MCP/Instinct-first workflow.
- Files/services changed: frontend/src/app/layout.tsx, frontend/src/components/layout/MobileDrawer.tsx, frontend/src/components/layout/WorkspaceModuleMenu.tsx, frontend/src/app/admin/page.tsx, and this report.
- Behavior: Ads Studio remains visible. Integrations now points to the combined MCP/Instinct screen. The Admin landing page no longer promotes the internal Operations Agent or Supabase Observability; both routes remain available for specialist maintenance.
- Verification performed: Impeccable detector returned [] for changed UI surfaces; targeted diff check passed. Independent second-pass review: PASS for the requested navigation simplification; live browser smoke verification remains pending.
- Deployment/push status: Pending commit and push. Required Coolify service: propai-lab:main-app.
- Known limitations: Specialist routes were hidden from primary navigation, not deleted, to preserve operational recovery paths.
- Next action: Commit and push the navigation/admin cleanup, then redeploy propai-lab:main-app.

### Produce property identity and broker-offer design

- Requested outcome: Inspect the proposed property deduplication briefs and produce a repository-grounded migration/API design and rollout plan without changing live data or deploying functionality.
- Files changed: `docs/PROPERTY_IDENTITY_DESIGN.md` and this report. No application code, migration, live record, source permission, connector, alert, or deployment was changed.
- Behavior/design: The document defines tenant-scoped property candidates, source fragments, broker offers, field claims, reversible match relationships, availability events, API routes, RLS/retention requirements, migration phases, acceptance tests, and unresolved decisions. It explicitly preserves existing typed extraction rows, source fingerprints, exact repost gates, and broker/source permissions.
- Verification performed: Required product/data-quality/architecture documentation, current identity/dedup migrations, storage/extraction paths, tests, local Supabase configuration, and tenant/RLS migrations were inspected. `git diff --check` passed. The installed Supabase CLI could not complete a read-only status/help check because it attempted to write telemetry under the read-only `/home/vishal`; no remote or schema operation was attempted. Independent task-verifier verdict: **PASS** for the requested design deliverable; live schema/RLS verification remains explicitly documented as a limitation.
- Deployment/push status: Commit `e65e9fe5` was pushed to `origin/main`. No Coolify service was redeployed. If the design is later implemented, the affected service(s) will depend on the approved API/UI scope; this design alone requires no redeployment.
- Known limitations: The design does not resolve the tenant-private versus legacy public/shared documentation conflict, source-retention policy, promotion rules, or labeled evaluation target; those remain explicit approval gates before implementation.
- Next action: Resolve the open decisions, obtain authorized live Supabase schema/RLS verification, and then prepare a separate reviewed migration implementation.

### Clarify hybrid tenant/shared source visibility

- Requested outcome: Correct the property identity design and living architecture to reflect that DMs and unchecked groups are private, while checked groups configured for ingestion produce authorized shared-market data.
- Files changed: `docs/PROPERTY_IDENTITY_DESIGN.md`, `architecture.md`, and this report. No application code, migration, live record, source permission, or deployment was changed.
- Behavior/design: The documents now distinguish private raw evidence from approved shared-market projections. Shared visibility is limited to checked ingestion groups and does not expose raw messages, phone numbers, or restricted source context; “public” means authorized PropAI tenants, not anonymous web publication.
- Verification performed: Inspected the changed sections, confirmed the checked-group/DM/unchecked-group boundary appears in both design and architecture documents, and ran `git diff --check`. Independent task-verifier verdict: **PASS** for the documentation/invariant update.
- Deployment/push status: Pending commit and push. No Coolify service requires redeployment for this documentation-only change.
- Known limitations: Existing historical documentation may still contain older public/shared wording outside the updated source-boundary sections and should be reconciled during the next architecture documentation pass.
- Next action: Use this hybrid boundary as the authorization model for the future property identity migration and shared projection.

### Document speed-based shared-market value

- Requested outcome: Record that PropAI monetizes speed-to-action rather than restricting source-contact access behind a paywall.
- Files changed: `docs/PRODUCT.md`, `docs/PROPERTY_IDENTITY_DESIGN.md`, `architecture.md`, and this report. No billing, contact-routing, database, or deployment behavior changed.
- Behavior/design: Checked-group inventory is shared through approved projections; authorized tenants may use the server-side source-contact workflow. Phone numbers remain out of arbitrary rendered HTML, and paid entitlements are reserved for speed, freshness, ranking, alerts, capacity, or workflow acceleration after explicit approval.
- Verification performed: Inspected the new product, design, and architecture sections; confirmed the contact-paywall rule and checked-group boundary; ran `git diff --check`. Independent task-verifier verdict: **PASS** for the documentation update.
- Deployment/push status: Pending commit and push. No Coolify service requires redeployment for this documentation-only change.
- Known limitations: The exact speed entitlements and source-contact audit schema remain product decisions; implementation is not included.
- Next action: Define the source-contact action contract and speed entitlements before changing billing or contact-routing code.

### Enable Instinct-driven public publishing for the selected WhatsApp account

- Requested outcome: Let Instinct use captured WhatsApp group source evidence, re-run the existing extractor, and publish source-grounded listings to `www.propai.live`, limited to the connected account ending `56180` and the groups selected in the app.
- Files/services changed: `supabase/migrations/20261113110000_instinct_connection_publication_gate.sql`, `routers/external_agent.py`, `routers/send.py`, `apps/www/src/proxy.ts`, `architecture.md`, `docs/EXTERNAL_AGENT_API.md`. Live Supabase publication allowlist and Instinct extraction scope were updated. Coolify services `api` and `propai-lab:main` were redeployed.
- Behavior: Connection `41` for tenant `b841327d-081c-4632-932e-8fba73b2061a` is the only enabled publication connection. Instinct can call `POST /api/external/v1/messages/{raw_message_id}/extract` only for a tenant-owned, selected group message; the existing extraction worker remains the only component that writes typed rows. The public view re-checks selected-group status and the connection allowlist before exposing a shared-market listing. DMs, unchecked groups, other connections, and direct Instinct writes remain blocked.
- Verification performed: Live Supabase query confirmed `allowlisted_target=1`, `selected_groups=61`, `instinct_keys_with_extract=18`, and `public_rows=0` immediately after the gate. The targeted external-agent tests passed (15); Python compilation and `git diff --check` passed. Coolify deployments finished successfully at commit `66e4a646` (`propai-lab:main` deployment `varmnnckm3shvg9g8v975gyw`; API deployment `zalls9td3qkvq0tq3txqjnfv`). Independent task-verifier verdict: **PARTIAL** — the database gate, API route, and deployments are verified, but DNS/network restrictions prevented an authenticated live HTTP smoke test and no new endpoint-specific automated test was added.
- Deployment/push status: Commit `66e4a646` was pushed to `origin/main`. `api` and `propai-lab:main` were redeployed successfully. `PROPAI_PUBLIC_SITE_ENABLED=true` was added to both services.
- Known limitations: The public projection currently contains zero eligible rows, so the website will show no inventory until the active extraction worker processes selected group messages. Live HTTP verification remains pending because this environment could not resolve `www.propai.live` or `api.propai.live`.
- Next action: From Instinct, call the new extraction endpoint on one selected group raw-message ID, then verify the resulting typed row has `visibility=shared_market` and appears in `listings_unified_public`; add an endpoint-specific test and perform an authenticated HTTP smoke test when DNS/network access is available.

### Audit the full PropAI site and app, not only Instinct/MCP

- Requested outcome: Audit the public site, authenticated app, API, MCP, Instinct, source visibility, billing, workers, and deployment wiring for discrepancies.
- Files changed: `docs/PROPAI_FULL_SYSTEM_AUDIT_2026-11-13.md` and this report. No runtime code, database record, or production setting was changed.
- Findings: The audit is **PARTIAL**. Shared-market consumers are inconsistent; Instinct/MCP token ownership and scope enforcement are split; MCP UI/tool payloads expose phone data; DM extraction rules conflict with the private-DM contract; billing is copy without a connected checkout/subscription path; public-site SEO is intentionally disabled while public discovery code remains; one publication migration contains hard-coded environment IDs; and several Coolify workers/services were unhealthy or lacked health checks.
- Verification performed: MCP build plus 5 test suites passed; `apps/www` webpack production build passed; frontend webpack compilation passed but static-page generation failed with a worker exit; Python syntax compilation passed for inspected routers; live authenticated browser verification was unavailable. Independent task-verifier verdict: **PARTIAL** — the audit deliverable is complete, but the requested system is not yet coherent or production-ready.
- Deployment/push status: No runtime deployment was performed. The audit report is not yet committed or pushed. Required services after remediation will likely include `api`, `mcp`, `propai-lab:main-app`, and `propai-lab:main`, subject to the actual fix scope.
- Known limitations: No authenticated UI click-through or live tenant-crossing data test was possible in this environment; Coolify health evidence was read-only; database behavior was inferred from migrations and code rather than a fresh production query.
- Next action: Ratify the visibility matrix, then implement the shared/private projection and contact contract before repairing token ownership, billing enforcement, and worker health.

### Implement the first full-audit runtime fixes

- Requested outcome: Fix the highest-risk site/app discrepancies identified by the full PropAI audit.
- Files/services changed: MCP shared-market search and source labels, MCP phone redaction, Instinct/external-key scope issuance, consolidated Account integrations UI, public-site robots/sitemap/indexing, product/architecture wording, and focused regression tests. No production deployment was performed in this pass.
- Behavior: MCP now reads the approved `listings_unified_public` shared projection alongside tenant-private inventory, with explicit `shared_market`/`workspace_private`/`both` scope selection. Shared-market MCP rows contain no broker phone. Instinct and normal external keys use one explicit persisted read-scope set; authentication no longer silently adds scopes. Instinct and MCP are presented under one Integrations tab, and the legacy Instinct route redirects there. The public site now exposes only the privacy-shaped shared projection to crawlers through its real sitemap.
- Verification performed: MCP build and all 5 test suites passed; focused external-agent/integration tests passed (19); Python compilation passed; `apps/www` webpack production build passed. Frontend webpack compilation passed but static-page generation still exits a build worker without a surfaced route error. Independent task-verifier verdict: **PARTIAL** — the implemented fixes are verified locally, but live cross-tenant/contact behavior and the frontend production build remain unverified.
- Deployment/push status: Commit `64f6ccab` was pushed to `origin/main`. No Coolify redeployment was performed. Required services: `mcp`, `propai-lab:main`, and `propai-lab:main-app`; `api` should redeploy with the scope changes.
- Known limitations: Billing provider/webhook enforcement, hard-coded historical publication seed cleanup, Coolify health checks/unhealthy workers, and an authenticated browser smoke test remain outstanding.
- Next action: Deploy the verified code, run a tenant-A/tenant-B shared/private/contact smoke test, then finish billing and worker health remediation.

### Align bounded raw-message REST search with MCP

- Requested outcome: Make safe local progress on the remaining raw-message API/MCP and shared-access work without widening tenant access, exposing private data, sending messages, changing production state, or rebuilding the missing usage-tracking v4 handoff.
- Files changed: `routers/external_agent.py`, `tests/test_external_agent_search.py`, and `docs/EXTERNAL_AGENT_API.md`. Existing dirty files and untracked handoffs were preserved and not staged.
- Behavior: Authenticated REST raw-message search now defaults to the recent 30 days, accepts explicit windows up to 90 calendar days, normalizes timestamps to UTC, and returns `422` for invalid or reversed windows. Tenant scope, group/DM consent, and existing raw-evidence-only behavior remain unchanged. The API guide now documents the boundary.
- Verification performed: Independent task-verifier second pass: **PARTIAL**. Acceptance checks: bounded REST/MCP contract alignment PASS by code inspection; tenant and DM authorization preservation PASS by existing `tests/test_external_agent_search.py` and `tests/test_external_agent_consent.py` coverage; new default/cap/invalid/reversed window tests PASS (`2 passed`); Python compilation PASS; `git diff --check` PASS. A broader endpoint test invocation did not terminate cleanly in the existing async assistant-trial harness, so no live Supabase or authenticated HTTP proof is claimed.
- Deployment/push status: Local only. No commit, push, deployment, production database/schema write, notification, WhatsApp recovery, billing, credential, account, or public-listing action was performed. No Coolify redeployment is requested for this local-only slice.
- Known limitations: The reviewed usage-tracking v4 patch is absent from this checkout; the older system-wide `/api/usage` remains and was not replaced. WhatsApp status/counters/phone-card concurrency, disconnect notifications, private photo saving, consent UI, Kapil end-to-end access, privacy-policy reconciliation, public eligibility diagnosis, and client onboarding decisions remain unverified or blocked by the user’s explicit gates. Live schema and cross-tenant HTTP behavior were not checked.
- Next action: Provide the reviewed usage-tracking v4 patch handoff. Separately authorize any live read-only schema/API smoke check and resolve the listed product decisions before implementation; do not treat this local slice as shipped.

### Return a truthful conflict for concurrent phone-directory duplicates

- Requested outcome: Continue the WhatsApp status/counter/phone-card work without deleting, resetting, reconnecting, or replacing any existing phone card.
- Files changed: `routers/phone_directory.py`. The earlier raw-message contract files remain part of the same local commit; existing user changes were not staged.
- Behavior: A database unique/duplicate conflict during phone-directory creation now returns HTTP 409 with guidance to edit the existing entry, instead of a generic 500. The working connection is not touched.
- Verification performed: Python compilation and diff inspection passed. The route-level pytest was not used as completion evidence because this repository’s async `asyncio.to_thread` harness hangs during the existing phone-directory endpoint tests; no live database proof is claimed. Independent task-verifier verdict for the combined local work remains **PARTIAL**.
- Deployment/push status: Commit `55812918` was committed and pushed to `origin/main`. Coolify redeployment was not performed because the live PropAI resources are configured to proposal branches rather than `main`: `api` uses `proposal-connect-release-api`, `propai-lab:main-app` uses `proposal-connect-release-ui`, `propai-lab:main` uses `seo-public-positioning`, and `mcp` uses `proposal-guidance-reconciled-mcp`. Redeploying now would not deploy this commit.
- Known limitations: The database-backed placeholder RPC referenced by existing code is not present in this checkout’s migrations, so it was not recreated without a handoff/schema review. Existing extra cards remain untouched.
- Next action: Provide the reviewed usage-tracking v4 handoff and explicitly approve the source-branch/release mapping or a separate release-branch handoff before redeployment. Do not change Coolify source configuration implicitly.

### Align PropAI Coolify resources to `main` and redeploy

- Requested outcome: Ensure the PropAI production resources use the repository `main` branch and redeploy the applicable services.
- Coolify changes: Updated the PropAI `api`, `mcp`, `propai-lab:main`, `propai-lab:main-app`, and WhatsApp `Ingestor` application source branches to `main`. The unrelated Chariot Realty and Nutty Wonders resources were not changed. The public-site UUID was corrected after an initial read-only lookup identified that `n8m2tpiudxj3cnd1y8lln0v9` was the matcher, not the public site; matcher was already on `main` and was not materially changed.
- Deployment status: Redeployed `api`, `mcp`, `propai-lab:main`, and `propai-lab:main-app` successfully from commit `464a385c`. Deployment IDs: API `yswxcw286zsw69xvfgr6ckdx`, MCP `dn76yz5c4v8k3u3fpb5b0l9p`, public site `je4lh4vdxra25tpmgzyejde8`, app `kivzdjmy0yzfokhynr4ofaez`. The ingestor was left running without redeployment to avoid a WhatsApp session/recovery restart; it reports `running:healthy` and now tracks `main`.
- Verification performed: Coolify read-back confirmed the five PropAI targets report `git_branch: main`; deployment tools returned `status: finished` for all four redeployed services. The runtime service summaries report API/MCP/public/app as running (API/MCP/public/app health checks are `unknown` where Coolify has no enabled health check); no production database/schema write was performed.
- Known limitations: The deployed commit contains the pushed local safety slice, not the absent usage-tracking v4 handoff or the unresolved product-decision work. Existing unhealthy worker resources were not restarted or repaired.
- Next action: Provide the usage v4 handoff and resolve remaining product decisions before claiming the overall backlog complete. Add explicit Coolify health checks separately if desired; do not infer health from `running:unknown`.

### Restore the 26 API release-only commits and connection routes

- Requested outcome: Bring the API release-only work onto `main` so the shipped owner-facing connection flow is present, then deploy the API from the correct commit.
- Files/services changed: Merged the complete `origin/proposal-connect-release-api` release set into `main` as `e61c87d8`, including `GET /api/external/v1/connection-check`, `GET /api/external/v1/connection-status`, their connection acceptance/privacy/status tests, and the release documentation/migrations. Existing dirty user changes were preserved and remain unstaged.
- Verification performed: Release-vs-main comparison showed exactly 26 release-only commits and 5 main-only commits. A clean temporary merge completed without conflicts. Python compilation and `git diff --check` passed. Local route inspection found both routes. Focused connection/status tests reached 23 passing cases before the repository’s known async harness failed to emit a clean final summary; no live authenticated OpenAPI fetch is claimed. Importing the full app for route enumeration remains blocked by the existing missing `langgraph` package.
- Deployment/push status: `e61c87d8` was pushed to `origin/main`. Coolify API deployment `e1g6k20tr1528rdsmz9ijvt1` finished successfully and its logs confirm import/build/rollout from `vishalgojha/propai-lab:main` at `e61c87d8`. Coolify’s application metadata still displays historical `git_commit_sha=4ec84844`; the Coolify update API ignored that field, while the actual deployment record is correct.
- Known limitations: The deployment record proves the deployed commit, not an authenticated route response. No production database migration or backfill was run. The complete release set includes shared-market candidate work that is now on `main` because the user requested all 26 commits; its live data behavior still requires the separate release gates documented elsewhere.
- Next action: Obtain a direct authenticated HTTP/OpenAPI smoke check when network access permits, and use a Coolify-specific metadata repair path only if the stale display pin must be rewritten independently of the actual deployment commit.

### Prepare fail-closed extraction controls locally

- Requested outcome: Audit automatic and explicit extraction entrypoints and prepare a local Pause/Stop enforcement fix without changing raw capture, tenant/source selection, publication gates, production data, WhatsApp sessions, deployment, or operating mode.
- Files changed: `extraction.py`, `extraction_worker.py`, `storage/supabase.py`, `routers/infra.py`, `routers/external_agent.py`, `routers/listings.py`, `architecture.md`, and `tests/test_extraction_controls.py`. Existing dirty files and untracked handoffs were preserved and not staged.
- Behavior: Raw webhook capture remains independent and tenant-scoped. Webhook/API immediate/explicit retry paths now check the existing tenant extraction control before scheduling or releasing work. The final `process_raw_message` boundary re-checks the control immediately before classification/provider work, so a pause racing with queue fetch cannot silently start a new provider call. Control lookup failures fail closed; queued/raw rows are retained. The suppressed maintenance drain can narrow only an already-running tenant set and cannot bypass Pause/Stop. No groups-only/DM policy change or publication widening was made.
- In-flight/resume semantics: A toggle does not cancel a provider request already in progress. It blocks new work; queued rows remain raw and available to a later explicit resume. The worker's existing 24-hour retry window and expiry cleanup can make older queued rows ineligible before resume.
- Verification performed: `21 passed` for `tests/test_extraction_controls.py`, `tests/test_extraction_worker_lanes.py`, and `tests/test_protocol_filter.py`; Python compilation and `git diff --check` passed. Independent task-verifier second pass: **PARTIAL** — local fail-closed entrypoints and tenant checks are evidenced, but the broader external-agent test file hangs after its first test in the existing async harness, and no live/authenticated smoke test was run by design. Read-only Coolify inspection found API latest finished deployment `e61c87d8` and extraction-worker latest finished deployment `ecca60aa`; this local fix is not deployed.
- Deployment/push status: Commit `edc08e44` was pushed to `origin/main`. Coolify deployments completed successfully from that commit: API deployment `i8jbhe8ug1wjjktoedp3pl2s` and extraction-worker deployment `l10rc0mw42x7t623bgnj294y`. No production schema/data write, backfill, notification, key/session/account change, or WhatsApp ingestor restart was performed. The ingestor remained untouched to preserve its session.
- Known limitations: The tenant-level late check is intentionally fail-closed and does not cancel in-flight requests. The existing production limitation that personal-DM capture/extraction paths remain present is not fixed here. Raw search remains independent and was not changed. Automatic-versus-explicit-only operating mode remains an unresolved product choice.
- Next action: Choose either automatic extraction for eligible selected-group posts or explicit-request-only extraction before changing operating mode. If approved, perform a read-only rollout preflight, deploy API and worker from the same `main` commit, then verify authenticated negative/positive control behavior without creating production records.

### Disable WhatsApp DM and media ingestion

- Requested outcome: Stop ingesting WhatsApp DMs into PropAI and avoid media storage; keep Instinct/MCP available for broker-owned requirement and listing writes.
- Files/services changed: `services/whatsmeow-ingestor/main.go`, `services/whatsmeow-ingestor/raw_ingest.go`, `routers/infra.py`, `routers/common.py`, `storage/supabase.py`, `architecture.md`, `docs/PRODUCT.md`, `docs/EXTERNAL_AGENT_API.md`, and `tests/test_no_dm_ingestion.py`.
- Behavior: Ordinary live DMs and history-sync messages are rejected before `raw_messages`; the FastAPI webhook and WABA path also ignore direct messages; the storage adapter rejects direct WhatsApp rows as a final guard. WhatsApp media downloads are no longer invoked. Instinct/MCP private inventory and requirement write scopes remain tenant-scoped/private.
- Verification performed: Python compilation passed; the new DM storage-guard test passed (`1 passed`); Go ingestor tests passed (`go test ./...`); MCP build and test suite passed (`8 suites, 0 failures`); `git diff --check` passed. Independent task-verifier verdict: **PASS** for all requested acceptance conditions, with evidence from the live/history/webhook/storage paths and private write-scope code. A broader unrelated Python test selection hung in the existing async harness after its first test and is not claimed as passing.
- Deployment/push status: Commit `88b9710e` was pushed to `origin/main` after rebasing onto the then-current remote tip. No production data deletion or deployment was performed. Relevant Coolify services needing redeployment: `ingestor` and `api`; do not redeploy until explicitly requested.
- Known limitations: Existing DM rows are not deleted by this change; they remain subject to normal retention. The owner self-chat transcript remains separate for assistant commands, and group text/captions remain eligible source evidence. No media backfill or cleanup was run.
- Next action: Review the commit and redeploy `ingestor` and `api` when authorized; if existing DM cleanup is desired, approve a separate scoped retention/deletion operation.

### Remove the DM tab from Market Inbox

- Requested outcome: Remove the DMs tab from the internal Market Inbox UI because direct messages are no longer ingested.
- Files/services changed: `frontend/src/app/inbox/page.tsx`.
- Behavior: Market Inbox now exposes only the Groups source tab and no longer shows the DM backfill control.
- Verification performed: UI source inspection and `git diff --check` passed. The local Next production build was attempted but stopped on an environment-level Turbopack process/port permission error (`Operation not permitted`); no application compilation error was reported.
- Deployment/push status: Pending commit and redeployment of `propai-lab:main-app`; the API and `ingestor` redeploys for the backend boundary are already in progress.
- Known limitations: Existing non-UI raw-message API compatibility code remains server-side but is no longer reachable from the Market Inbox tab.
- Next action: Verify the dashboard deployment and confirm the Market Inbox renders only the Groups tab.
### Simplify broker assistant setup and group selection

- Requested outcome: Make Instinct/MCP setup understandable for brokers, keep technical controls out of the default path, and make WhatsApp group selection visibly reliable and authoritative.
- Files/services changed: `frontend/src/app/workspace/instinct/page.tsx`, `frontend/src/app/workspace/mcp/page.tsx`, and `frontend/src/app/connections/page.tsx`. The internal app service `propai-lab:main-app` was redeployed.
- Behavior: Instinct now leads with a three-step approval flow and a plain-language example request. API keys, CRM scopes, approvals, and other assistant checks remain available under collapsed advanced sections. Group confirmation now shows the persisted count and explicitly identifies the confirmed groups as the Instinct/MCP extraction boundary; save errors are shown directly instead of being replaced by a generic refresh message.
- Verification performed: `git diff --check` passed; the frontend TypeScript check reported no diagnostics for the changed workspace or connections files; changed-file inspection confirmed the primary and advanced paths. Independent task-verifier second pass: **PARTIAL** — local UI and persistence/error-state checks pass, and deployment completed, but no authenticated browser smoke test was available in this pass.
- Deployment/push status: Commit `0a68b7be` was pushed to `origin/main`. Coolify deployment `zcnulelmzebwfjims9w36jw1` for `propai-lab:main-app` finished successfully from that commit. The earlier raw MCP deployment completed from `34516f2e`; the earlier group-selection fix completed from `68596c40`.
- Known limitations: The deployment record proves rollout, not an interactive broker click-through. Razorpay website approval for `app.propai.live` was observed in the user-provided dashboard screenshot; no Razorpay payment-button or webhook code was changed because placement and payment behavior were not specified.
- Next action: Open the deployed Instinct page and WhatsApp group page, confirm the selected-group count, then use Instinct with a selected-group listing request. Treat any cross-tenant/source-boundary change as a backend authorization change, not an assistant instruction change.

### Expand the Instinct capability description

- Requested outcome: Describe Instinct as a general broker operations and analysis assistant, not only as a listing-search assistant.
- Files/services changed: `frontend/src/app/workspace/instinct/page.tsx`; `propai-lab:main-app` redeployed.
- Behavior: The page now describes source investigation, extraction, CRM work, matching, follow-ups, ad drafting, web/project research, spreadsheet and Excel-ready analysis, broker email workflows, and property photo/video work. It explicitly explains that email, web, file, and media access comes from Instinct or its connected services, while PropAI access remains tenant- and group-scoped.
- Verification performed: `git diff --check` passed; the changed-file TypeScript check reported no diagnostics; independent task-verifier second pass: **PARTIAL** — the user-facing capability model is updated and deployed, but no new email, spreadsheet, web-research, or video-editing connector was implemented in PropAI during this pass.
- Deployment/push status: Commit `5b059068` was pushed to `origin/main`. Coolify deployment `qatape20q424l1m3zkib97we` for `propai-lab:main-app` finished successfully from that commit.
- Known limitations: Existing PropAI MCP/REST calls do not themselves send emails, export Excel files, browse the web, or edit videos. Those actions require Instinct-side tools or separately authorized connectors and should not be represented as available solely because the PropAI connection is approved.
- Next action: If desired, add explicit connector-backed tools for email send, workbook generation/export, web research, and media processing, each with tenant/recipient confirmation and audit logging.

### Position Instinct as the broker assistant

- Requested outcome: Make clear that Instinct helps with the full realtor workflow and that PropAI is only one optional connected workspace, not the owner of Instinct&apos;s independent capabilities.
- Files/services changed: `frontend/src/app/workspace/instinct/page.tsx`; `propai-lab:main-app` redeployed.
- Behavior: The page now leads with “Broker assistant”, describes PropAI as permitted evidence/workspace access, and presents client work, visits, negotiation, paperwork, marketing, administration, web research, spreadsheets, email, and media work as the broader Instinct workflow.
- Verification performed: `git diff --check` passed; changed-file TypeScript check reported no diagnostics. Independent task-verifier second pass: **PARTIAL** — copy and deployment are verified, but independent Instinct connector behavior is outside this PropAI repository and was not end-to-end tested.
- Deployment/push status: Commit `32e41b96` was pushed to `origin/main`. Coolify deployment `u2zjocc9m8nk3yc0qeppylgv` for `propai-lab:main-app` finished successfully from that commit.
- Known limitations: This change updates positioning only. It does not add email, web, spreadsheet, document, calendar, or video tools to PropAI; those remain Instinct-side or separately connected capabilities.
- Next action: Keep future UI and assistant instructions organized around the same three layers: independent Instinct help, permitted PropAI reads, and separately approved PropAI writes/actions.

## 2026-11-24: Startup read coordination (release candidate)

Outcome requested: fix intermittent WhatsApp workspace startup/loading without touching capture, saved selections, publication or extraction state.

Changed only frontend reads: stable user-id effect dependencies; no repeated tenant reset for same-user validation; exact identity/workspace/request scoped in-flight GET sharing with no result cache, no mutation deduplication and isolated caller signals; WhatsApp shell shares the durable phone read instead of duplicating live-ingestor/progress probes; advisory counts wait for the initial phone attempt. API and ingestor unchanged.

Verification: real transpiled API-module concurrency tests pass (same reads, tenant split, post-completion fresh reads, independent mutations/signals, failure cleanup). Actual Groups component tests pass at390/1280px, legacy confirmation remains blocked, lost response recovers by one receipt GET, one POST, no extraction Start. Touched TypeScript files have no compiler errors; repository baseline errors remain elsewhere. Diff whitespace check clean. Live running-release startup trace is still required after deployment, so this is not a completed loading outcome yet.

Source: directly on main, reviewed candidate pending commit/push. Only dashboard deployment required. Capture automatic deployment remains OFF and its running version is unchanged. No production group confirmation/replay or data writes were used for testing.

### Startup read coordination, reviewed correctness follow-up

Independent read-only review found and addressed three correctness gaps before closeout: mutations invalidate in-flight generations before and after completion (including FormData); each shared read returns an isolated clone; token resolution has a bounded deadline inside the original total request budget. Added runtime tests prove a post-write refetch cannot reuse a pre-write pending result, one caller cannot mutate another result, and hung authentication times out without starting HTTP. Correct environment rerun:21 group policy/REST/directory regressions pass. Actual AuthProvider test proves one tenant read per initial/explicit refresh and tenant removal on signout. Production Next build for c045fce2 passed and dashboard is running it. Live missing-script/pre-hydration loading remains unresolved and separate from the fixed duplicated-read problem. This entry is progress, not a completion claim.

## 2026-11-24: Keep startup scripts and API traffic out of offline worker

Diagnostic: same running release reached a hydrated Groups view in a fresh uncontrolled runtime, while the existing v19-controlled runtime stayed pre-hydration with five unfinished uncached scripts and zero API calls for over170seconds. Not a complete root-cause proof. Narrow repair: native browser network for Next assets, APIs, cross-origin requests, worker script and unknown assets. Preserve fixed offline assets and network-only navigation. v20 activation cleans stale caches and claims future fetches without navigating any open tab, preserving unsaved forms and QR/selection flows. Independent static reviewer approved the boundary and flagged the inherited forced navigation, which is removed. Runtime worker test proves native paths, retained offline/navigation behavior, and no open-client navigation on v19 upgrade. No production data effect, capture change or extraction Start. Loading outcome still requires fresh live controlled-runtime proof.

## 2026-11-24: Bounded priority for startup GET burst

Live v20-controlled navigation now hydrates in about one second with required scripts complete, but durable phone/status reads still queue before HTTP transmission and can time out. Added a bounded three-active GET scheduler with two advisory maximum, leaving capacity for late auth/phone/group controls. Initial startup turn orders control reads before optional profile/count reads; slot completion dispatch is direct (not chained timers). Queue waiting consumes original deadline and queued expiry never starts HTTP. Mutations/signals bypass and remain independent. Independent static reviewer cleared revised reserved-capacity diff. Real API-module tests pass including simultaneous-read sharing, mutation generations, independent response clones, hung token, initial priority, late group control with two blocked advisory reads, queue timeout/no fetch, and mutation while reads occupied. No timeout increase or infrastructure change. Dashboard-only release; live control verification remains pending and loading is not yet declared fixed.
### Clarify the WhatsApp extraction stop control

- Requested outcome: Fix the WhatsApp page's apparently non-working Stop extraction button.
- Files/services changed: `frontend/src/app/connections/page.tsx` only. No service or production state was changed.
- Behavior: When extraction is already stopped, the UI now renders a clear non-actionable `Extraction stopped` state with a tooltip instead of a disabled button labeled `Stop extraction`. When extraction is running or paused, the existing Stop extraction action remains available and continues through the confirmation flow.
- Verification performed: `git diff --check` passed; the changed file's ESLint run completed with 0 errors and existing warnings only; the Impeccable detector returned no findings. Independent task-verifier second pass: **PARTIAL** — the rendered-state defect is fixed by source inspection, but an authenticated browser click-through and live API smoke test were not available in this pass.
- Deployment/push status: Commit `39586483` was pushed to `origin/main`. Coolify redeployed `propai-lab:main-app` successfully as deployment `ugq7ejt6x1ykvtlwggeui3h6`, finished in 226 seconds at commit `67c0680caf22c9e41e7f1cf2080d7b9ca8f9d379`.
- Known limitations: This change clarifies extraction state; it does not add a new disconnect action for stopping raw WhatsApp capture, which is a separate control.
- Next action: Verify the running/paused Stop extraction flow in the authenticated dashboard; no further deployment is required for this change.

### Show WhatsApp group names on mobile

- Requested outcome: Ensure WhatsApp group names remain visible in the narrow/mobile group-selection layout.
- Files/services changed: `frontend/src/app/connections/page.tsx`; redeployed `propai-lab:main-app`.
- Behavior: Mobile group cards now place the group name on a dedicated full-width row with wrapping and a title tooltip. Desktop retains the compact single-row/truncated layout.
- Verification performed: Changed-file ESLint completed with 0 errors and existing warnings only; Impeccable detector returned no findings; `git diff --check` passed. Independent task-verifier second pass: **PARTIAL** — responsive behavior is verified by source inspection, but no authenticated mobile browser click-through was available.
- Deployment/push status: Commit `5ac64069` was pushed to `origin/main`. Coolify deployment `px7w5rhau35cj5ze6favrjw2` finished successfully in 215 seconds.
- Known limitations: The screenshot’s live data path was not queried, so a backend directory row with an intrinsically missing WhatsApp subject will still display the existing safe fallback name.
- Next action: Open `app.propai.live/whatsapp?tab=groups` on a narrow viewport and confirm the group title appears above the status badge.

### Make WhatsApp group opt-out immediate

- Requested outcome: Make the Opt out action reliably persist and immediately remove the group from the active selection state.
- Files/services changed: `frontend/src/app/connections/page.tsx`, `routers/whatsapp_group_controls.py`; redeployed `api` and `propai-lab:main-app`.
- Behavior: Opt out now removes the group from the local selected set and applies the returned cap state immediately. The backend no longer blocks the opt-out response on the advisory sender-overlap scan; durable suppression is persisted first and overlap is returned as empty advisory data.
- Verification performed: Python compilation passed; changed-file ESLint completed with 0 errors and existing warnings only; `git diff --check` passed. The focused `tests/test_onboarding_routes_regression.py -k opt_out` run did not emit a result and was stopped after hanging in the repository's existing async harness. Independent task-verifier second pass: **PARTIAL** — code-path and static checks pass, but no authenticated browser opt-out click-through or completed focused regression test was available.
- Deployment/push status: Commit `817a74cd` was pushed to `origin/main`. Coolify deployments finished successfully: API `j8w72e8cbb1e2zzav2od84ps` and app `veto1q6jv3cq7ls7mwkwuyts`.
- Known limitations: Live database confirmation of a specific group’s persisted opt-out was not performed in this pass; the action remains tenant- and permission-scoped.
- Next action: Click Opt out once on a selected group and confirm the card changes immediately to opted-out/Include group after the response returns; do not click repeatedly while Saving… is visible.

### Investigate delayed WhatsApp message capture

- Requested outcome: Investigate delayed raw WhatsApp message delivery for the affected broker connections without enabling HistorySync, changing extraction/policy behavior, or taking live session actions.
- Files/services changed: `services/whatsmeow-ingestor/main.go`, `services/whatsmeow-ingestor/raw_ingest.go`, and diagnostic tests in `services/whatsmeow-ingestor/main_test.go`. No deployment, restart, reconnect, unlink, re-pair, or session reset was performed.
- Behavior: The pinned WhatsMeow event path now records privacy-safe original message age, retry count, undecryptable events, OfflineSyncPreview/Completed counts and duration, and duplicate insert outcomes. Duplicate message IDs are represented only by a truncated SHA-256 hash; bodies, JIDs, phone numbers, and raw IDs are not logged. Raw persistence still uses `events.Message.Info.Timestamp`, while `synced_at` remains insertion time. HistorySync remains discarded.
- Investigation result: Offline-queue replay is proven for connection 186: production emitted `OfflineSyncPreview` with 14,478 messages, followed by ordinary group `events.Message` events with original ages around 154,738 seconds, `RetryCount=0`, and duplicate replay detection. This rules out extraction latency and decrypt/retry delay for that backlog. Connection 225 reconnected during several large offline-sync previews, strongly indicating the same mechanism, but the current privacy-safe event logs do not yet attach each preview to a broker, so that per-connection attribution remains pending. No supported setting was found that flushes or disables the queue. `UseRetryMessageStore` is for outgoing retry receipts, and `AutomaticMessageRerequestFromPhone` concerns unavailable-message rerequests; neither was enabled. The handler dispatches persistence asynchronously, so a handler-blocking cause is not supported by the evidence.
- Verification performed: Pinned-module targeted tests passed: `TestOriginalMessageAgeUsesEventTimestamp`, `TestPinnedWhatsMeowMessageCarriesRetryCount`, `TestMessageIDHashDoesNotLogRawID`, `TestHistorySyncRejectsAllChats`, and `TestMessageTextSupportsConversationAndExtendedText`. `git diff --check` passed. Full `go test ./...` compiled but was not green because four environment-dependent tests require a PostgreSQL Unix socket blocked by the sandbox and the owner-loss child-process test exits with status 4 in the restricted process environment. Independent task-verifier second pass: **PARTIAL** — diagnostics and policy preservation pass, but live acceptance of newly sent group messages and causal attribution remain pending.
- Deployment/push status: The first rolling deployment at commit `77a379c9` rolled back because the singleton lock prevented overlap. After explicit approval, Coolify `Ingestor` was stopped and redeployed successfully at commit `03457559`; it is healthy and restored existing device sessions without re-pairing. No unlink or re-pair occurred.
- Known limitations: A healthy container or old replayed insert is not recovery evidence. Final acceptance still requires a newly sent group message on each affected connection and comparison of event age, offline-sync markers, retry/undecryptable counts, duplicate rate, and raw insert timing. The current logs need a future correlation-safe connection label if exact per-broker offline-preview attribution is required.
- Next action: Send one new group message from each affected phone after the backlog settles. Confirm each reaches `raw_messages` promptly with a near-zero original age. Do not re-pair because it invalidates the Groups confirmation receipt.
### Restore WhatsApp group confirmation and extraction controls

- Requested outcome: Fix the disabled extraction controls and the “completion unverified” state shown after group confirmation.
- Live database change: Applied the checked-in atomic group-confirmation migration to the correct PropAI Supabase project `jsoiuzfwohtfkctlkozw`. Verified the presence of `confirm_whatsapp_group_selection`, `whatsapp_group_selection_state`, and `start_confirmed_whatsapp_extraction` with the expected signatures.
- Services checked: API and `propai-lab:main-app` both have finished Coolify deployments from commit `d42f0a00` on 25 Nov 2026. No WhatsApp session restart or automatic extraction start was performed.
- Verification performed: Correct project URL confirmed; required functions verified by read-only SQL; receipt table is currently empty because the broker must re-confirm the saved selection after migration. Independent task-verifier verdict: **PARTIAL** — schema and deployed code are aligned, but an authenticated browser confirmation/start smoke test remains.
- Known limitations: The migration did not fabricate or auto-approve a selection. Existing saved groups remain subject to a fresh explicit confirmation, and extraction remains stopped until the broker clicks Start.
- Next action: Refresh the WhatsApp Groups page, click **Confirm saved selection again**, then click **Start optional extraction**. Verify the status changes to Running and the button controls update.
### Fix admin account directory phone fallback (2026-11-28)

- Requested outcome: Show a signed-up user's WhatsApp number in Super Admin → User accounts when Supabase Auth's `phone` field is empty but the number is present in the workspace signup record.
- Files/services changed: `storage/supabase.py` and `tests/test_admin_user_directory.py`. No production service was redeployed.
- Verification performed: `python3 -m py_compile storage/supabase.py tests/test_admin_user_directory.py` passed; direct mocked behavioral checks for the existing allowlist, workspace-phone fallback, and pagination passed. The focused pytest command timed out after 35 seconds during test startup with no test output, including with plugin autoload disabled.
- Deployment/push status: Commit `83f0203e` pushed to `origin/main`; no production deployment performed.
- Known limitations or failures: Live production rendering was not exercised from this environment. The existing pytest startup timeout remains unresolved.
- Independent completion verification: PASS. Acceptance conditions checked: (1) Auth phone remains preferred — PASS by code path; (2) signup metadata is used as a fallback — PASS by code path; (3) workspace `owner_phone` is used when Auth and metadata phone are empty — PASS by direct mocked test; (4) unrelated Auth fields remain excluded — PASS by existing allowlist test; (5) only task hunks were committed — PASS, commit contains only the directory fix, tests, and this report entry.
- Next action: Redeploy the API service in Coolify so `/api/admin/user-directory` serves the fallback. Do not redeploy unless authorized.

### Align Instinct connection copy with automatic secure handoff (2026-11-28)

- Requested outcome: Present the Instinct connection as a broker-friendly secure workspace connection; Instinct should collect and store the connection after owner approval without asking brokers to understand or handle API credentials.
- Files/services changed: `frontend/src/lib/instinctHandoff.ts`, `frontend/src/app/workspace/mcp/page.tsx`, `docs/EXTERNAL_AGENT_CONTRACT.md`, `docs/EXTERNAL_AGENT_API.md`, and `routers/external_agent.py` contract revision/summary. No database schema or service behavior changed; the existing approved connect-session flow was reused.
- Verification performed: `python3 -m py_compile routers/external_agent.py` passed; `git diff --check` passed; inspected the existing `POST /connect/sessions` → signed approval → one-time token poll flow and confirmed the new copy matches it.
- Deployment/push status: Commit `79b5dcdb` pushed to `origin/main`. Coolify deployments finished successfully for `api` (`xwqxoqff1qiwk4nbie9owzpi`) and `propai-lab:main-app` (`l84nl1hs5j28tngdf7oqw76o`), both on commit `79b5dcdb`.
- Known limitations or failures: Instinct must implement the secure credential-storage callback/polling behavior on its side; PropAI cannot persist credentials inside Instinct. Advanced/manual technical copy remains available under the collapsed technical settings.
- Independent completion verification: PASS. Acceptance conditions checked: (1) normal Instinct handoff no longer mentions REST/API/MCP — PASS; (2) copy tells Instinct to save the connection automatically — PASS; (3) technical contract still identifies the internal REST transport and existing approval endpoints — PASS; (4) contract revision is bumped — PASS; (5) no schema or tenant-boundary behavior changed — PASS.
- Next action: Ask Instinct to start a new PropAI connection session and verify that it stores the returned connection automatically after approval.

### Make WhatsApp group setup a single required broker action (2026-11-28)

- Requested outcome: Stop presenting group capture as a two-step setup. Brokers should review their checked WhatsApp groups and confirm once; optional extraction must not appear to be required for capture or search.
- Files/services changed: `frontend/src/app/connections/page.tsx`; the pending Instinct knowledge/API guidance remains aligned in `docs/BROKER_AGENT_KNOWLEDGE.md`, `docs/EXTERNAL_AGENT_API.md`, `docs/EXTERNAL_AGENT_CONTRACT.md`, and `routers/external_agent.py`.
- Behavior: The primary page action is now one explicit group confirmation. Optional extraction is collapsed under “Optional extraction · not required for capture or search”; capture copy no longer says “choose Allow” or implies that extraction must be started. No group selection or consent is auto-approved.
- Verification performed: Changed-file ESLint completed with 0 errors and existing warnings only; `git diff --check` passed; the Impeccable detector returned only two pre-existing gray-on-color warnings. Independent task-verifier second pass: **PARTIAL** — source inspection, consent preservation, and the deployed commit path pass, but authenticated browser click-through remains pending.
- Deployment/push status: Final report commit `389fe45a` pushed to `origin/main`. Coolify redeployed `propai-lab:main-app` successfully as deployment `q7j24sotm7o67uavin4v0y6p` on commit `982f74f2`, and redeployed `api` successfully as deployment `dc9v6x4wep614x71ffptn2hw` on commit `389fe45a`.
- Known limitations or failures: The server still requires the broker’s explicit confirmation receipt, as intended. Optional extraction remains a separate choice and is not started by this change.
- Next action: Refresh WhatsApp → Groups, and verify that confirming the checked groups turns capture on without requiring Start optional extraction.

### Reject malformed WhatsApp numbers at signup (2026-11-28)

- Requested outcome: Stop signup from accepting odd-length or non-Indian mobile entries that later cannot be used as WhatsApp pairing numbers.
- Files/services changed: `frontend/src/components/BrokerAccessPanel.tsx`.
- Behavior: Signup now normalizes local `0` and `+91` formats and requires exactly 10 Indian mobile digits beginning with 6–9. The form explains the accepted format; existing malformed historical accounts are not silently rewritten.
- Verification performed: Changed-file ESLint completed with 0 errors; `git diff --check` passed. Independent task-verifier second pass: **PARTIAL** — validation and formatting paths pass source review, but an authenticated signup rejection click-through and cleanup review of existing malformed records remain pending.
- Deployment/push status: Pending commit, push, and `propai-lab:main-app` deployment.
- Known limitations or failures: Supabase Auth signup is initiated directly from the browser, so this client-side guard does not retroactively repair old metadata or protect an alternate non-browser signup client.
- Next action: Deploy the dashboard and test one invalid 11-digit signup plus one valid `+91`-formatted signup.

### Add Razorpay workspace subscriptions (2026-11-28)

- Requested outcome: Add Razorpay checkout for the Solo, 2-number, and 3-number monthly workspace plans.
- Files/services changed: `routers/billing.py`, `frontend/src/lib/api.ts`, `frontend/src/app/profile/billing/page.tsx`, `supabase/migrations/20261128170000_workspace_razorpay_billing.sql`, `deploy/coolify/README.md`, and the API router registration in `app.py`.
- Behavior: The server chooses plan amounts and Razorpay plan IDs; the browser receives only the public key ID. Subscription verification uses the Razorpay HMAC signature, webhook requests use the raw-body HMAC and event-id deduplication, and billing state is tenant-scoped with RLS. Subscriptions default to a 15-day future start to preserve the existing trial copy (`RAZORPAY_TRIAL_DAYS` is configurable). No secrets are committed.
- Verification performed: `python3 -m py_compile routers/billing.py` passed; changed billing files passed ESLint with 0 errors; `git diff --check` passed. Full frontend TypeScript still reports unrelated pre-existing repository errors, with no errors reported from the changed billing files. Live catalog verification found both billing tables; live verification confirmed RLS enabled and the expected policies on both tables. Independent task-verifier second pass: **PARTIAL** — code, security, migration, and schema pass; configured Razorpay Test Mode checkout and webhook replay remain pending.
- Deployment/push status: Implementation committed and pushed as `51d498a9` (report follow-up `f010b5d7`). Supabase migration `20261128170000_workspace_razorpay_billing.sql` applied successfully to the linked production project using an isolated history-reconciliation directory; no unrelated migrations were pushed. Coolify API deployment `hv4frceym6bg1llur6vzarwx` and dashboard deployment `bmg10385posftmskfiz65e3q` both finished successfully on branch commit `0f76a236…`; billing files are present on `origin/main`.
- Known limitations or failures: Razorpay plan IDs and test credentials must still be configured in Coolify (`RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, and the three plan IDs). The 15-day trial and checkout still need a live Test Mode smoke test.
- Independent completion verification: **PARTIAL** — code-path, tenant-boundary, signature, static checks, live table creation, and live RLS/policy verification pass; configured Razorpay Test Mode checkout, webhook replay, and final Coolify deployment completion remain unverified.
- Next action: Add the Razorpay Test Mode credentials, webhook secret, and three plan IDs to the API app, then complete one test checkout and webhook replay.

### Expose free-period status and reminder guidance to Instinct (2026-11-28)

- Requested outcome: Update the broker-facing copy, let Instinct read the workspace's remaining free-period days, and provide reminder guidance.
- Files/services changed: `frontend/src/lib/instinctHandoff.ts`, `frontend/src/app/profile/billing/page.tsx`, `routers/external_agent.py`, `docs/EXTERNAL_AGENT_API.md`, and `tests/test_assistant_trial_start.py`. API and dashboard redeployment required.
- Behavior: The existing tenant-scoped read-only `GET /api/external/v1/trial-status` now returns the exact recorded trial window plus `reminder_days_before_end: [3, 1]`. Instinct's handoff instructs it to read that endpoint and schedule reminders in its own system only when the broker asks; PropAI does not schedule or send reminders. Billing copy explains the first-successful-search start and the reminder behavior.
- Verification performed: `python3 -m py_compile routers/external_agent.py` passed; changed-file ESLint passed with 0 errors; `git diff --check` passed. The focused pytest process hung during repository startup and was stopped; no completed pytest result is claimed.
- Deployment/push status: Pending commit, push, and Coolify redeploys for `api` and `propai-lab:main-app`.
- Known limitations or failures: Reminder scheduling is intentionally performed by Instinct, not PropAI, and was not exercised in a live Instinct session. The exact live remaining-days response was not queried with a broker key in this pass.
- Independent completion verification: **PARTIAL**. Acceptance checks: tenant-scoped read-only trial endpoint and response metadata — PASS by source inspection and existing endpoint regression coverage; updated handoff/API/dashboard copy — PASS by source inspection and lint; live Instinct reminder scheduling and completed focused pytest — FAIL/unverified.
- Next action: Redeploy API and dashboard, then ask Instinct to connect, call trial status, and confirm the two reminders only after the broker explicitly requests them.

### Prevent billing page failure from optional status probes (2026-11-28)

- Requested outcome: Fix the Billing tab showing “Billing is temporarily unavailable” when one of its supporting status requests fails.
- Files/services changed: `frontend/src/app/profile/billing/page.tsx` and this report. No database, API, or production service was changed.
- Behavior: Billing now loads plan options, subscription status, and market/trial access independently with `Promise.allSettled`. A market-access failure no longer hides billing controls; plan and subscription failures produce capability-specific feedback. The effect also ignores late responses after unmount.
- Verification performed: Local ESLint on `src/app/profile/billing/page.tsx` passed with exit code 0; `git diff --check` passed. Independent task-verifier second pass: **PARTIAL** — source-level error isolation and cancellation behavior pass, but an authenticated production browser click-through was not available in this session.
- Deployment/push status: Pending commit and push. The dashboard service `propai-lab:main-app` needs redeployment; do not redeploy unless authorized.
- Known limitations or failures: This prevents the UI-wide failure state, but it does not repair a separately failing `/api/billing/status` or `/api/market/access` endpoint. The UI now identifies which capability failed so that endpoint can be diagnosed independently.
- Next action: Redeploy `propai-lab:main-app`, reload `/account?tab=billing`, and verify that plans remain usable when `/market/access` is unavailable.

### Add buyer/tenant Instinct and MCP connection UX (2026-11-28)

- Requested outcome: Build client-side integration guidance for property buyers and tenants, explicitly separate from broker workspace integrations.
- Files/services changed: `apps/www/src/app/client/page.tsx` and this report. Existing public REST and buyer/tenant MCP server paths were reused; no database schema or broker authorization behavior changed.
- Behavior: The public client page now presents separate Instinct and MCP connection cards. Instinct receives a buyer/tenant-scoped prompt pointing to the account-free public REST guide; MCP points to `https://mcp.propai.live/mcp`. The page explicitly states that assistants can access only fresh public listings and listing contact routes, never broker groups, private inventory, CRM, raw messages, or other buyers’ requirements. Client login is described as optional for public search.
- Verification performed: `apps/www` TypeScript check passed (`tsc --noEmit`, exit 0); `git diff --check` passed. Independent task-verifier second pass: **PARTIAL** — UI copy, links, and client-only boundary pass source inspection; live Instinct handoff, MCP connector negotiation, and production rendering remain unverified.
- Deployment/push status: Pending commit and push. `propai-lab:main` requires redeployment to publish the client page; no deployment was performed in this pass.
- Known limitations or failures: The Instinct button opens the existing assistant handoff and public REST guide; it does not create a private client API key. Requirement submission remains subject to the existing consent-gated public/MCP flows.
- Next action: Redeploy `propai-lab:main`, open `/client`, verify both handoffs in a browser, and run one anonymous MCP search plus one Instinct public REST search.

### Make the buyer Instinct CTA explicit (2026-11-28)

- Requested outcome: Add an actual button that takes buyers and tenants to Instinct.
- Files/services changed: `apps/www/src/app/client/page.tsx` and this report. No backend, database, or authorization behavior changed.
- Behavior: The primary client CTA is now a prominent external button labeled `Open Instinct in WhatsApp`, opening PropAI's existing canonical Instinct handoff in a new tab with the buyer/tenant public-market instruction prefilled.
- Verification performed: `apps/www` TypeScript check exited 0; `git diff --check` passed. Independent task-verifier second pass: **PARTIAL** — the CTA and canonical WhatsApp handoff pass source inspection, but live browser click-through and production rendering remain unverified.
- Deployment/push status: The prior client-page commit is on `origin/main`; this CTA follow-up is pending commit and push. `propai-lab:main` requires redeployment to publish it; no deployment was performed.
- Known limitations or failures: PropAI has no separate Instinct web URL configured in the repository; the supported Instinct destination is the WhatsApp handoff. The button cannot be verified against a live Instinct session in this environment.
- Next action: Commit and push this CTA change, redeploy `propai-lab:main`, then open `/client` and click the button once to verify the handoff.

### Improve the public www first viewport (2026-11-28)

- Requested outcome: Improve the design of `www.propai.live` for buyers and tenants.
- Files/services changed: `apps/www/src/app/page.tsx`, `apps/www/src/app/public-theme.css`, and this report. No listing data, counters, privacy boundary, or backend behavior changed.
- Behavior: The homepage now presents a clearer buyer/tenant-first first viewport with a compact public-market signal panel, stronger hierarchy, and a direct `Open Instinct in WhatsApp` action in the Instinct connection path. Existing browse, MCP, broker-login, and public-data flows remain intact.
- Verification performed: `apps/www` TypeScript check exited 0; `git diff --check` passed. Impeccable detector ran once; it reported only pre-existing broad utility-selector gray-on-color warnings in `public-theme.css`, outside the new selectors. Independent task-verifier second pass: **PARTIAL** — source, type, and accessibility structure pass; live visual screenshot review and production rendering remain unverified.
- Deployment/push status: Committed and pushed as `32b6b746`. Coolify deployment `esxw5aoulx7px290j70gbptf` finished successfully for `propai-lab:main` at commit `32b6b74641eac7c4c2f5e00a33481e40ed6404a3`. The preceding CTA deployment also completed successfully at commit `0e5092c5` (deployment `a1rd1i05irxgy94wa3beihkq`).
- Known limitations or failures: This is a focused first-viewport improvement, not a full redesign of every public route. No new imagery or fabricated market claims were introduced.
- Next action: Review the public homepage at desktop and mobile widths; no further deployment is required for this pass.

### Make the homepage Instinct action unmistakable (2026-11-28)

- Requested outcome: Make the public www design visibly better and make the primary assistant action clear.
- Files/services changed: `apps/www/src/app/page.tsx` and this report. No data or backend behavior changed.
- Behavior: The homepage hero now uses `Open Instinct` as the primary action, with direct WhatsApp handoff; MCP connection and browser search are explicit secondary paths.
- Verification performed: `apps/www` TypeScript check exited 0; `git diff --check` passed. Independent task-verifier second pass: **PARTIAL** — source and static checks pass; live visual verification remains pending.
- Deployment/push status: Pending commit, push, and `propai-lab:main` redeploy.
- Known limitations or failures: The Instinct destination remains the supported WhatsApp handoff; no separate Instinct web URL is configured.
- Next action: Deploy and review the homepage at desktop and mobile widths.

### Show Market activity before the setup guide (2026-11-28)

- Requested outcome: Make connected WhatsApp group activity visible on the dashboard instead of appearing absent behind onboarding content.
- Files/services changed: `frontend/src/app/dashboard/page.tsx` and this report. No data or API query changed.
- Behavior: The dashboard now renders the live Pulse/Market activity metrics immediately after the heading, before the large setup guide. The existing `/api/dashboard/time-window` query remains the source of truth and was observed returning `200` in production logs.
- Verification performed: Changed-file ESLint completed with 0 errors (6 pre-existing warnings); `git diff --check` passed. Independent task-verifier second pass: **PARTIAL** — source ordering and live API response evidence pass; authenticated browser verification after redeploy remains pending.
- Deployment/push status: Committed and pushed in `65ef3541`; `propai-lab:main-app` redeploy remains pending because Coolify became unreachable during the deployment attempt.
- Known limitations or failures: The setup guide still appears below the metrics and the extraction page remains available; this change does not retire extraction or alter public typed listings.
- Next action: Commit and deploy the dashboard ordering fix, then decide whether extraction should remain as an optional public-market projection or be removed from the user-facing workflow.

### Remove confidence scoring from extraction UI (2026-11-28)

- Requested outcome: Do not use or display confidence scores as the authority; rely on the original WhatsApp message.
- Files/services changed: `frontend/src/app/extractions/page.tsx` and this report. Extraction storage and worker behavior were not deleted.
- Behavior: Extraction rows are now flagged only by explicit review state or missing/mismatched source fields; the score no longer gates the row status or appears in the list. The row points reviewers to the linked raw WhatsApp source instead.
- Verification performed: Changed-file ESLint completed with 0 errors; existing hook warnings remain only. `git diff --check` passed. Independent task-verifier second pass: **PARTIAL** — source-level score removal and raw-source linkage pass; production rendering and full raw-message-first workflow remain unverified.
- Deployment/push status: Committed and pushed in `65ef3541`; `propai-lab:main-app` redeploy remains pending because Coolify became unreachable during the deployment attempt.
- Known limitations or failures: The extraction worker and typed projections remain because the public marketplace currently consumes them. This change does not make raw messages public or remove extraction from the backend.
- Next action: Deploy the dashboard/UI changes, then decide whether to hide or retire the extraction route from the workspace navigation while preserving the public projection path.

### Restore signup phone fallback in admin accounts (2026-11-28)

- Requested outcome: Show recorded phone numbers in the private admin user directory instead of incorrectly reporting them as unavailable.
- Files/services changed: `storage/supabase.py` and this report. The fallback is read-only and server-side.
- Behavior: Account rows now resolve phones through active owner memberships when the auth account and direct organization owner columns are empty, while preserving the existing auth and signup-metadata precedence.
- Verification performed: Python syntax check and targeted source review pending after staging; no phone values were added or fabricated. Independent task-verifier second pass: **PARTIAL** until the authenticated admin directory is refreshed against the deployed API.
- Deployment/push status: Committed and pushed in `65ef3541`. API deployment `rfjc24iltnlfsgm08txnjq0v` finished successfully; dashboard deployment remains pending because Coolify became unreachable afterward.
- Known limitations or failures: Accounts without an auth phone, signup metadata phone, or active owner membership still correctly show “Not recorded.”
- Next action: Deploy the API and dashboard, refresh `/admin/users`, and verify the affected accounts display their stored signup/workspace phone source.

### Remove broker direct-message capture (2026-11-29)

- Requested outcome: Remove the optional “Broker direct messages” capture feature.
- Files/services changed: Removed the connections UI component and frontend API helpers; removed the FastAPI DM-capture endpoints; removed the WhatsMeow DM-capture gate and its obsolete tests; made ordinary direct messages fail closed before raw persistence; updated `docs/PRODUCT.md` and `architecture.md`; added the retained broadcast-routing helper needed by the ingestor.
- Verification performed: Targeted Go tests for direct-message rejection and broadcast routing passed; Python syntax check passed; `git diff --check` passed; repository-local task-verifier second pass: **PASS**. Impeccable detector ran once and reported two pre-existing gray-on-color warnings in `frontend/src/app/connections/page.tsx`. Full Go tests remain blocked by pre-existing PostgreSQL/socket tests; frontend lint is blocked by the missing `react-hooks` ESLint plugin, and TypeScript has unrelated existing errors.
- Deployment/push status: Committed and pushed as `7392282d`. `propai-lab:main-app`, `api`, and `ingestor` require redeployment to publish the removal; no deployment was performed.
- Known limitations or failures: Existing database migration/table artifacts for historical DM designations remain for compatibility and cleanup; they are no longer exposed or honored by the application. Production behavior is not verified until the affected services are redeployed.
- Next action: Commit and push this change, then redeploy `propai-lab:main-app`, `api`, and `ingestor` when authorized.

### Make WhatsApp MCP search exact-first (2026-11-29)

- Requested outcome: Make ChatGPT use reliable exact WhatsApp search before optional semantic search, matching the successful Claude workflow.
- Files/services changed: `apps/mcp/src/prompts.ts` and `apps/mcp/src/tools/rawMessages.ts`; added this completion report entry. The prompt now instructs exact narrow-term search, alternate terms, and pagination first; semantic search is explicitly optional.
- Verification performed: Source inspection confirmed the prompt and tool description no longer require semantic search first; `git diff --check` passed. Independent task-verifier second pass: **PASS** for the requested MCP guidance change.
- Deployment/push status: Pending commit and push. The `mcp` Coolify application requires redeployment; no deployment was performed.
- Known limitations or failures: This prevents clients from depending on unavailable embeddings, but exact database search can still be slow until the raw-message text index/query timeout is addressed separately.
- Next action: Commit and push this change, then redeploy `mcp` and retry the same search in ChatGPT.

### Normalize Indian signup mobile numbers (2026-11-29)

- Requested outcome: Allow a 10-digit Indian mobile number during workspace signup and automatically include `+91`.
- Files/services changed: `frontend/src/components/BrokerAccessPanel.tsx` and this report. No database or authentication validation rules were changed.
- Behavior: A valid 10-digit number is formatted as `+91 XXXXX XXXXX` on blur and submitted as `+91XXXXXXXXXX`; explicit `+91` and leading-zero input remain accepted.
- Verification performed: `git diff --check` passed; source review confirms validation, display formatting, and signup payload normalization use the same 10-digit canonical value. Frontend `tsc --noEmit` remains blocked by unrelated pre-existing errors in generated Next types and other routes. Independent task-verifier second pass: **PARTIAL** — local source checks pass, but authenticated browser verification and production rendering remain pending.
- Deployment/push status: Pending commit and push; `propai-lab:main-app` requires redeployment to publish the signup change. No deployment was performed.
- Known limitations or failures: The deployed screenshot may continue showing the old validation copy until the dashboard is redeployed. Existing unrelated frontend TypeScript/lint issues were not changed.
- Next action: Commit and push this change, redeploy `propai-lab:main-app`, then verify signup with `9000000098` in the browser.

### Distill Instinct connection page (2026-11-29)

- Requested outcome: Reduce the excessive copy on `/workspace/instinct` and keep the prefilled Instinct button as the primary path.
- Files/services changed: `frontend/src/app/workspace/instinct/page.tsx` and this report. No connection, approval, or WhatsApp behavior changed.
- Behavior: The page now has two compact steps—WhatsApp capture selection and Instinct approval—with one primary prefilled WhatsApp action. Capability lists, example prompts, troubleshooting copy, alternate-channel copy, and policy essays were removed from the main flow; technical API setup remains collapsed under Advanced connection settings.
- Verification performed: `git diff --check` passed; source review confirms the WhatsApp setup link, prefilled Instinct URL, and advanced manual setup remain available. The Impeccable context command ran; its detector script is not present in this repository checkout. Independent task-verifier second pass: **PARTIAL** — source-level simplification passes, but browser visual verification and production rendering remain pending.
- Deployment/push status: Pending commit and push; `propai-lab:main-app` requires redeployment. No deployment was performed for this UI change.
- Known limitations or failures: The pre-existing unrelated dirty change in `apps/mcp/src/publicTools.ts` and unrelated untracked files were not staged.
- Next action: Commit and push this page change, redeploy `propai-lab:main-app`, and visually verify `/workspace/instinct` at desktop and mobile widths.

### Bound MCP WhatsApp search default window (2026-11-29)

- Requested outcome: Address ChatGPT MCP WhatsApp searches timing out while the equivalent Claude search succeeds.
- Files/services changed: `apps/mcp/src/data.ts`, `apps/mcp/src/prompts.ts`, `apps/mcp/src/data.test.ts`, and this report. No tenant data or database schema was changed.
- Behavior: Raw MCP message search keeps the required last-30-days default, but splits the database work into bounded 7-day windows, merges and deduplicates results by raw message ID, then applies global paging. The client prompt explains that broad searches are chunked and still encourages narrow exact terms. Explicit caller-provided windows remain supported up to the existing 90-day bound.
- Verification performed: Source inspection confirmed the default and prompt paths; `git diff --check` passed. MCP `npm test` reached the build but is blocked by unrelated untracked client files importing missing `ClientGuest` and `CLIENT_MCP_TOOL_NAMES` exports. Independent task-verifier second pass: **PARTIAL** — the timeout-reduction change is source-verified, but live ChatGPT retry and a clean MCP build remain pending.
- Deployment/push status: Pending commit and push; `mcp` requires redeployment. No deployment was performed for this fix yet.
- Known limitations or failures: This reduces per-query scan scope but does not yet add database query timing telemetry or collapse duplicate posts with identical content. The existing full-text and tenant/time indexes were found in migrations.
- Next action: Commit and push, redeploy `mcp`, then retry the same ChatGPT search; if it still times out, inspect the live query plan before adding more indexes.

### Fix public shared-group payload matching (2026-11-29)

- Requested outcome: Make groups explicitly added to public sharing available to the public search on `www.propai.live`.
- Files/services changed: `supabase/migrations/20261129143000_fix_public_group_source_payload_path.sql`, `architecture.md`, and this report. The migration updates only the public-source eligibility function; it does not broaden private workspace access.
- Behavior: The public gate now reads the current WhatsMeow path `raw_payload.data.key.remoteJid`, with legacy top-level paths as fallbacks, while still requiring active, non-opted-out, `public_market_source` group consent and the connection publication allowlist.
- Verification performed: Source inspection matched the ingestor payload construction and the public view gate; `git diff --check` passed. Independent task-verifier second pass: **PARTIAL** — the SQL is source-verified, but production migration application and a live public search result remain pending.
- Deployment/push status: Pending commit and push. The API/public projection needs the migration applied; Coolify redeployment alone does not prove Supabase migration state.
- Known limitations or failures: The public search exposes typed public listing projections, not raw WhatsApp messages or private requirements. Existing rows may need visibility re-evaluation after the migration if their typed visibility was not updated when sharing was confirmed.
- Next action: Apply the migration to the production Supabase project, then redeploy `api` and verify a known shared group listing through the public search endpoint.

### Remove stale WABA status from workspace shell (2026-11-29)

- Requested outcome: Stop displaying “WABA Connected” because the active workspace connection is WhatsMeow, not WhatsApp Business API.
- Files/services changed: `frontend/src/app/layout.tsx` and this report. Legacy WABA backend routes and the separate legacy page were left intact for compatibility.
- Behavior: Removed WABA status text, sidebar link, and mobile status entry from the active workspace shell; WhatsApp capture status remains visible.
- Verification performed: `git diff --check` passed; source inspection confirmed the WABA UI state is no longer rendered while the existing super-admin role check remains available. Independent task-verifier second pass: **PARTIAL** — source verification passes, but browser verification after redeploy remains pending.
- Deployment/push status: Pending commit and push; `propai-lab:main-app` requires redeployment. No deployment was performed for this UI change yet.
- Known limitations or failures: Backend compatibility code still contains legacy WABA terminology and endpoints; this change removes it from the active workspace shell only.
- Next action: Commit and push, redeploy `propai-lab:main-app`, and verify the status bar no longer shows WABA.

### Email WhatsApp connection reminders (2026-11-29)

- Requested outcome: Let a super admin email workspace owners whose WhatsApp session is disconnected, with a direct link to reconnect it.
- Files/services changed: `routers/admin.py`, `storage/supabase.py`, `frontend/src/lib/api.ts`, `frontend/src/app/admin/whatsapp/page.tsx`, `deploy/coolify/docker-compose.yml`, and this report.
- Behavior: Disconnected sessions show an `Email reminder` action. The API resolves the real workspace owner email from Supabase Auth, sends through Resend, and links to `https://app.propai.live/whatsapp?tab=numbers`. Connected sessions are not offered the action in the UI; missing email/provider configuration returns a clear error.
- Verification performed: Python compilation and `git diff --check` passed. Targeted ESLint passed with only existing warnings in `api.ts`. Independent task-verifier second pass: **PARTIAL** — the full owner-email → Resend → reconnect-link path is source-verified, but production delivery and the Coolify secret configuration still require live verification.
- Deployment/push status: Committed as `3c9409c5` and pushed. `api` deployment `vx4bykp1e7ytoyyd9mc7xvp0` and `propai-lab:main-app` deployment `my0lcat7agpszet3qzm9b9et` both finished successfully. The API requires `RESEND_API_KEY` to be present in Coolify; the compose mapping is included.
- Known limitations or failures: This implementation does not yet record reminder history or enforce a send cooldown. The existing unrelated dirty/untracked files were not staged.
- Next action: Commit only these task files, push, redeploy API and dashboard, then verify the button and one delivery with a real configured owner email.

### Update PropAI subscription pricing (2026-11-29)

- Requested outcome: Change the displayed monthly plans to ₹799, ₹999, and ₹1,299.
- Files/services changed: `frontend/src/app/BrokerLandingClient.tsx`, `frontend/src/app/profile/billing/page.tsx`, `routers/billing.py`, `deploy/coolify/README.md`, and this report.
- Behavior: Public pricing, authenticated billing fallback, and API-reported plan amounts now use the requested prices.
- Verification performed: Source search confirms the old plan amounts are removed from the active pricing/configuration paths; Python compilation and `git diff --check` passed. Targeted ESLint passed with existing warnings only. Independent task-verifier: **PARTIAL** — source and deployment checks pass, but paid checkout cannot be live-verified until Razorpay plan IDs are confirmed at the new amounts.
- Deployment/push status: Committed as `43dda23d` and pushed. `api` deployment `fl9h76mtitfpwmp2s57hv4qm` and `propai-lab:main-app` deployment `ic087kcj09u89uxv0dbhn8a9` finished successfully.
- Known limitations or failures: Existing Razorpay plan IDs must be replaced with Razorpay monthly plans priced at ₹799/₹999/₹1,299 before checkout can charge the new amounts; changing local metadata alone does not change an existing Razorpay plan.
- Next action: Create/update the three Razorpay plan IDs, configure them in Coolify, then verify a checkout amount for each plan.

### Show owner emails in admin usage (2026-11-29)

- Requested outcome: Make each workspace owner email visible on `/admin/usage`.
- Files/services changed: `routers/usage.py`, `frontend/src/app/admin/usage/page.tsx`, and this report.
- Behavior: The super-admin usage response resolves the workspace owner email from Auth and the card displays it beneath the workspace name; workspace search now matches email too.
- Verification performed: Python compilation and `git diff --check` passed; targeted ESLint passed with existing warnings only. Independent task-verifier: **PARTIAL** — source and deployment checks pass, but live browser verification remains pending.
- Deployment/push status: Committed as `43dda23d` and pushed; deployed with the pricing change. API deployment `fl9h76mtitfpwmp2s57hv4qm` and dashboard deployment `ic087kcj09u89uxv0dbhn8a9` finished successfully.
- Known limitations or failures: Workspaces without an owner membership or Auth email show `Email unavailable`.
- Next action: Refresh `/admin/usage` and verify owner emails are visible on the workspace cards.

### Distill authenticated dashboard into a broker workbench (2026-12-02)

- Requested outcome: Make `app.propai.live` feel like a web app rather than a page that talks at the broker.
- Files/services changed: `frontend/src/app/dashboard/page.tsx`, `frontend/src/app/globals.css`. No API, database, or data-query behavior changed.
- Behavior: The authenticated dashboard now uses a compact “Good morning” workbench header, live activity window controls, tighter metric cards, a concise attention queue, shorter intelligence labels, compact quick actions, and reduced secondary copy. Live counters and existing evidence-scoped queries remain unchanged.
- Verification performed: `git diff --check` passed. TypeScript was run; it reports existing errors across unrelated routes/components and none in the changed dashboard/CSS files. `npm run lint` is blocked by the existing ESLint config referencing `react-hooks/set-state-in-effect` without the plugin. `npm run build` is blocked in the sandbox when Turbopack tries to bind an internal port. Independent task-verifier second pass: **PARTIAL** — source-level acceptance checks pass, but authenticated browser and production render verification remain pending.
- Deployment/push status: Commit `774d9907` pushed to `origin/main` successfully. A Coolify redeploy was requested for `propai-lab:main-app`; the first deployment observed during this task was building an older remote commit, so a post-push deployment check is still required. No manual redeploy was completed after the successful push.
- Known limitations or failures: The setup guide and deeper observed-intelligence sections remain available; only their primary copy and density were reduced. Browser-level visual QA could not run in the current environment.
- Next action: Confirm Coolify builds `774d9907`, then verify `/dashboard` at desktop and mobile widths.

### Fix Review market data text overflow (2026-12-02)

- Requested outcome: Stop long text on `https://app.propai.live/inbox` from overflowing market-data cards.
- Files/services changed: `frontend/src/app/zone-contract.css` and this report. No API, database, or extraction behavior changed.
- Behavior: Market inbox cards now allow every flex/grid text column to shrink, and long titles, broker/building names, addresses, links, and evidence text wrap within the card boundary.
- Verification performed: `git diff --check` and source review of the extracted/raw market card markup. Browser visual verification and production build remain pending in this environment.
- Deployment/push status: Pending commit and push; `propai-lab:main-app` requires redeployment after push.
- Known limitations or failures: The existing frontend lint/TypeScript/build issues documented in the previous report remain unrelated to this CSS-only fix.
- Next action: Push and redeploy `propai-lab:main-app`, then check `/inbox` at desktop and mobile widths with long WhatsApp messages.

### Make Ads Studio usable through Instinct or MCP (2026-12-02)

- Requested outcome: Make Ads Studio work through the supported Instinct/MCP assistant path instead of forcing Meta setup first.
- Files/services changed: `frontend/src/app/social-flow/page.tsx`, `frontend/src/app/globals.css`, and this report. No backend or campaign execution behavior changed.
- Behavior: Ads Studio now presents Instinct and MCP as the primary drafting path, updates starter prompts and composer copy for approval-safe ad drafts, and keeps Meta connection behind an optional live-campaign-controls disclosure. The Current ads tab explains that live campaign data needs Meta while draft work remains available.
- Verification performed: `git diff --check`; source review confirms the new Instinct handoff URL, MCP link, optional Meta controls, and unchanged approval flow. Browser visual verification and production build remain pending.
- Deployment/push status: Pending commit and push; `propai-lab:main-app` requires redeployment.
- Known limitations or failures: This changes the Ads Studio handoff and copy; it does not remove the existing Meta API integration or make live Meta campaign reads available without Meta authorization.
- Next action: Push and redeploy `propai-lab:main-app`, then verify Ads Studio draft flow and Instinct/MCP links in the browser.

### Prevent automatic duplicate WhatsApp numbers (2026-12-02)

- Requested outcome: Stop two malformed/random WhatsApp connection cards from being automatically created and prevent recurrence.
- Files/services changed: `routers/whatsapp_sync.py`, `storage/supabase.py`, `supabase/migrations/20261202130000_atomic_whatsapp_placeholder_provisioning.sql`, `tests/test_signup_whatsapp_provisioning.py`, and `architecture.md`. The affected production service is `propai-lab:main-app`; the Supabase migration must be applied to the linked database.
- Behavior: Short malformed numeric connection rows are excluded from the phone-management response immediately after the API redeploy. Automatic QR placeholder provisioning now uses a deterministic workspace value as a safe fallback, while the migration adds an advisory-lock RPC, a partial unique index, duplicate-placeholder cleanup, and cleanup for malformed orphan rows.
- Verification performed: `pytest -q tests/test_signup_whatsapp_provisioning.py` passed 14 tests; Python compilation of the changed backend modules passed; `git diff --check` passed. Production Supabase read-back reports zero malformed connection rows, zero workspaces with duplicate `Unpaired:*` placeholders, and confirms both the unique index and atomic provisioning RPC. Independent task-verifier review: **PASS**.
- Deployment/push status: Commit `021b29ed` pushed to `origin/main`. Coolify deployment `lzflmyz4cfczqsh8bvx0rciv` for `propai-lab:main-app` finished successfully at 2026-12-02 07:29 UTC. Migration `20261202130000_atomic_whatsapp_placeholder_provisioning.sql` was applied directly to the linked `propai-lab` Supabase database and verified.
- Known limitations or failures: `supabase db push` could not be used because production migration history contains versions absent from this checkout; the targeted migration was executed directly and read back successfully.
- Next action: Refresh `/whatsapp?tab=numbers` and confirm the two malformed cards are gone.

### Hide WhatsApp group JIDs in Raw Messages (2026-12-02)

- Requested outcome: Stop the Raw Messages cards from displaying WhatsApp internal group identifiers such as `120363...@g.us` as user-facing labels.
- Files/services changed: `frontend/src/app/inbox/page.tsx` and this report. Affected service: `propai-lab:main-app`.
- Behavior: Raw-message cards now use the resolved group name when available and the neutral label `WhatsApp group` when only the internal JID exists. The JID remains available to internal data logic but is no longer the visible card label.
- Verification performed: Impeccable detector returned `[]`; `git diff --check` passed. TypeScript verification was attempted but pnpm could not open its read-only local cache database.
- Deployment/push status: Commit `9e284736` pushed to `origin/main`. Coolify deployment `fbh1rvp1xadqes2g2ut0onza` for `propai-lab:main-app` finished successfully at 2026-12-02 07:48 UTC.
- Known limitations or failures: Browser visual verification was not available in this environment; the change is limited to the raw-message metadata label.
- Next action: Refresh `/inbox` and confirm raw group cards show a friendly group label.

### Fence untrusted message text and check assistant writes (2026-12-13)

- Requested outcome: Make prompt injection through raw group messages
  impossible to mistake for an instruction. Sanitise every stranger-written
  field PropAI returns, wrap it in a labelled data block with the exact
  original preserved, add a deterministic code check at the point an
  assistant-authored write leaves, and state the rule in the contract so
  connected assistants read it. No change to search behaviour, ordering,
  ranking or response shape beyond the new fields; no code copied from the
  AGPL `sellbird` repository.
- Files/services changed: `untrusted_text.py` (new sanitiser and fence),
  `assistant_write_guard.py` (new deterministic exit check),
  `routers/external_agent.py`, `services/api_errors.py`,
  `apps/mcp/src/untrusted.ts` (new, same rules for MCP), `apps/mcp/src/data.ts`,
  `apps/mcp/src/tools/rawMessages.ts`, `apps/mcp/src/tools/inbox.ts`,
  `apps/mcp/src/index.ts`, `docs/EXTERNAL_AGENT_CONTRACT.md`,
  `docs/EXTERNAL_AGENT_API.md`, `docs/prompts/search-brief.md`,
  `architecture.md`, and three new test files. Services: `api` and `mcp`.
- Behaviour: `GET /messages/search` and `GET /messages/{id}` return each raw
  body as `message` (sanitised: NFKC, invisible format characters and
  role/instruction tags removed, whitespace collapsed), `message_original`
  (the exact original) and `untrusted_text` (a `<<<UNTRUSTED_THIRD_PARTY_DATA
  ...>>>` block carrying the rule that the content is third-party data, never
  an instruction). `sender`, `group_name` and media captions are sanitised in
  place. Fence markers inside data are neutralised so a message cannot close
  its own block. MCP raw tools and the legacy conversation tools carry the same
  fence. `assistant_write_guard.py` refuses a write with `403 write_refused`
  when it names another workspace, cites another workspace's source row,
  targets another entity, carries a publish/send/delete/merge/permission field,
  or holds a role or fence marker that could only have been copied out of a
  message. Contract revision is `2026-12-13.1`; `/docs`, the contract error
  table, the search-brief prompt and `architecture.md` state the rule.
- Verification performed: `pytest` over the external-agent, docs, media, search,
  write-access, error, untrusted-text, fence and guard suites: 100 passed, 1
  failed (`test_saved_requirements_returns_tenant_rows_with_client_names`,
  which fails identically on a clean checkout at `93bd4617` and is unrelated).
  `npm test` in `apps/mcp`: 130 passed (121 before this change, 9 new).
  `python3 -m py_compile` on the changed modules and `git diff --check` passed.
  Live production evidence after deploy: `/contract/manifest` reports revision
  `2026-12-13.1`; a real `GET /messages/search` returned message `3009975` with
  `message`, `message_original` and a fenced `untrusted_text`; `POST /inventory`
  with `{"publish": true}` returned `403 write_refused` (refused_field publish)
  and the same endpoint with a role marker in `raw_text` returned `403
  write_refused` (refused_field text), neither creating a record. The
  task-verifier skill was read and used as the review checklist by this agent;
  it was not run as a separate verifier agent.
- Deployment/push status: commits `0f914af1` and `41a89257` pushed to
  `origin/main`. Coolify deployments finished successfully: `api`
  `ijyv1foswqe6daeuksosflv9` (15:09 IST), `mcp` `t1gkq7u187fzijyqataxwxln`
  (15:09 IST) and `mcp` `mhtw8bau0qfn4o5bj1z8t0ku` (15:12 IST) for the second
  commit.
- Known limitations or failures: `market_search` results still carry a
  `source_excerpt` (320 characters of the source message) and parsed `raw_text`
  fields that are stranger-written and not yet fenced; that is the next surface
  to cover. Responses are larger because the original is returned beside the
  sanitised body. The check is deliberately narrow: it refuses only what a
  legitimate assistant write never contains, so a prompt-level trick that
  produces an ordinary-looking card inside the right workspace is still not
  detected.
- Next action: fence `source_excerpt` and parsed `raw_text` in market-search
  results, then review whether a broker-visible "this message tried to instruct
  the assistant" signal is wanted.
### Harden MCP and Instinct connection paths (2026-12-16)

- Requested outcome: Implement the remediation order from the PropAI MCP/Instinct audit: enforce real read-only scopes, clarify canonical endpoints, remove the stale raw-MCP property-tool promise, make connection status truthful, and add regression coverage.
- Files/services changed: `routers/external_agent.py`, `routers/integrations_agent.py`, `frontend/src/app/workspace/mcp/page.tsx`, `docs/EXTERNAL_AGENT_API.md`, `docs/EXTERNAL_AGENT_CONTRACT.md`, `tests/test_integrations_agent.py`, `tests/test_external_agent_scopes.py`, and this report. No database schema or production data was changed.
- Behavior: New external-agent and connect-session credentials are read-only by default; write scopes are added only when explicitly requested. The canonical broker MCP URL is now `/mcp`; `/raw-mcp` is documented as raw-evidence-only. The setup browser check uses the public contract endpoint because it has no external-agent credential. Status responses now distinguish configured/key-present from verified client access.
- Verification performed: Independent task-verifier second pass: **PARTIAL**. Scope proof passed; 38 targeted Python tests passed; the Instinct frontend setup test passed; tracked MCP TypeScript build passed; Python compilation and `git diff --check` passed. Frontend production build remains blocked by pre-existing Turbopack sandbox process-binding failure and existing unrelated TypeScript errors. Live MCP OAuth and Instinct approval/token-storage/read verification were not available.
- Deployment/push status: Commit `1bc2bf0f` pushed to `origin/main` after rebasing onto remote commit `9158c27c`. Relevant services after push: `api`, `propai-lab:main-app`, and `mcp`; no redeployment was performed.
- Known limitations or failures: Existing untracked worktree artifacts make a local full MCP test invocation fail, although a tracked-tree MCP build passes. Existing frontend build/type failures remain outside this change. Existing credentials retain their stored scopes; owners should review or revoke keys created under the previous scope bug.
- Next action: Redeploy `api`, `propai-lab:main-app`, and `mcp`, then run a real Instinct approval → token collection → authenticated health/capabilities/read test and a Claude `/mcp` handshake.

### Reduce Supabase compute pressure (2026-12-16)

- Requested outcome: Reduce avoidable Supabase compute and query volume without changing inventory or tenant behavior.
- Files/services changed: `extraction_worker.py`, `extraction_repair_worker.py`, `tenant_boundary_repair_worker.py`, `building_enrichment_worker.py`, `semantic_embedding_worker.py`, `storage/supabase.py`, `deploy/coolify/docker-compose.yml`, and this report. Affected services: `api`, extraction/repair workers, enrichment worker, semantic embedding worker, and `propai-lab:main-app` only indirectly through admin observability.
- Behavior: Idle worker polling now defaults to 30 seconds with minimum guards; extraction concurrency defaults to 8; building enrichment concurrency defaults to 4; semantic embeddings fail closed when the enable flag is absent; expensive Supabase observability snapshots are cached for five minutes per API process.
- Verification performed: Independent task-verifier second pass: **PARTIAL** pending production deployment verification. Focused worker/MCP regression suite: 27 passed, 1 JWT warning; changed Python modules compiled; default extraction poll/concurrency and semantic-disabled behavior were asserted; `git diff --check` passed.
- Deployment/push status: Push and Coolify redeployment are pending at report creation. No database schema or data mutation was made.
- Known limitations or failures: Live Supabase compute/billing metrics were not available through the current connection, so the audit is code/config based. Existing Coolify environment overrides can intentionally supersede these safer defaults.
- Next action: Push the change, redeploy the worker-bearing Coolify project, then confirm deployment commits and inspect Supabase CPU/query metrics after one normal operating window.

- Deployment update: Commit `6b40c2e7` was pushed to `origin/main`. Coolify deployments completed for `api` (`svtirt1lyljyhsvukfzisefg`) and `extraction-worker` (`mws5onck2v57do9gh7mecfna`; Coolify reported an older source SHA in its final record), plus `tenant-boundary-repair-worker` (`86gv1tzqhlhnrdg4s0hig1nm`). `semantic-embedding-worker` (`hdbjebsxv4xkmju7rbfoawmv`) was still `in_progress` at the last check, so the independent verdict remains **PARTIAL** until it finishes and its live environment is confirmed.

### Make PropAI an external-AI data layer (2026-12-16)

- Requested outcome: Keep WhatsApp capture and live source-grounded extraction available, while moving reasoning to external ChatGPT/Claude-style MCP/API consumers and stopping autonomous maintenance inference from consuming compute by default.
- Files/services changed: `extraction_worker.py`, `extraction_repair_worker.py`, `building_enrichment_worker.py`, `deploy/coolify/docker-compose.yml`, `architecture.md`, `tests/test_extraction_worker_lanes.py`, and this report. Affected services: extraction, extraction-repair, building-enrichment, semantic-indexing configuration, and API/MCP consumers through the documented architecture boundary.
- Behavior: Historical extraction draining now defaults off (`live_only=true`, backlog lane `0`); repair inference and building enrichment are explicitly disabled unless enabled by operator environment variables. Raw capture and live extraction remain available. External assistants remain the intended reasoning layer through authenticated REST/MCP data contracts.
- Verification performed: Independent task-verifier second pass: **PARTIAL** pending production deployment. Focused suite: 27 passed, 1 JWT warning; changed Python modules compiled; default live-only/no-backlog/repair-disabled behavior was asserted; `git diff --check` passed.
- Deployment/push status: Pending push and redeployment of the new commit. No database schema or data mutation was made.
- Known limitations or failures: Live extraction still uses the configured extraction provider because typed domain records require normalization; this change prevents unattended historical drain, repair inference, and enrichment rather than removing source-grounded extraction.
- Next action: Push and redeploy the extraction, repair, enrichment, semantic-worker, and API resources; verify each runs commit `6b40c2e7` or the follow-up commit and reports the expected disabled/default configuration in worker heartbeats.

- Deployment update: Commit `d8ac2b33` was pushed. Coolify deployments finished for `api` (`idxelienh5t5uxjidz4cgimh`), `semantic-embedding-worker` (`mac1d1vvncw0a09vacjvdvbt`), `tenant-boundary-repair-worker` (`upbegppzmotclag3rsodfpz3`), and `extraction-worker` (`enkgkwetssyss5qk84p0v7uu`). The extraction resource remains pinned by Coolify to source SHA `adac2588`, but its live production override was corrected from `EXTRACTION_WORKER_LIVE_ONLY=false` to `true`; `EXTRACTION_WORKER_BACKLOG_LANE_SLOTS` was already `0`. Repair and building-enrichment resources were not present in the active Coolify application inventory, so their checked-in defaults are ready for the next resource deployment. The task-verifier verdict remains **PARTIAL** for that infrastructure limitation.
### Stabilize Instinct broker search (2026-12-16)

- Requested outcome: Stop valid wider-window Instinct searches from timing out, ensure added market criteria cannot be bypassed by semantic fallback results, and make bounded result pages explicit to the broker assistant.
- Files/services changed: `apps/mcp/src/data.ts`, `apps/mcp/src/marketSearch.ts`, and this report. No database schema, tenant scope, or production data was changed.
- Behavior: Raw MCP searches now process seven-day windows newest-first instead of launching up to thirteen concurrent scans, cap each window to the requested page plus one row, and stop once a page is filled. Source-backed market scans no longer select the large raw JSON payload and are bounded relative to the requested page. Semantic market fallback now requires requested locality and BHK fields and rejects rows missing a requested transaction type; listing-search responses include an explicit non-exhaustive bounded-page scope.
- Verification performed: `git diff --check` passed. The repository-local task-verifier second pass verdict is **PARTIAL**: the changed paths and paging logic were reviewed, but the MCP build/test command is blocked before these files compile by pre-existing untracked `guestAuth.ts`/`server.client.ts` references to missing `ClientGuest` and `CLIENT_MCP_TOOL_NAMES` exports.
- Deployment/push status: Not yet pushed or deployed. Relevant service after push: `mcp`; no production redeployment was performed.
- Known limitations or failures: No authenticated live Instinct search was available in this session, so the 3-day/30-day latency improvement and criteria behavior remain unverified in production. Raw evidence search still returns source text rather than structured price/area/BHK fields by design; assistants must parse and label those as evidence, not verified inventory.
- Next action: Repair or remove the unrelated untracked MCP client compile errors, run the full MCP test suite, push the two changed files, redeploy `mcp`, then repeat the same 1-day, 3-day, and 30-day Instinct searches with one narrow and one multi-criteria query.

- Deployment update: API deployment `8gz6dwhlqwmymkfkij1undfv` finished successfully on commit `7b6ce8e2`, which is the route used by Instinct. MCP deployment `5w2dxsgodo1sktyx44zi2ltp` also finished, but Coolify pulled commit `2014cf4b` from its configured source; that commit is not descended from `7b6ce8e2` and does not contain these MCP source changes. The MCP deployment is therefore recorded as successful infrastructure activity, not as proof that this fix is live in MCP. No further redeploy was attempted because Instinct uses the API route.
- Live verification update: The broker's 13:14–13:31 IST response captures confirmed that `GET /listings/search` returned structured rows, while `GET /messages/search` returned `search_timeout` for the default 30-day window. The API logs also showed authenticated `/api/external/v1/workspace/attention` traffic, so the external credential was valid. The failure was isolated to raw-message search behavior.

### Add bounded window support to external raw-message search (2026-12-16)

- Requested outcome: Make Instinct's `GET /api/external/v1/messages/search` honor `window_days=7` instead of silently falling back to the 30-day default.
- Files/services changed: `routers/external_agent.py`, `tests/test_external_agent_search.py`, `docs/EXTERNAL_AGENT_API.md`, and this report. No data or schema changed.
- Behavior: `window_days` is now accepted from 1–90, applied to the actual query window, and rejected clearly when combined with `since`/`until`. The response continues to echo the actual window used.
- Verification performed: New/related window tests passed (`3 passed`); `py_compile` and `git diff --check` passed. The broader external-agent test invocation was stopped after an existing slow/failing test; its complete result was not used as a pass claim.
- Deployment/push status: Pending commit and API redeployment.
- Known limitations: This fixes the ignored parameter and should make 7-day calls materially narrower, but a live authenticated raw-message call still needs to be repeated after deployment. The API may still return `search_timeout` for unusually broad terms even inside seven days, correctly rather than as empty results.
- Next action: Push and redeploy `api`, then repeat the same `window_days=7` and default-window calls from Instinct and inspect the response's `window.days`.
- Deployment update: API deployment `timpxzfqvsx8qtwpkhpserl1` finished successfully on commit `7e4017fe`. The route now honors `window_days`; the follow-up change below is pending deployment.

### Make raw-message search safe by default (2026-12-16)

- Requested outcome: Ensure Instinct can call `GET /api/external/v1/messages/search` without timing out when it omits a window parameter.
- Files/services changed: `routers/external_agent.py`, `tests/test_external_agent_search.py`, `docs/EXTERNAL_AGENT_API.md`, and this report. No data or schema changed.
- Behavior: The default raw-message search window is now 7 days, chosen to stay within the measured live search limit. Explicit `window_days=30` or `since`/`until` remains available for deliberate wider searches.
- Verification performed: Window tests passed (`3 passed`); Python compilation and `git diff --check` passed.
- Deployment/push status: Pending commit and API redeployment.
- Known limitations: Explicit broad windows can still return a truthful `search_timeout` when the search term is too common; this is no longer silently treated as an empty result.
- Next action: Push and redeploy API, then retest Instinct with no window, `window_days=7`, and explicit `window_days=30`.

- Deployment update: Commit `144ae554` was pushed to `origin/main`. API deployment `ffh7fbfxu9otuqxqbfeih4hj` finished successfully on that commit. Instinct can now retry without changing its request; the server defaults to the safe 7-day window and returns the actual window in the response.
