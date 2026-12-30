#!/usr/bin/env bash
set -euo pipefail

REPO="${LOOMCAST_REPO:-iifaneo/LoomCast}"
REF="${LOOMCAST_REF:-}"
INSTALL_DIR="${LOOMCAST_INSTALL_DIR:-$HOME/.local/share/loomcast}"
BIN_DIR="${HOME}/.local/bin"

if [[ -n "${LOOMCAST_SOURCE:-}" ]]; then
    SOURCE="$LOOMCAST_SOURCE"
elif [[ -n "$REF" ]]; then
    SOURCE="git+https://github.com/${REPO}.git@${REF}"
else
    SOURCE="git+https://github.com/${REPO}.git"
fi

echo "[LoomCast] Installing from: ${SOURCE}"

if command -v uv >/dev/null 2>&1; then
    echo "[LoomCast] Using uv tool install..."
    uv tool install --upgrade --force "$SOURCE"
    LOOMCAST_BIN="$(command -v loomcast || true)"
    if [[ -z "$LOOMCAST_BIN" && -x "$BIN_DIR/loomcast" ]]; then
        LOOMCAST_BIN="$BIN_DIR/loomcast"
    fi
else
    PYTHON_BIN=""
    for candidate in python3 python; do
        if command -v "$candidate" >/dev/null 2>&1; then
            if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
                PYTHON_BIN="$(command -v "$candidate")"
                break
            fi
        fi
    done
    if [[ -z "$PYTHON_BIN" ]]; then
        echo "[LoomCast] ERROR: Python 3.10+ or uv is required." >&2
        exit 1
    fi

    VENV_DIR="${INSTALL_DIR}/venv"
    mkdir -p "$INSTALL_DIR" "$BIN_DIR"
    if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
        echo "[LoomCast] Creating virtualenv at ${VENV_DIR}..."
        "$PYTHON_BIN" -m venv "$VENV_DIR"
    fi
    echo "[LoomCast] Installing LoomCast (UI + CLI + MCP)..."
    "${VENV_DIR}/bin/python" -m pip install --upgrade pip
    "${VENV_DIR}/bin/python" -m pip install --upgrade "$SOURCE"

    for cmd in loomcast loomcast-mcp loomcast-ui; do
        ln -sf "${VENV_DIR}/bin/${cmd}" "${BIN_DIR}/${cmd}"
    done
    LOOMCAST_BIN="${BIN_DIR}/loomcast"
fi

if [[ -z "$LOOMCAST_BIN" || ! -x "$LOOMCAST_BIN" ]]; then
    echo "[LoomCast] ERROR: Installed loomcast binary not found." >&2
    exit 1
fi

echo "[LoomCast] Running self-check (loomcast doctor)..."
DOCTOR_JSON="$("$LOOMCAST_BIN" doctor)"
echo "$DOCTOR_JSON"

if [[ ":${PATH}:" != *":${BIN_DIR}:"* ]]; then
    echo ""
    echo "[LoomCast] NOTE: Add ${BIN_DIR} to your PATH to invoke loomcast directly."
fi

echo ""
echo "[LoomCast] Done! Register the mcp_config JSON above in your AI Agent / IDE."
