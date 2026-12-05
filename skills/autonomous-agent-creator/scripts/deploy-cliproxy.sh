#!/bin/bash
# deploy-cliproxy.sh — Deploy CLIProxyAPI to your-server server for OpenClaw fleet
#
# Usage:
#   bash deploy-cliproxy.sh              # deploy to your-server
#   bash deploy-cliproxy.sh nomad-light  # deploy to nomad-light
#
# Prerequisites:
#   - SSH access to target server
#   - Docker + Docker Compose on server
#   - ai-gateway-network Docker network exists
#
# After deploy:
#   1. SSH into server
#   2. Run Claude Code OAuth: docker exec -it cli-proxy-api /CLIProxyAPI/cli-proxy-api claude login
#   3. Update OpenClaw bot configs to point to http://cli-proxy-api:8317

set -euo pipefail

SERVER="${1:-your-server}"
REMOTE_DIR="/opt/cli-proxy-api"
SKILL_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_DIR="~/projects/cli-proxy-api"

echo "=== Deploying CLIProxyAPI to ${SERVER} ==="

# --- Step 1: Create remote directory ---
echo "[1/5] Creating remote directory..."
ssh "$SERVER" "mkdir -p ${REMOTE_DIR}/auths ${REMOTE_DIR}/logs"

# --- Step 2: Copy config ---
echo "[2/5] Copying config..."
scp "${SKILL_DIR}/cliproxy-your-server-config.yaml" "${SERVER}:${REMOTE_DIR}/config.yaml"

# --- Step 3: Create docker-compose.yml ---
echo "[3/5] Creating docker-compose..."
ssh "$SERVER" "cat > ${REMOTE_DIR}/docker-compose.yml" << 'COMPOSE'
services:
  cli-proxy-api:
    image: eceasy/cli-proxy-api:latest
    pull_policy: always
    container_name: cli-proxy-api
    restart: unless-stopped
    ports:
      - "127.0.0.1:8317:8317"
    volumes:
      - ./config.yaml:/CLIProxyAPI/config.yaml
      - ./auths:/root/.cli-proxy-api
      - ./logs:/CLIProxyAPI/logs
    networks:
      - ai-gateway-network

networks:
  ai-gateway-network:
    external: true
COMPOSE

# --- Step 4: Pull and start ---
echo "[4/5] Pulling image and starting..."
ssh "$SERVER" "cd ${REMOTE_DIR} && docker compose pull && docker compose up -d"

# --- Step 5: Verify ---
echo "[5/5] Verifying..."
sleep 5
ssh "$SERVER" "docker logs cli-proxy-api --tail 10 2>&1"

echo ""
echo "=== Deployment complete ==="
echo ""
echo "Next steps:"
echo "  1. SSH into ${SERVER}:"
echo "     ssh ${SERVER}"
echo ""
echo "  2. Authenticate with Claude Code subscription:"
echo "     docker exec -it cli-proxy-api /CLIProxyAPI/cli-proxy-api claude login"
echo "     (follow the interactive OAuth flow — opens browser URL)"
echo ""
echo "  3. Verify auth worked:"
echo "     docker exec cli-proxy-api ls /root/.cli-proxy-api/"
echo "     (should show claude-code auth files)"
echo ""
echo "  4. Test API endpoint:"
echo "     curl -s http://localhost:8317/v1/models -H 'Authorization: Bearer <YOUR_GATEWAY_TOKEN>'"
echo ""
echo "  5. Update ONE test bot (e.g. openclaw-demo) to use CLIProxyAPI:"
echo "     Edit openclaw.json → models.providers:"
echo '     "cliproxy": {'
echo '       "baseUrl": "http://cli-proxy-api:8317",'
echo '       "api": "anthropic-messages",'
echo '       "auth": "api-key",'
echo '       "apiKey": "openclaw-fleet-key-CHANGE-ME",'
echo '       "models": [{"id": "claude-sonnet-5-5", "name": "Sonnet 4.5"}]'
echo '     }'
echo ""
echo "  6. Restart bot and test:"
echo "     docker restart openclaw-demo"
echo ""
echo "  ⚠️  WARNING: This bypasses Anthropic billing."
echo "  Start with ONE non-critical bot. Monitor for 1 week before expanding."
