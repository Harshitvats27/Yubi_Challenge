#!/bin/sh
# Pins the Dockerfile's base image to an immutable digest (run once, before the final commit).
# A tag like python:3.12.8-slim-bookworm can be re-pushed; a sha256 digest cannot.
set -eu
TAG="python:3.12.8-slim-bookworm"
cd "$(dirname "$0")/.."
docker pull "$TAG" >/dev/null
DIGEST=$(docker buildx imagetools inspect "$TAG" --format '{{json .Manifest}}' 2>/dev/null \
         | python3 -c 'import json,sys; print(json.load(sys.stdin)["digest"])' 2>/dev/null \
         || docker inspect --format='{{index .RepoDigests 0}}' "$TAG" | cut -d@ -f2)
case "$DIGEST" in sha256:*) ;; *) echo "could not read digest for $TAG" >&2; exit 1 ;; esac
# The multi-platform (index) digest works on both Intel/AMD and Apple Silicon machines.
sed -i.bak "s|^FROM python:3.12.8-slim-bookworm.*|FROM $TAG@$DIGEST|" Dockerfile && rm -f Dockerfile.bak
grep '^FROM' Dockerfile
