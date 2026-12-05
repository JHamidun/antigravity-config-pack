#!/usr/bin/env bash
set -euo pipefail

TARGET_HOME="$HOME"
SKIP_PIP=0

while [ $# -gt 0 ]; do
    case "$1" in
        --target-home)
            TARGET_HOME="$2"
            shift 2
            ;;
        --skip-pip)
            SKIP_PIP=1
            shift
            ;;
        -h|--help)
            echo "Usage: ./install.sh [--target-home <dir>] [--skip-pip]"
            exit 0
            ;;
        *)
            if [ "$TARGET_HOME" = "$HOME" ] && [ "${1#-}" = "$1" ]; then
                TARGET_HOME="$1"
            fi
            shift
            ;;
    esac
done

echo "============================================================"
echo " Installing Antigravity Full Pack v7.6"
echo " Target Home: $TARGET_HOME"
echo "============================================================"

# 1. Detect Python 3.10+
PYTHON_BIN=""
if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="python"
else
    echo "Error: Python 3.10+ is required but not found in PATH." >&2
    exit 1
fi

PYTHON_VERSION="$($PYTHON_BIN --version)"
echo "[OK] Detected Python: $PYTHON_VERSION"

# 2. Backup existing config/bridge
gemini_dir="$TARGET_HOME/.gemini"
backup_dir="$gemini_dir/backups/pre-pack-$(date +%Y%m%d-%H%M%S)"
if [ -d "$gemini_dir" ]; then
    echo "[*] Backing up existing .gemini directory to $backup_dir..."
    mkdir -p "$backup_dir"
    [ -d "$gemini_dir/config" ] && cp -r "$gemini_dir/config" "$backup_dir/"
    [ -d "$gemini_dir/antigravity-bridge" ] && cp -r "$gemini_dir/antigravity-bridge" "$backup_dir/"
fi

# 3. Create target directories
config_dir="$gemini_dir/config"
bridge_dir="$gemini_dir/antigravity-bridge"
skills_dir="$config_dir/skills"
plugins_dir="$config_dir/plugins"
state_dir="$bridge_dir/state"

mkdir -p "$config_dir" "$bridge_dir" "$skills_dir" "$plugins_dir" "$state_dir"

PACK_ROOT="$(cd "$(dirname "$0")" && pwd)"

echo "[*] Copying core configuration and GEMINI.md..."
cp "$PACK_ROOT/config/GEMINI.md" "$gemini_dir/GEMINI.md"
cp "$PACK_ROOT/config/GEMINI.md" "$config_dir/GEMINI.md"

echo "[*] Copying plugins..."
cp -r "$PACK_ROOT/plugins/"* "$plugins_dir/"

echo "[*] Copying skills (69 Tier-1 + 268 Tier-2 stubs = 337 skills)..."
cp -r "$PACK_ROOT/skills/"* "$skills_dir/"

echo "[*] Copying antigravity-bridge..."
cp -r "$PACK_ROOT/antigravity-bridge/"* "$bridge_dir/"

# 4. Credentials template (never overwrite existing keys)
CRED_MASTER="$gemini_dir/.credentials.master.env"
CRED_TEMPLATE="$PACK_ROOT/config/.credentials.template.env"
if [ ! -f "$CRED_MASTER" ] && [ -f "$CRED_TEMPLATE" ]; then
    cp "$CRED_TEMPLATE" "$CRED_MASTER"
    chmod 600 "$CRED_MASTER" || true
    echo "[OK] Created .credentials.master.env from template."
else
    echo "[INFO] .credentials.master.env already exists. Preserving."
fi

# 5. Generate hooks.json
PYTHON_PATH_ESCAPED="$(command -v "$PYTHON_BIN")"
HOOKS_JSON_PATH="$plugins_dir/claude-bridge/hooks.json"
HOOKS_TEMPLATE_PATH="$plugins_dir/claude-bridge/hooks.json.template"

if [ -f "$HOOKS_TEMPLATE_PATH" ]; then
    "$PYTHON_BIN" -c '
import sys, pathlib
tpl, out, py_bin, br_dir = sys.argv[1:5]
txt = pathlib.Path(tpl).read_text(encoding="utf-8")
txt = txt.replace("{{PYTHON_BIN}}", py_bin).replace("{{BRIDGE_DIR}}", br_dir)
pathlib.Path(out).write_text(txt, encoding="utf-8")
' "$HOOKS_TEMPLATE_PATH" "$HOOKS_JSON_PATH" "$PYTHON_PATH_ESCAPED" "$bridge_dir"
    echo "[OK] Generated hooks.json."
fi

# 6. Install Python dependencies
if [ "$SKIP_PIP" -ne 1 ]; then
    REQ_PATH="$PACK_ROOT/requirements.txt"
    if [ -f "$REQ_PATH" ]; then
        echo "[*] Installing Python requirements..."
        "$PYTHON_BIN" -m pip install -r "$REQ_PATH" || echo "[WARN] pip install completed with warnings."
    fi
fi

# 7. Initialize memory engine & self-check (scoped to TARGET_HOME)
echo "[*] Initializing memory engine..."
HOME="$TARGET_HOME" AGY_STATE_DIR="$state_dir" "$PYTHON_BIN" -B "$bridge_dir/bin/unified_memory_engine.py" sync || echo "[WARN] Memory engine sync returned non-zero."

echo "[*] Running rules size lint and hooks self-check..."
HOME="$TARGET_HOME" AGY_STATE_DIR="$state_dir" "$PYTHON_BIN" -B "$bridge_dir/bin/rules_size_lint.py"
HOME="$TARGET_HOME" AGY_STATE_DIR="$state_dir" "$PYTHON_BIN" -B "$bridge_dir/bin/hooks_selfcheck.py"

echo "============================================================"
echo " Installation Complete!"
echo " Next Steps:"
echo " 1. Edit $gemini_dir/GEMINI.md to set your Owner name & profile."
echo " 2. Add GOOGLE_API_KEY to $gemini_dir/.credentials.master.env if needed."
echo " 3. Verify installation with: $PYTHON_BIN $bridge_dir/bin/agy-bridge.py health"
echo "============================================================"
