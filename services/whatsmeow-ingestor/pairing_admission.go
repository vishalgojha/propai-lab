package main

import (
	"net/http"
	"sync"
	"time"
)

// Admission controls for the shared pairing code. The ingestor is a single
// process, so this state is authoritative for every API worker (the API runs
// several worker processes, so API-side memory is not). State is in memory:
// a restart clears pending requests and counters, which only loosens the rate
// limits briefly and never grants a code by itself.
const (
	admissionPendingTTL = 3 * time.Minute
	admissionWindow     = 10 * time.Minute
	admissionPerNumber  = 3
	admissionPerBroker  = 5
)

type admissionState struct {
	mu       sync.Mutex
	pending  map[string]admissionPending // phone digits -> open request
	byNumber map[string][]time.Time
	byBroker map[string][]time.Time
}

type admissionPending struct {
	broker string
	at     time.Time
}

var pairingAdmission = &admissionState{
	pending:  map[string]admissionPending{},
	byNumber: map[string][]time.Time{},
	byBroker: map[string][]time.Time{},
}

func recentHits(list []time.Time, now time.Time) []time.Time {
	out := list[:0]
	for _, t := range list {
		if now.Sub(t) <= admissionWindow {
			out = append(out, t)
		}
	}
	return out
}

// admit returns (true, 0, "") when a shared-code request may proceed.
// One open request per number across all brokers (atomic under the mutex);
// the same broker repeating the same number is treated as the same request.
func (a *admissionState) admit(brokerID, phone string, now time.Time) (bool, int, string) {
	ok, status, _, msg := a.admitCoded(brokerID, phone, now)
	return ok, status, msg
}

func (a *admissionState) admitCoded(brokerID, phone string, now time.Time) (bool, int, string, string) {
	phone = digitsOnly(phone)
	if brokerID == "" || phone == "" {
		return false, http.StatusBadRequest, "pairing_bad_request", "missing broker or phone"
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	if p, ok := a.pending[phone]; ok && now.Sub(p.at) < admissionPendingTTL {
		if p.broker != brokerID {
			return false, http.StatusConflict, "pairing_number_busy", "a pairing request for this number is already open; try again in a few minutes"
		}
		return true, 0, "", "" // same request retried
	}
	a.byNumber[phone] = recentHits(a.byNumber[phone], now)
	a.byBroker[brokerID] = recentHits(a.byBroker[brokerID], now)
	if len(a.byNumber[phone]) >= admissionPerNumber || len(a.byBroker[brokerID]) >= admissionPerBroker {
		return false, http.StatusTooManyRequests, "pairing_rate_limited", "too many pairing requests; try again in a few minutes"
	}
	a.byNumber[phone] = append(a.byNumber[phone], now)
	a.byBroker[brokerID] = append(a.byBroker[brokerID], now)
	a.pending[phone] = admissionPending{broker: brokerID, at: now}
	return true, 0, "", ""
}

// release frees the number once its request finished or the device paired.
func (a *admissionState) release(brokerID, phone string) {
	phone = digitsOnly(phone)
	a.mu.Lock()
	defer a.mu.Unlock()
	if p, ok := a.pending[phone]; ok && p.broker == brokerID {
		delete(a.pending, phone)
	}
}
