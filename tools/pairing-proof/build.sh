#!/usr/bin/env bash
# Builds the live runner against a PATCHED COPY of whatsmeow (pinned commit). Production go.mod is untouched.
set -euo pipefail
cd "$(dirname "$0")"
PIN="v0.0.0-20260915211301-f376da267f95"
OUT="${OUT:-$PWD/pairing-proof}"
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
SRC="$(go env GOMODCACHE)/go.mau.fi/whatsmeow@$PIN"
[ -d "$SRC" ] || { (cd "$W" && go mod init x >/dev/null 2>&1 && GOFLAGS=-mod=mod go get "go.mau.fi/whatsmeow@$PIN" >/dev/null); }
mkdir "$W/wm"; cp -r "$SRC/." "$W/wm/"; chmod -R u+w "$W/wm"
(cd "$W/wm" && patch -p1 -s < "$OLDPWD/whatsmeow-test.patch")
mkdir "$W/app"; cp lifecycle.go live.go main_live.go "$W/app/"
cd "$W/app"
cat > go.mod <<EOT
module pairingproof
go 1.26.0
require go.mau.fi/whatsmeow $PIN
replace go.mau.fi/whatsmeow => ../wm
EOT
GOFLAGS=-mod=mod go get modernc.org/sqlite >/dev/null 2>&1 || true
GOFLAGS=-mod=mod go build -tags live -o "$OUT" .
(cd ../wm && GOFLAGS=-mod=mod go test -run 'Custom' . ) 
echo "built $OUT"
