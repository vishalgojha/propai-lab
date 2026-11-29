package main

import (
	"errors"
	"io"
	"net/http"
	"strings"
	"testing"
	"time"
)

func TestFireWebhookResultReportsFailures(t *testing.T) {
	prev := httpClient
	defer func() { httpClient = prev }()
	cases := []struct {
		name string
		rt   roundTripFunc
		want bool
	}{
		{"2xx", func(r *http.Request) (*http.Response, error) {
			return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader("")), Header: http.Header{}}, nil
		}, true},
		{"non2xx", func(r *http.Request) (*http.Response, error) {
			return &http.Response{StatusCode: 503, Body: io.NopCloser(strings.NewReader("x")), Header: http.Header{}}, nil
		}, false},
		{"timeout", func(r *http.Request) (*http.Response, error) { return nil, errors.New("deadline exceeded") }, false},
	}
	for _, c := range cases {
		httpClient = &http.Client{Transport: c.rt}
		ok, size, _ := fireWebhookResult(map[string]interface{}{"event": "x"}, time.Second)
		if ok != c.want || size == 0 {
			t.Fatalf("%s: ok=%v size=%d", c.name, ok, size)
		}
	}
}

type slowRT struct{ d time.Duration }

func (s slowRT) RoundTrip(r *http.Request) (*http.Response, error) {
	select {
	case <-time.After(s.d):
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader("{}")), Header: http.Header{}}, nil
	case <-r.Context().Done():
		return nil, r.Context().Err()
	}
}

func TestFireWebhookResultNotCappedBySharedClientTimeout(t *testing.T) {
	prev := httpClient
	defer func() { httpClient = prev }()
	httpClient = &http.Client{Timeout: 20 * time.Millisecond, Transport: slowRT{d: 150 * time.Millisecond}}
	ok, _, _ := fireWebhookResult(map[string]interface{}{"a": 1}, 2*time.Second)
	if !ok {
		t.Fatal("delivery capped by shared client timeout")
	}
}
