FROM golang:1.26-alpine AS builder
WORKDIR /app
COPY services/whatsmeow-ingestor/go.mod services/whatsmeow-ingestor/go.sum ./
RUN go mod download
COPY services/whatsmeow-ingestor/ .
# Pairing-code patch: adds PairPhoneWithCode (custom code only when the env allowlist matches).
# Message handling, sync and the default random-code path are untouched.
RUN apk add --no-cache patch \
 && W="$(go list -m -f '{{.Dir}}' go.mau.fi/whatsmeow)" \
 && cp -r "$W" /wm && chmod -R u+w /wm \
 && patch -p1 -d /wm < whatsmeow-pair-code.patch \
 && go mod edit -replace=go.mau.fi/whatsmeow=/wm
RUN CGO_ENABLED=0 go build -tags whatsmeowpatch -ldflags="-s -w" -o /ingestor .

FROM alpine:3.21
RUN apk add --no-cache ca-certificates tzdata curl
COPY --from=builder /ingestor /ingestor
EXPOSE 3001
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 CMD curl -fsS http://127.0.0.1:3001/health || exit 1
CMD ["/ingestor"]
