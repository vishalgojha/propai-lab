// Package main: supervised, single-shot WhatsApp pairing-proof runner.
// This file has no WhatsApp dependency so the lifecycle can be unit tested
// with a fake client. The real client lives in live.go (build tag "live").
package main

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"sync"
	"time"
)

// Event kinds a Client delivers.
const (
	EvReady     = "ready"     // socket up, a pairing request may be made
	EvPaired    = "paired"    // phone accepted the code, device registered
	EvReconnect = "reconnect" // library asks for a manual re-login after pairing
	EvConnected = "connected" // logged-in connection is up
	EvPairError = "pair_error"
)

// Client is the minimal surface the runner needs.
type Client interface {
	Connect() error
	RequestCode(ctx context.Context) (string, error) // called at most once
	Logout(ctx context.Context) error                // server-side unlink, nil only if the server accepted it
	Disconnect()
	IsConnected() bool
	Events() <-chan string
}

// Status is the live, secret-free state. It is written to a file and served over HTTP.
type Status struct {
	mu   sync.Mutex
	path string
	S    State `json:"-"`
	Out  struct {
		State        string `json:"state"`
		Detail       string `json:"detail,omitempty"`
		CodeReady    bool   `json:"code_ready"`
		Code         string `json:"code,omitempty"` // fixed test code, not a secret
		RequestCount int    `json:"request_count"`
		Paired       bool   `json:"paired"`
		Unlink       string `json:"unlink"` // "", "confirmed", "failed", "not_needed"
		Cleanup      string `json:"cleanup"`
		UpdatedAt    string `json:"updated_at"`
		ExpiresAt    string `json:"code_expires_at,omitempty"`
	}
}

type State string

func NewStatus(path string) *Status {
	s := &Status{path: path}
	s.Set("starting", "")
	return s
}

func (s *Status) Set(state, detail string) {
	s.update(func() { s.Out.State, s.Out.Detail = state, detail })
}

func (s *Status) update(f func()) {
	s.mu.Lock()
	defer s.mu.Unlock()
	f()
	s.Out.UpdatedAt = time.Now().UTC().Format(time.RFC3339)
	if s.path != "" {
		b, _ := json.MarshalIndent(&s.Out, "", " ")
		tmp := s.path + ".tmp"
		if os.WriteFile(tmp, b, 0o600) == nil {
			_ = os.Rename(tmp, s.path)
		}
	}
}

func (s *Status) JSON() []byte {
	s.mu.Lock()
	defer s.mu.Unlock()
	b, _ := json.Marshal(&s.Out)
	return b
}

func (s *Status) Snapshot() (state string, paired bool, unlink string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.Out.State, s.Out.Paired, s.Out.Unlink
}

// Options bound every wait. Zero values get safe defaults.
type Options struct {
	ReadyTimeout  time.Duration // wait for EvReady
	CodeWindow    time.Duration // how long the owner has after code_ready
	UnlinkTimeout time.Duration // bound for each Logout attempt
	Cleanup       func() (leftovers int)
	Now           func() time.Time
}

func (o *Options) defaults() {
	if o.ReadyTimeout == 0 {
		o.ReadyTimeout = 20 * time.Second
	}
	if o.CodeWindow == 0 {
		o.CodeWindow = 150 * time.Second
	}
	if o.UnlinkTimeout == 0 {
		o.UnlinkTimeout = 15 * time.Second
	}
	if o.Now == nil {
		o.Now = time.Now
	}
	if o.Cleanup == nil {
		o.Cleanup = func() int { return 0 }
	}
}

// Run executes exactly one pairing attempt. It never retries a code request.
// Whatever happens, it attempts a bounded unlink if paired, disconnects, then cleans up.
func Run(ctx context.Context, c Client, st *Status, o Options) (final string) {
	o.defaults()
	paired := false
	logoutDone := false
	defer func() {
		// Safety net: paired but not unlinked yet (cancel, panic path, timeout) => bounded unlink first.
		if paired && !logoutDone {
			tryUnlink(c, st, o)
		}
		c.Disconnect()
		left := o.Cleanup()
		st.update(func() {
			if left == 0 {
				st.Out.Cleanup = "done, 0 leftover files"
			} else {
				st.Out.Cleanup = "INCOMPLETE, leftovers present"
			}
			if !st.Out.Paired {
				st.Out.Unlink = "not_needed"
			}
		})
		_, _, ul := st.Snapshot()
		if paired && ul != "confirmed" {
			st.Set("unlink_failed", "UNLINK NOT CONFIRMED: owner must remove the test device in WhatsApp > Linked devices")
			final = "unlink_failed"
		}
	}()

	st.Set("connecting", "")
	if err := c.Connect(); err != nil {
		st.Set("error", "connect failed: "+err.Error())
		return "error"
	}
	ev := c.Events()
	readyT := time.NewTimer(o.ReadyTimeout)
	defer readyT.Stop()
	for ready := false; !ready; {
		select {
		case e := <-ev:
			if e == EvReady {
				ready = true
			}
		case <-readyT.C:
			st.Set("error", "socket not ready in time")
			return "error"
		case <-ctx.Done():
			st.Set("cancelled", "before request")
			return "cancelled"
		}
	}

	st.Set("requesting", "")
	st.update(func() { st.Out.RequestCount++ })
	code, err := c.RequestCode(ctx)
	if err != nil {
		// No retry, ever.
		st.Set("error", "code request failed (not retried): "+err.Error())
		return "error"
	}
	deadline := o.Now().Add(o.CodeWindow)
	st.update(func() {
		st.Out.State, st.Out.Detail = "code_ready", "request created; owner may enter the code now"
		st.Out.CodeReady, st.Out.Code = true, code
		st.Out.ExpiresAt = deadline.UTC().Format(time.RFC3339)
	})

	timer := time.NewTimer(o.CodeWindow)
	defer timer.Stop()
	for {
		select {
		case e := <-ev:
			switch e {
			case EvPaired:
				paired = true
				st.update(func() { st.Out.Paired, st.Out.State, st.Out.Detail = true, "paired", "unlinking" })
				// A paired device must be unlinked even if no further event arrives.
				timer.Reset(o.UnlinkTimeout * 2)
			case EvReconnect:
				if paired {
					if err := c.Connect(); err != nil {
						st.Set("paired", "reconnect failed: "+err.Error())
						return ""
					}
				}
			case EvConnected:
				if paired && !logoutDone {
					logoutDone = true
					return unlinkResult(c, st, o)
				}
			case EvPairError:
				st.Set("error", "pair error from WhatsApp")
				return "error"
			}
		case <-timer.C:
			if paired {
				logoutDone = true
				return unlinkResult(c, st, o)
			}
			st.Set("timeout", "code window ended without pairing")
			return "timeout"
		case <-ctx.Done():
			// An EvPaired may be queued behind the cancellation: drain before deciding.
			for drained := false; !drained; {
				select {
				case e := <-ev:
					if e == EvPaired {
						paired = true
						st.update(func() { st.Out.Paired = true })
					}
				default:
					drained = true
				}
			}
			if paired {
				logoutDone = true
				return unlinkResult(c, st, o)
			}
			st.Set("cancelled", "before pairing")
			return "cancelled"
		}
	}
}

func unlinkResult(c Client, st *Status, o Options) string {
	if tryUnlink(c, st, o) {
		st.Set("unlinked", "server accepted remove-device; local keys will be deleted")
		return "unlinked"
	}
	st.Set("unlink_failed", "UNLINK NOT CONFIRMED: owner must remove the test device in WhatsApp > Linked devices")
	return "unlink_failed"
}

// tryUnlink makes one bounded Logout attempt on a fresh context (not the cancelled one).
func tryUnlink(c Client, st *Status, o Options) bool {
	st.Set("unlinking", "")
	if !c.IsConnected() {
		_ = c.Connect()
	}
	lctx, cancel := context.WithTimeout(context.Background(), o.UnlinkTimeout)
	defer cancel()
	err := c.Logout(lctx)
	st.update(func() {
		if err == nil {
			st.Out.Unlink = "confirmed"
		} else {
			st.Out.Unlink = "failed"
			st.Out.Detail = "logout error: " + err.Error()
		}
	})
	return err == nil
}

// RemoveStore deletes a sqlite store and its sidecars, returning how many remain.
func RemoveStore(path string) int {
	for _, suf := range []string{"", "-wal", "-shm", "-journal"} {
		_ = os.Remove(path + suf)
	}
	n := 0
	m, _ := filepath.Glob(path + "*")
	n += len(m)
	return n
}
