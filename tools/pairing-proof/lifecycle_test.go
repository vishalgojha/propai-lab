package main

import (
	"context"
	"errors"
	"testing"
	"time"
)

type fake struct {
	ev          chan string
	connected   bool
	connectErr  error
	requestErr  error
	logoutErr   error
	requests    int
	logouts     int
	connects    int
	disconnects int
	onRequest   func(f *fake) // simulate phone behaviour after the request
	order       *[]string
}

func newFake() *fake { return &fake{ev: make(chan string, 16)} }
func (f *fake) rec(s string) {
	if f.order != nil {
		*f.order = append(*f.order, s)
	}
}
func (f *fake) Connect() error {
	f.connects++
	f.connected = true
	if f.connects == 1 {
		f.ev <- EvReady
	}
	return f.connectErr
}
func (f *fake) RequestCode(ctx context.Context) (string, error) {
	f.requests++
	if f.requestErr != nil {
		return "", f.requestErr
	}
	if f.onRequest != nil {
		f.onRequest(f)
	}
	return "PROP-LIVE", nil
}
func (f *fake) Logout(ctx context.Context) error { f.logouts++; f.rec("logout"); return f.logoutErr }
func (f *fake) Disconnect()                      { f.disconnects++; f.connected = false; f.rec("disconnect") }
func (f *fake) IsConnected() bool                { return f.connected }
func (f *fake) Events() <-chan string            { return f.ev }

func opts(order *[]string, left int) Options {
	return Options{
		ReadyTimeout: time.Second, CodeWindow: 150 * time.Millisecond, UnlinkTimeout: time.Second,
		Cleanup: func() int {
			if order != nil {
				*order = append(*order, "cleanup")
			}
			return left
		},
	}
}

func TestSuccessfulPairingUnlinksBeforeCleanup(t *testing.T) {
	var order []string
	f := newFake()
	f.order = &order
	f.onRequest = func(f *fake) { f.ev <- EvPaired; f.ev <- EvReconnect; f.ev <- EvConnected }
	st := NewStatus("")
	if r := Run(context.Background(), f, st, opts(&order, 0)); r != "unlinked" {
		t.Fatalf("result %s", r)
	}
	_, paired, ul := st.Snapshot()
	if !paired || ul != "confirmed" || f.logouts != 1 || f.requests != 1 {
		t.Fatalf("paired=%v unlink=%s logouts=%d requests=%d", paired, ul, f.logouts, f.requests)
	}
	if want := []string{"logout", "disconnect", "cleanup"}; len(order) != 3 || order[0] != want[0] || order[1] != want[1] || order[2] != want[2] {
		t.Fatalf("order %v", order)
	}
}

func TestRequestFailureIsNotRetried(t *testing.T) {
	f := newFake()
	f.requestErr = errors.New("rate-overlimit")
	st := NewStatus("")
	if r := Run(context.Background(), f, st, opts(nil, 0)); r != "error" || f.requests != 1 || f.logouts != 0 {
		t.Fatalf("r=%s requests=%d logouts=%d", r, f.requests, f.logouts)
	}
	if s, _, ul := st.Snapshot(); s != "error" || ul != "not_needed" {
		t.Fatalf("state %s unlink %s", s, ul)
	}
}

func TestUnpairedTimeoutOnlyCleansUp(t *testing.T) {
	f := newFake()
	st := NewStatus("")
	if r := Run(context.Background(), f, st, opts(nil, 0)); r != "timeout" || f.logouts != 0 || f.disconnects != 1 {
		t.Fatalf("r=%s logouts=%d disc=%d", r, f.logouts, f.disconnects)
	}
}

func TestPairedThenTimeoutStillUnlinks(t *testing.T) {
	f := newFake()
	f.onRequest = func(f *fake) { f.ev <- EvPaired } // no Connected event ever arrives
	st := NewStatus("")
	o := opts(nil, 0)
	o.UnlinkTimeout = 50 * time.Millisecond
	if r := Run(context.Background(), f, st, o); r != "unlinked" || f.logouts != 1 {
		t.Fatalf("r=%s logouts=%d", r, f.logouts)
	}
}

func TestCancelAfterPairingUnlinksOnFreshContext(t *testing.T) {
	f := newFake()
	ctx, cancel := context.WithCancel(context.Background())
	f.onRequest = func(f *fake) { f.ev <- EvPaired; cancel() }
	st := NewStatus("")
	if r := Run(ctx, f, st, opts(nil, 0)); r != "unlinked" || f.logouts != 1 {
		t.Fatalf("r=%s logouts=%d", r, f.logouts)
	}
}

func TestCancelBeforePairingIsClean(t *testing.T) {
	f := newFake()
	ctx, cancel := context.WithCancel(context.Background())
	f.onRequest = func(f *fake) { cancel() }
	st := NewStatus("")
	if r := Run(ctx, f, st, opts(nil, 0)); r != "cancelled" || f.logouts != 0 {
		t.Fatalf("r=%s", r)
	}
}

func TestUnlinkFailureIsLoudAndNeverClaimedConfirmed(t *testing.T) {
	f := newFake()
	f.logoutErr = errors.New("iq timeout")
	f.onRequest = func(f *fake) { f.ev <- EvPaired; f.ev <- EvConnected }
	st := NewStatus("")
	r := Run(context.Background(), f, st, opts(nil, 0))
	s, _, ul := st.Snapshot()
	if r != "unlink_failed" || s != "unlink_failed" || ul != "failed" || f.logouts != 1 {
		t.Fatalf("r=%s s=%s ul=%s logouts=%d", r, s, ul, f.logouts)
	}
}

func TestCleanupLeftoversReported(t *testing.T) {
	f := newFake()
	st := NewStatus("")
	Run(context.Background(), f, st, opts(nil, 2))
	if st.Out.Cleanup == "done, 0 leftover files" {
		t.Fatal("leftovers hidden")
	}
}

func TestCodeReadyVisibleWhileRunning(t *testing.T) {
	f := newFake()
	st := NewStatus("")
	o := opts(nil, 0)
	o.CodeWindow = 400 * time.Millisecond
	done := make(chan string)
	go func() { done <- Run(context.Background(), f, st, o) }()
	deadline := time.Now().Add(300 * time.Millisecond)
	seen := false
	for time.Now().Before(deadline) {
		if s, _, _ := st.Snapshot(); s == "code_ready" {
			seen = true
			break
		}
		time.Sleep(5 * time.Millisecond)
	}
	if !seen {
		t.Fatal("code_ready not observable while Run is still blocking")
	}
	<-done
}

func TestRemoveStoreRemovesSidecars(t *testing.T) {
	dir := t.TempDir()
	p := dir + "/s.db"
	for _, suf := range []string{"", "-wal", "-shm", "-journal"} {
		if err := writeFile(p + suf); err != nil {
			t.Fatal(err)
		}
	}
	if n := RemoveStore(p); n != 0 {
		t.Fatalf("leftovers %d", n)
	}
}
