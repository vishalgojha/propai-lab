# Pairing-proof test service. Build context: repo root (docker build -f tools/pairing-proof/Dockerfile .)
FROM golang:1.26-alpine AS builder
RUN apk add --no-cache bash patch
WORKDIR /src
COPY tools/pairing-proof/ ./tools/pairing-proof/
RUN cd tools/pairing-proof && OUT=/pairing-proof ./build.sh

FROM alpine:3.21
RUN apk add --no-cache ca-certificates tzdata
COPY --from=builder /pairing-proof /pairing-proof
# Armed only when PAIR_ARMED=yes is set in the service environment; otherwise it refuses and exits.
ENV STATUS_ADDR=0.0.0.0:8099
EXPOSE 8099
CMD ["/pairing-proof"]
