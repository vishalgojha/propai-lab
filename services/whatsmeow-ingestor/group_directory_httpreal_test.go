package main

import (
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

// Real http.Client + real server + real context together: a 300ms response
// must succeed under a 5s context even though the shared client caps at 100ms.
func TestFireWebhookResultRealServerSlowResponse(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(300 * time.Millisecond)
		w.WriteHeader(200)
	}))
	defer srv.Close()
	prevC, prevU := httpClient, webhookURL
	defer func() { httpClient, webhookURL = prevC, prevU }()
	httpClient = &http.Client{Timeout: 100 * time.Millisecond}
	webhookURL = srv.URL
	ok, _, _ := fireWebhookResult(map[string]interface{}{"a": 1}, 5*time.Second)
	if !ok {
		t.Fatal("slow 200 response was cut off by the shared client timeout")
	}
	ok, _, _ = fireWebhookResult(map[string]interface{}{"a": 1}, 100*time.Millisecond)
	if ok {
		t.Fatal("context deadline must still apply")
	}
}
