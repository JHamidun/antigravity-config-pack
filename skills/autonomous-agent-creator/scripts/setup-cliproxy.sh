#!/bin/bash
# setup-cliproxy.sh — Install and configure CLIProxyAPI + replace-proxy
#
# Run on the server where AI Gateway is running (your-server or nomad-light).
# Creates a Docker compose setup for the proxy chain.
#
# Usage: bash setup-cliproxy.sh [INSTALL_DIR]
# Default INSTALL_DIR: /opt/cli-proxy

set -euo pipefail

INSTALL_DIR="${1:-/opt/cli-proxy}"
CLIPROXY_REPO="https://github.com/anthropics/claude-code-proxy"  # placeholder — verify actual repo
REPLACE_PROXY_PORT=8318
CLIPROXY_PORT=8317

echo "=== CLIProxyAPI + replace-proxy setup ==="
echo "Install dir: $INSTALL_DIR"

# Create directory
mkdir -p "$INSTALL_DIR"
cd "$INSTALL_DIR"

# --- Step 1: Get CLIProxyAPI ---
echo ""
echo "[1/5] CLIProxyAPI setup"
echo "NOTE: CLIProxyAPI is a Go binary. You need to:"
echo "  1. Find the actual repo (23K stars on GitHub, search 'CLIProxyAPI')"
echo "  2. Build: go build -o cliproxy ."
echo "  3. Or download pre-built binary from releases"
echo ""
echo "For now, creating a placeholder config."

cat > cliproxy-config.json << 'EOF'
{
  "listen": "0.0.0.0:8317",
  "upstream": "https://api.anthropic.com",
  "oauth": {
    "source": "claude-code",
    "headers": {
      "anthropic-beta": "claude-code-20250219,oauth-2025-04-20",
      "user-agent": "claude-code/2.1.0"
    }
  }
}
EOF

# --- Step 2: Copy replace-proxy ---
echo "[2/5] replace-proxy setup"

if [ -f "$HOME/.gemini/config/skills/autonomous-agent-creator/scripts/replace-proxy.js" ]; then
  cp "$HOME/.gemini/config/skills/autonomous-agent-creator/scripts/replace-proxy.js" ./replace-proxy.js
  echo "Copied replace-proxy.js from skill"
else
  echo "WARNING: replace-proxy.js not found in skill dir. Copy manually."
fi

# --- Step 3: Create package.json for replace-proxy ---
echo "[3/5] Node.js package"

cat > package.json << 'EOF'
{
  "name": "replace-proxy",
  "version": "1.0.0",
  "description": "Tool-name rewriter proxy for OpenClaw",
  "main": "replace-proxy.js",
  "scripts": {
    "start": "node replace-proxy.js"
  }
}
EOF

# --- Step 4: Docker Compose ---
echo "[4/5] Docker Compose"

cat > docker-compose.yml << 'YAML'
services:
  replace-proxy:
    image: node:22-alpine
    container_name: replace-proxy
    restart: unless-stopped
    working_dir: /app
    command: ["node", "replace-proxy.js"]
    environment:
      UPSTREAM: "http://cliproxy:8317"
      PORT: "8318"
      BIND: "0.0.0.0"
    volumes:
      - ./replace-proxy.js:/app/replace-proxy.js:ro
      - ./package.json:/app/package.json:ro
    networks:
      - proxy-net
      - ai-gateway-network

  # CLIProxyAPI — uncomment after building/downloading binary
  # cliproxy:
  #   image: golang:1.22-alpine
  #   container_name: cliproxy
  #   restart: unless-stopped
  #   working_dir: /app
  #   command: ["./cliproxy", "--config", "config.json"]
  #   volumes:
  #     - ./cliproxy:/app/cliproxy:ro
  #     - ./cliproxy-config.json:/app/config.json:ro
  #   ports:
  #     - "127.0.0.1:8317:8317"
  #   networks:
  #     - proxy-net

networks:
  proxy-net:
    driver: bridge
  ai-gateway-network:
    external: true
YAML

# --- Step 5: OpenClaw config snippet ---
echo "[5/5] OpenClaw config snippet"

cat > openclaw-provider-snippet.json << 'EOF'
{
  "_comment": "Add this to openclaw.json → models.providers",
  "custom-proxy": {
    "baseUrl": "http://replace-proxy:8318",
    "api": "anthropic-messages",
    "auth": "api-key",
    "models": [
      {
        "id": "claude-sonnet-5-5",
        "name": "Claude Sonnet 4.5 (via proxy)",
        "reasoning": true,
        "input": ["text", "image"],
        "contextWindow": 200000,
        "maxTokens": 64000
      },
      {
        "id": "claude-opus-5-5",
        "name": "Claude Opus 4.6 (via proxy)",
        "reasoning": true,
        "input": ["text", "image"],
        "contextWindow": 200000,
        "maxTokens": 64000
      }
    ]
  }
}
EOF

echo ""
echo "=== Setup complete ==="
echo ""
echo "Next steps:"
echo "  1. Find and build CLIProxyAPI (Go binary)"
echo "  2. Uncomment 'cliproxy' service in docker-compose.yml"
echo "  3. Run: docker compose up -d"
echo "  4. Connect OpenClaw bot to replace-proxy:"
echo "     - Add provider from openclaw-provider-snippet.json to openclaw.json"
echo "     - Set as primary model provider"
echo "     - docker restart openclaw-<name>"
echo "  5. Test: send message to bot, check logs"
echo ""
echo "Files created in $INSTALL_DIR:"
ls -la "$INSTALL_DIR"
