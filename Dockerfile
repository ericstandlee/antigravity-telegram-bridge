# ==============================================================================
# Antigravity Telegram Remote Approval Bridge — Production Container
# ==============================================================================
FROM python:3.11-slim

# Set environment invariants
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Install system dependencies (Git is required for rollback snapshots)
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Create non-root operational user
RUN groupadd -r bridgeuser && useradd -r -g bridgeuser -m -d /home/bridgeuser bridgeuser

WORKDIR /app

# Install package dependencies
COPY pyproject.toml requirements.txt ./
RUN pip install --upgrade pip && \
    pip install -e ".[all]"

# Copy source and runtime files
COPY src/ ./src/
COPY antigravity_telegram_bridge.py policies.json ./

# Ensure permissions for non-root user
RUN chown -R bridgeuser:bridgeuser /app

USER bridgeuser

# Default runtime entrypoint
ENTRYPOINT ["python", "antigravity_telegram_bridge.py"]
