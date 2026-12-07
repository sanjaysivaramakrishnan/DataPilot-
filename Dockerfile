FROM python:3.11-slim

# Pre-install pinned data libraries because runtime containers run with --network none.
RUN pip install --no-cache-dir \
    pandas==3.1.2 \
    numpy==2.4.6 \
    openpyxl==3.1.5

# Non-root user and pre-created mountpoints so --read-only rootfs works cleanly.
RUN useradd --create-home --uid 10001 runner \
    && mkdir -p /workspace/input /workspace/output \
    && touch /workspace/run_task.py \
    && chown -R 10001:10001 /workspace

USER 10001:10001
WORKDIR /workspace
