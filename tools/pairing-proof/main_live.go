//go:build live

// Supervised pairing-proof runner. One request, status over HTTP and file, bounded unlink, cleanup.
//
//	PAIR_PHONE=<digits> PAIR_CODE=<8 chars> STATUS_ADDR=127.0.0.1:8099 STATUS_FILE=/path/status.json ./pairing-proof
//
// Nothing is requested until PAIR_ARMED=yes is set (the owner said they are ready).
package main

import (
	"context"
	"fmt"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"
)

func main() {
	phone, code := os.Getenv("PAIR_PHONE"), os.Getenv("PAIR_CODE")
	if phone == "" || len(code) != 8 || os.Getenv("PAIR_ARMED") != "yes" {
		fmt.Println("refusing: need PAIR_PHONE, 8-char PAIR_CODE and PAIR_ARMED=yes (owner is ready)")
		os.Exit(2)
	}
	dir, err := os.MkdirTemp("", "pairproof-")
	if err != nil {
		fmt.Println("tmpdir:", err)
		os.Exit(1)
	}
	store := filepath.Join(dir, "store.db")
	st := NewStatus(os.Getenv("STATUS_FILE"))
	if addr := os.Getenv("STATUS_ADDR"); addr != "" {
		mux := http.NewServeMux()
		mux.HandleFunc("/status", func(w http.ResponseWriter, r *http.Request) {
			if tok := os.Getenv("STATUS_TOKEN"); tok != "" && r.Header.Get("X-Status-Token") != tok && r.URL.Query().Get("t") != tok {
				http.Error(w, "forbidden", http.StatusForbidden)
				return
			}
			w.Header().Set("Content-Type", "application/json")
			w.Write(st.JSON())
		})
		go http.ListenAndServe(addr, mux)
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()
	ctx, cancel := context.WithTimeout(ctx, 170*time.Second)
	defer cancel()

	cleanup := func() int {
		n := RemoveStore(store)
		_ = os.Remove(dir)
		return n
	}
	c, err := newLive(ctx, store, phone, code)
	if err != nil {
		st.Set("error", "store/client: "+err.Error())
		fmt.Println("RESULT error")
		cleanup()
		os.Exit(1)
	}
	res := Run(ctx, c, st, Options{Cleanup: cleanup})
	fmt.Println("RESULT", res)
	fmt.Println(string(st.JSON()))
	// Never exit after a run: an exit lets a restart policy re-run and send a SECOND code request.
	// Stay up serving the final status until the operator stops the service.
	select {}
}
