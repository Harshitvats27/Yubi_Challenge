# Base image: exact Python patch version on a fixed Debian release.
# Run scripts/pin_base_image.sh once to append the immutable @sha256 digest.
FROM python:3.12.8-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=0 \
    PYTHONPATH=/app/src \
    HYPOTHESIS_PROFILE=ci \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Every dependency (including transitive ones) is pinned AND hash-checked:
# a changed or substituted package fails the build instead of changing results.
COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.lock

COPY src ./src
COPY tests ./tests
COPY data ./data
COPY bench ./bench
COPY scripts ./scripts

# Run as an unprivileged user.
RUN useradd --create-home --uid 10001 engine && chown -R engine:engine /app
USER engine

# Tests -> price the quotes -> quick benchmark. ~15-30 s, well under the 3-minute limit.
# Evaluate other data:  docker run --rm -v "$PWD/eval:/data" -e BONDS=/data/bonds.csv \
#                         -e QUOTES=/data/quotes.csv yubi-bond-engine
ENV PY=python
CMD ["sh", "scripts/run.sh"]
