package main

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

var httpClient = &http.Client{Timeout: 10 * time.Second}

// dbQueryTimeout bounds every message-path database call. A wedged pooled
// connection must surface as an error, never as a handler goroutine blocked
// forever (the 2026-12-01 silent-stall: inserts froze for ~1h while the
// WhatsApp receivers kept logging).
const dbQueryTimeout = 10 * time.Second

// insertWatchdog detects the silent-stall mode: WhatsApp events keep arriving
// but raw_messages inserts stop completing. It only observes the insert path,
// so quiet periods (no events, no inserts) never alert.
type insertWatchdog struct {
	attempts  atomic.Int64
	successes atomic.Int64
	inFlight  atomic.Int64
	lastStart atomic.Int64 // unix-nano of the most recent insert begin
	lastAlert atomic.Int64 // unix-nano of the last emitted alert
}

var inserts = &insertWatchdog{}

func (w *insertWatchdog) begin() {
	w.attempts.Add(1)
	w.inFlight.Add(1)
	w.lastStart.Store(time.Now().UnixNano())
}

func (w *insertWatchdog) end(ok bool) {
	w.inFlight.Add(-1)
	if ok {
		w.successes.Add(1)
	}
}

// runInsertWatchdog logs a prominent alert when inserts stop completing while
// work is reaching the insert path: either a call has been in flight for over
// 3 minutes (blocked pool) or every attempt in a window failed. Rate-limited
// to one alert per 10 minutes.
func (w *insertWatchdog) run(stop <-chan struct{}) {
	ticker := time.NewTicker(60 * time.Second)
	defer ticker.Stop()
	prevAttempts, prevSuccesses := int64(0), int64(0)
	for {
		select {
		case <-stop:
			return
		case <-ticker.C:
		}
		if last := w.lastAlert.Load(); last != 0 && time.Since(time.Unix(0, last)) < 10*time.Minute {
			prevAttempts, prevSuccesses = w.attempts.Load(), w.successes.Load()
			continue
		}
		inFlight := w.inFlight.Load()
		attempts, successes := w.attempts.Load(), w.successes.Load()
		blocked := inFlight > 0 && time.Since(time.Unix(0, w.lastStart.Load())) > 3*time.Minute
		allFailing := attempts > prevAttempts && successes == prevSuccesses
		if blocked || allFailing {
			reason := "all recent attempts failed"
			if blocked {
				reason = "an insert has been blocked for over 3 minutes"
			}
			log.Printf("[watchdog] ALERT raw_messages inserts appear stalled: %s (in_flight=%d attempts_delta=%d successes_delta=%d) - suspect wedged database pool; restart the ingestor to recover",
				reason, inFlight, attempts-prevAttempts, successes-prevSuccesses)
			w.lastAlert.Store(time.Now().UnixNano())
		}
		prevAttempts, prevSuccesses = attempts, successes
	}
}

// tenantCache maps broker_id → organization_id (resolved once per session).
type tenantCache struct {
	mu    sync.RWMutex
	cache map[string]string
}

var tenants = &tenantCache{cache: make(map[string]string)}
var lidPhoneCache sync.Map

func (tc *tenantCache) get(brokerID string) (string, bool) {
	tc.mu.RLock()
	defer tc.mu.RUnlock()
	id, ok := tc.cache[brokerID]
	return id, ok
}

func (tc *tenantCache) set(brokerID, tenantID string) {
	tc.mu.Lock()
	defer tc.mu.Unlock()
	tc.cache[brokerID] = tenantID
}

// resolveTenantID queries org_whatsapp_connections for the organization_id
// associated with a broker_id.  Result is cached after first lookup.
func resolveTenantID(db *sql.DB, brokerID string) (string, error) {
	if tid, ok := tenants.get(brokerID); ok {
		return tid, nil
	}
	var orgID string
	tenantCtx, tenantCancel := context.WithTimeout(context.Background(), dbQueryTimeout)
	defer tenantCancel()
	err := db.QueryRowContext(tenantCtx,
		`SELECT organization_id FROM public.org_whatsapp_connections WHERE broker_id = $1 LIMIT 1`,
		brokerID).Scan(&orgID)
	if err != nil {
		return "", fmt.Errorf("tenant lookup for broker %s: %w", brokerID, err)
	}
	tenants.set(brokerID, orgID)
	return orgID, nil
}

// resolveLIDPhone bridges WhatsApp's hidden-user JID to the phone number
// captured by WhatsMeow. The webhook payload keeps the original @lid JID, but
// whatsmeow_lid_map stores the lid without its suffix.
func resolveLIDPhone(db *sql.DB, senderJID string) string {
	lid := strings.TrimSpace(senderJID)
	if !strings.HasSuffix(lid, "@lid") {
		return ""
	}
	lid = strings.TrimSuffix(lid, "@lid")
	if lid == "" {
		return ""
	}
	if cached, ok := lidPhoneCache.Load(lid); ok {
		return cached.(string)
	}
	var pn string
	lidCtx, lidCancel := context.WithTimeout(context.Background(), dbQueryTimeout)
	defer lidCancel()
	if err := db.QueryRowContext(lidCtx,
		`SELECT pn FROM public.whatsmeow_lid_map WHERE lid = $1 LIMIT 1`, lid,
	).Scan(&pn); err != nil {
		return ""
	}
	pn = strings.TrimSpace(pn)
	if pn == "" {
		return ""
	}
	if !strings.Contains(pn, "@") {
		pn += "@s.whatsapp.net"
	}
	lidPhoneCache.Store(lid, pn)
	return pn
}

// groupCaptureCache caches the per broker+group capture-permission lookup so
// busy groups do not hit Postgres for every message.
type captureDecision struct {
	allowed bool
	expires time.Time
}

var groupCaptureCache sync.Map

const (
	// Allow entries expire quickly so a deselect/revoke stops capture within
	// seconds, not minutes. Deny entries last a little longer to absorb
	// message bursts in groups the broker never selected.
	groupCaptureAllowTTL = 15 * time.Second
	groupCaptureDenyTTL  = 30 * time.Second
)

// defaultCaptureConsentVersion is the capture-consent wording version a
// completed selection receipt must carry before any group message is
// persisted. The API records it on the receipt only when the confirming
// client explicitly acknowledged the current wording, so a confirmation
// submitted by an older client that never showed the wording (version NULL)
// saves the selection but is not capture consent. PROPAI_CAPTURE_CONSENT_VERSION
// overrides the version for a future wording change; an explicitly empty
// override is ignored (the default still applies), and a receipt carrying
// no version never passes.
const defaultCaptureConsentVersion = "broker-group-capture-v1"

var consentVersionOnce sync.Once
var consentVersion string

func captureConsentVersion() string {
	consentVersionOnce.Do(func() {
		consentVersion = strings.TrimSpace(os.Getenv("PROPAI_CAPTURE_CONSENT_VERSION"))
		if consentVersion == "" {
			consentVersion = defaultCaptureConsentVersion
		}
	})
	return consentVersion
}

// groupCaptureAllowed reports whether the broker may capture this group.
// Both must hold:
//  1. a current, completed selection confirmation (receipt with a non-blanked
//     state_fingerprint) carrying the current capture-consent version - that
//     version is recorded only when the broker's one-tap Allow acknowledged
//     the capture-consent wording; and
//  2. an active, non-opted-out selection row for this specific group.
//
// The receipt's state_fingerprint is blanked by database triggers whenever
// the selection, connection, device or allowlist changes, so a non-blank
// receipt always matches the current saved state; the API revokes consent by
// blanking it and the version (the row is kept as the audit record).
// opted_out uses COALESCE to match the API's None-is-false semantics.
// Extraction and sharing keep their own separate permissions and are not
// consulted. The check fails closed: lookup error or missing rows mean the
// message is not persisted.
func (sm *SessionManager) groupCaptureAllowed(brokerID, groupJID string) bool {
	version := captureConsentVersion()
	if version == "" {
		return false
	}
	key := brokerID + "|" + groupJID
	if cached, ok := groupCaptureCache.Load(key); ok {
		if decision, ok := cached.(captureDecision); ok && time.Now().Before(decision.expires) {
			return decision.allowed
		}
		groupCaptureCache.Delete(key)
	}
	allowed := false
	if sm.db != nil {
		var exists bool
		captureCtx, captureCancel := context.WithTimeout(context.Background(), dbQueryTimeout)
		defer captureCancel()
		err := sm.db.QueryRowContext(captureCtx, `
			SELECT EXISTS(
				SELECT 1
				FROM public.organization_group_connections ogc
				JOIN public.org_whatsapp_connections owc
				  ON owc.id = ogc.whatsapp_connection_id
				WHERE owc.broker_id = $1
				  AND ogc.group_jid = $2
				  AND ogc.is_active
				  AND NOT COALESCE(ogc.opted_out, false)
			) AND EXISTS(
				SELECT 1
				FROM public.whatsapp_group_selection_receipts r
				JOIN public.org_whatsapp_connections rowc
				  ON rowc.id = r.whatsapp_connection_id
				WHERE rowc.broker_id = $1
				  AND r.state_fingerprint <> ''
				  AND r.capture_consent_version = $3
			)`, brokerID, groupJID, version).Scan(&exists)
		if err != nil {
			log.Printf("[broker %s] group capture permission check failed for %s: %v (failing closed)", brokerID, groupJID, err)
		} else {
			allowed = exists
			if !allowed {
				log.Printf("[broker %s] capture skipped: no current capture consent or group %s not selected", brokerID, groupJID)
			}
		}
	}
	ttl := groupCaptureDenyTTL
	if allowed {
		ttl = groupCaptureAllowTTL
	}
	groupCaptureCache.Store(key, captureDecision{allowed: allowed, expires: time.Now().Add(ttl)})
	return allowed
}

// insertRawMessage writes a WhatsApp message directly into raw_messages.
// The extraction worker polls raw_messages WHERE processed=false and handles
// the full extraction pipeline.
//
// Returns the row ID and whether the message already existed.
func (sm *SessionManager) insertRawMessage(brokerID string, payload map[string]interface{}) (int64, bool, error) {
	tenantID, err := resolveTenantID(sm.db, brokerID)
	if err != nil || strings.TrimSpace(tenantID) == "" {
		return 0, false, fmt.Errorf("tenant resolution failed for broker %s: %w", brokerID, err)
	}

	data, _ := payload["data"].(map[string]interface{})
	if data == nil {
		data = payload
	}

	key, _ := data["key"].(map[string]interface{})
	senderData, _ := data["sender"].(map[string]interface{})
	msg := messagePayloadMap(data["message"])

	groupJID := ""
	if v, ok := key["remoteJid"].(string); ok {
		groupJID = v
	}
	if groupJID == "" {
		if v, ok := data["from"].(string); ok {
			groupJID = v
		}
	}
	isGroup := strings.HasSuffix(groupJID, "@g.us")
	dmPhone := ""
	if isGroup {
		// Selection-before-capture: persist only groups the broker explicitly
		// selected. Covers both live messages and history sync because every
		// persistence path flows through this function.
		if !sm.groupCaptureAllowed(brokerID, groupJID) {
			return 0, false, nil
		}
	} else {
		// Opt-in broker DM capture. Broadcast lists arrive as ordinary DMs
		// (there is no protocol broadcast marker), so capture is allowed only
		// for senders the owner explicitly designated, and only incoming
		// messages: the owner's own replies are never captured.
		if !strings.HasSuffix(groupJID, "@s.whatsapp.net") && !strings.HasSuffix(groupJID, "@lid") {
			return 0, false, fmt.Errorf("direct-message ingestion disabled")
		}
		if fromMe, _ := key["fromMe"].(bool); fromMe {
			return 0, false, nil
		}
		dmPhone = normalizeDMPhone(groupJID)
		if strings.HasSuffix(groupJID, "@lid") {
			dmPhone = normalizeDMPhone(resolveLIDPhone(sm.db, groupJID))
		}
		if dmPhone == "" || !sm.brokerDMCaptureAllowed(brokerID, dmPhone) {
			return 0, false, nil
		}
	}

	senderJID := ""
	if v, ok := key["participant"].(string); ok && v != "" {
		senderJID = v
	} else if v, ok := senderData["id"].(string); ok {
		senderJID = v
	}

	senderName := ""
	if v, ok := senderData["name"].(string); ok {
		senderName = v
	}
	if senderName == "" {
		if v, ok := data["pushName"].(string); ok {
			senderName = v
		}
	}

	senderPhone := ""
	if v, ok := senderData["phone"].(string); ok {
		senderPhone = v
	}
	if senderJID == "" && !isGroup {
		senderJID = groupJID
	}
	if senderPhone == "" {
		senderPhone = resolveLIDPhone(sm.db, senderJID)
	}
	if senderPhone == "" && !isGroup {
		senderPhone = dmPhone
	}

	msgText := extractMessageText(msg)
	// Content gate for designated-sender DMs: only messages that look like
	// property listings are persisted; personal chatter from the same sender
	// is dropped here, before storage.
	if !isGroup && !looksLikePropertyListing(msgText) {
		return 0, false, nil
	}
	msgType := extractMessageType(nil)
	if mt, ok := data["message_type"].(string); ok && mt != "" {
		msgType = mt
	}

	groupName := ""
	if isGroup {
		groupName = groupJID
	}

	var ts interface{} = time.Now().UTC().Format(time.RFC3339)
	if mt, ok := data["messageTimestamp"]; ok {
		// WhatsApp messageTimestamp is Unix seconds - convert to RFC3339 time string
		switch v := mt.(type) {
		case float64:
			ts = time.Unix(int64(v), 0).UTC().Format(time.RFC3339)
		case json.Number:
			if i, err := v.Int64(); err == nil {
				ts = time.Unix(i, 0).UTC().Format(time.RFC3339)
			}
		case int64:
			ts = time.Unix(v, 0).UTC().Format(time.RFC3339)
		case int:
			ts = time.Unix(int64(v), 0).UTC().Format(time.RFC3339)
		case string:
			if t, err := time.Parse(time.RFC3339, v); err == nil {
				ts = t.UTC().Format(time.RFC3339)
			}
		}
	}

	mediaCaption := extractMediaCaption(msg)
	mediaExpiresAt := ""
	if mediaMap := mediaPayloadMap(data["media"]); mediaMap != nil {
		if sp, ok := mediaMap["storage_path"].(string); ok && strings.TrimSpace(sp) != "" {
			// Transient media: the stored object is deleted on text write-back
			// or by the hourly retention sweeper once this expires.
			mediaExpiresAt = time.Now().UTC().Add(72 * time.Hour).Format(time.RFC3339)
		}
	}

	rawPayload, _ := json.Marshal(payload)
	attachments := buildAttachments(msg, data)
	replyCtx := buildReplyContext(msg)
	messageUID := fmt.Sprintf("%s:%s:%s", brokerID, groupJID, key["id"])
	// Live messages are inserted unprocessed so the extraction worker owns the
	// async parse and can report truthful attempt/progress state. History sync
	// is retained as source evidence/conversation history, but is not a parsing
	// input; mark it processed and suppressed at ingestion so reconnects cannot
	// flood the extraction queue.
	isHistorySync := strings.EqualFold(strings.TrimSpace(fmt.Sprint(data["source"])), "history_sync")
	processed := isHistorySync
	extractionSuppressed := isHistorySync
	if !isGroup {
		// Captured DMs are search-only evidence: they never enter the
		// extraction pipeline, so they are marked processed/suppressed at
		// ingestion like history-sync rows.
		processed = true
		extractionSuppressed = true
	}
	pipelineVersion := "go-ingestor"
	if isHistorySync {
		pipelineVersion = "history-sync-suppressed"
	}

	eventID := fmt.Sprintf("%s:%s", brokerID, key["id"])

	var mediaCaptionParam interface{}
	if mediaCaption != "" {
		mediaCaptionParam = mediaCaption
	}
	var mediaExpiresParam interface{}
	if mediaExpiresAt != "" {
		mediaExpiresParam = mediaExpiresAt
	}

	inserts.begin()
	var rawID int64
	insertCtx, insertCancel := context.WithTimeout(context.Background(), dbQueryTimeout)
	defer insertCancel()
	err = sm.db.QueryRowContext(insertCtx, `
			INSERT INTO public.raw_messages (
				tenant_id, group_name, sender, sender_jid, sender_phone,
				message, message_type, is_group, timestamp, source,
				raw_payload, message_uid, event_id, attachments, reply_context,
				processed, extraction_suppressed, pipeline_version, synced_at,
				media_caption, media_expires_at
			) VALUES (
				$1, $2, $3, $4, $5,
				$6, $7, $8, $9, 'WHATSAPP',
				$10::jsonb, $11, $12, $13::jsonb, $14::jsonb,
				$15, $16, $17, NOW(),
				$18, $19
			)
			ON CONFLICT (tenant_id, message_uid) WHERE source = 'WHATSAPP' DO NOTHING
			RETURNING id`,
		tenantID, groupName, senderName, senderJID, senderPhone,
		msgText, msgType, isGroup, ts,
		jsonDocument(rawPayload, "{}"), messageUID, eventID,
		jsonDocument(attachments, "[]"), jsonDocument(replyCtx, "{}"),
		processed, extractionSuppressed, pipelineVersion,
		mediaCaptionParam, mediaExpiresParam,
	).Scan(&rawID)
	if err != nil {
		// ON CONFLICT DO NOTHING + RETURNING id yields no rows for duplicates.
		// Fall back to a SELECT so we return the existing row's ID instead of
		// treating the duplicate as a hard failure.
		if err == sql.ErrNoRows {
			dupCtx, dupCancel := context.WithTimeout(context.Background(), dbQueryTimeout)
			defer dupCancel()
			_ = sm.db.QueryRowContext(dupCtx,
				`SELECT id FROM public.raw_messages WHERE tenant_id = $1 AND message_uid = $2 AND source = 'WHATSAPP'`, tenantID, messageUID,
			).Scan(&rawID)
			if rawID > 0 {
				inserts.end(true)
				return rawID, true, nil
			}
		}
		inserts.end(false)
		return 0, false, fmt.Errorf("raw_messages insert: %w", err)
	}
	inserts.end(true)
	return rawID, false, nil
}

// mediaPayloadMap normalizes a captured media payload: the live path carries
// the in-memory *inboundMedia (payloadData is built and consumed in the same
// process), while decoded paths (history sync, webhook replays, tests) carry
// a map. A bare type assertion to map silently dropped storage_path and the
// 72h TTL on every live capture, orphaning the uploaded object.
func mediaPayloadMap(v interface{}) map[string]interface{} {
	switch m := v.(type) {
	case map[string]interface{}:
		return m
	case *inboundMedia:
		if m == nil {
			return nil
		}
		return map[string]interface{}{
			"kind":         m.Kind,
			"mime_type":    m.MIMEType,
			"file_name":    m.FileName,
			"file_length":  m.FileLength,
			"storage_path": m.StoragePath,
			"deferred":     m.Deferred,
			"error":        m.Error,
		}
	}
	return nil
}

// jsonDocument converts JSON bytes to text before binding them to a jsonb
// placeholder. database/sql treats []byte as binary data; through Supabase's
// transaction pooler that becomes a bytea literal (\\x...), not JSON. Passing
// JSON text preserves the document for PostgreSQL's explicit ::jsonb casts.
func jsonDocument(value []byte, fallback string) string {
	if len(value) == 0 || !json.Valid(value) {
		return fallback
	}
	return string(value)
}

// fireWebhook delivers a non-message event directly to the API via HTTP POST.
// No outbox, no retry — these events are low-volume and informational.
func fireWebhook(payload map[string]interface{}) {
	fireWebhookResult(payload, 10*time.Second)
}

// fireWebhookResult is fireWebhook with a caller-chosen timeout that reports
// whether the API accepted the event (2xx), so callers that must not silently
// lose a delivery (the group directory) can retry.
func fireWebhookResult(payload map[string]interface{}, timeout time.Duration) (ok bool, size int, took time.Duration) {
	started := time.Now()
	encoded, err := json.Marshal(payload)
	if err != nil {
		return false, 0, 0
	}
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, webhookURL, bytes.NewReader(encoded))
	if err != nil {
		return false, len(encoded), 0
	}
	req.Header.Set("Content-Type", "application/json")
	if token := strings.TrimSpace(os.Getenv("PROPAI_INTERNAL_TOKEN")); token != "" {
		req.Header.Set("X-PropAI-Internal-Token", token)
	} else if token := strings.TrimSpace(os.Getenv("SUPABASE_SERVICE_KEY")); token != "" {
		req.Header.Set("X-PropAI-Internal-Token", token)
	}
	resp, err := httpClient.Do(req)
	if err != nil {
		log.Printf("webhook POST failed: %v", err)
		return false, len(encoded), time.Since(started)
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 300 {
		body, _ := io.ReadAll(io.LimitReader(resp.Body, 512))
		log.Printf("webhook returned %d: %s", resp.StatusCode, string(body))
		return false, len(encoded), time.Since(started)
	}
	return true, len(encoded), time.Since(started)
}

// triggerExtraction POSTs to /trigger-extraction so the Python API immediately
// schedules extraction for the given raw_message.  This is async and
// non-blocking — the message is already persisted; failure here just means
// extraction waits for the polling worker.
func triggerExtraction(rawID int64, tenantID string) {
	if rawID <= 0 {
		return
	}
	payload := map[string]interface{}{
		"raw_id": rawID,
	}
	if tenantID != "" {
		payload["tenant_id"] = tenantID
	}
	encoded, err := json.Marshal(payload)
	if err != nil {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	url := extractionTriggerURL
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, url, bytes.NewReader(encoded))
	if err != nil {
		return
	}
	req.Header.Set("Content-Type", "application/json")
	if token := strings.TrimSpace(os.Getenv("PROPAI_INTERNAL_TOKEN")); token != "" {
		req.Header.Set("X-PropAI-Internal-Token", token)
	} else if token := strings.TrimSpace(os.Getenv("SUPABASE_SERVICE_KEY")); token != "" {
		req.Header.Set("X-PropAI-Internal-Token", token)
	}
	resp, err := httpClient.Do(req)
	if err != nil {
		log.Printf("[trigger-extraction] POST failed for raw_id=%d: %v", rawID, err)
		return
	}
	if resp.StatusCode >= 300 {
		body, _ := io.ReadAll(io.LimitReader(resp.Body, 512))
		log.Printf("[trigger-extraction] returned %d for raw_id=%d: %s", resp.StatusCode, rawID, string(body))
	}
	resp.Body.Close()
}

// marshalMessage returns json.RawMessage. Decode that value before extracting
// the body; a direct map assertion silently failed and stored blank text for
// otherwise valid WhatsApp messages.
func messagePayloadMap(value interface{}) map[string]interface{} {
	switch typed := value.(type) {
	case map[string]interface{}:
		return typed
	case json.RawMessage:
		var decoded map[string]interface{}
		if json.Unmarshal(typed, &decoded) == nil {
			return decoded
		}
	case []byte:
		var decoded map[string]interface{}
		if json.Unmarshal(typed, &decoded) == nil {
			return decoded
		}
	case string:
		var decoded map[string]interface{}
		if json.Unmarshal([]byte(typed), &decoded) == nil {
			return decoded
		}
	}
	return nil
}

func extractMessageText(msg map[string]interface{}) string {
	if msg == nil {
		return ""
	}
	if protocol, ok := msg["protocolMessage"].(map[string]interface{}); ok {
		if kind, ok := protocol["type"].(string); ok && strings.EqualFold(kind, "REVOKE") {
			return "Message recalled"
		}
		// Protobuf JSON may encode enum values numerically. The WhatsApp
		// REVOKE enum is 0 in the current whatsmeow schema; the presence of a
		// revoke key is still stronger evidence than a text command.
		if _, ok := protocol["key"]; ok {
			if _, hasEdited := protocol["editedMessage"]; !hasEdited {
				return "Message recalled"
			}
		}
	}
	if v, ok := msg["conversation"].(string); ok && strings.TrimSpace(v) != "" {
		return strings.TrimSpace(v)
	}
	if ext, ok := msg["extendedTextMessage"].(map[string]interface{}); ok {
		if v, ok := ext["text"].(string); ok && strings.TrimSpace(v) != "" {
			return strings.TrimSpace(v)
		}
	}
	for _, kind := range []string{"imageMessage", "videoMessage", "audioMessage", "documentMessage"} {
		if sub, ok := msg[kind].(map[string]interface{}); ok {
			if cap, ok := sub["caption"].(string); ok && cap != "" {
				return cap
			}
		}
	}
	if _, ok := msg["imageMessage"]; ok {
		return "[Image]"
	}
	if _, ok := msg["videoMessage"]; ok {
		return "[Video]"
	}
	if _, ok := msg["audioMessage"]; ok {
		return "[Voice message]"
	}
	if _, ok := msg["documentMessage"]; ok {
		return "[Document]"
	}
	if _, ok := msg["stickerMessage"]; ok {
		return "[Sticker]"
	}
	return ""
}

// extractMediaCaption returns the caption carried by an image or document
// message. Captions stay in the message text as well (extraction input is
// unchanged); this copy lets the external contract present the poster's
// caption separately from text an agent later derives from the stored media.
func extractMediaCaption(msg map[string]interface{}) string {
	for _, kind := range []string{"imageMessage", "documentMessage"} {
		if sub, ok := msg[kind].(map[string]interface{}); ok {
			if caption, ok := sub["caption"].(string); ok && strings.TrimSpace(caption) != "" {
				return strings.TrimSpace(caption)
			}
		}
	}
	return ""
}

func buildAttachments(msg map[string]interface{}, data map[string]interface{}) json.RawMessage {
	if msg == nil {
		return json.RawMessage("[]")
	}
	media := mediaPayloadMap(data["media"])
	attachments := map[string]interface{}{
		"image":    msg["imageMessage"] != nil,
		"video":    msg["videoMessage"] != nil,
		"audio":    msg["audioMessage"] != nil,
		"document": msg["documentMessage"] != nil,
		"sticker":  msg["stickerMessage"] != nil,
	}
	for _, kind := range []string{"image", "video", "audio", "document", "sticker"} {
		if sub, ok := msg[kind+"Message"].(map[string]interface{}); ok {
			if mime, ok := sub["mimetype"].(string); ok {
				attachments["mime_type"] = mime
			}
			if fn, ok := sub["fileName"].(string); ok {
				attachments["file_name"] = fn
			}
		}
	}
	if media != nil {
		if v, ok := media["storage_path"].(string); ok {
			attachments["storage_path"] = v
		}
		if v, ok := media["file_length"]; ok {
			attachments["file_length"] = v
		}
		if v, ok := media["error"].(string); ok {
			attachments["capture_error"] = v
		}
	}
	b, _ := json.Marshal([]interface{}{attachments})
	return b
}

func buildReplyContext(msg map[string]interface{}) json.RawMessage {
	if msg == nil {
		return json.RawMessage("{}")
	}
	if ext, ok := msg["extendedTextMessage"].(map[string]interface{}); ok {
		if ci, ok := ext["contextInfo"].(map[string]interface{}); ok {
			b, _ := json.Marshal(ci)
			return b
		}
	}
	for _, kind := range []string{"imageMessage", "videoMessage"} {
		if sub, ok := msg[kind].(map[string]interface{}); ok {
			if ci, ok := sub["contextInfo"].(map[string]interface{}); ok {
				b, _ := json.Marshal(ci)
				return b
			}
		}
	}
	return json.RawMessage("{}")
}
