#!/bin/bash
# verify_forgejo_token_auth.sh - Verify token authentication to Forgejo
# Usage: verify_forgejo_token_auth.sh [forgejo_base] [token_path]
#   forgejo_base: Forgejo URL (e.g., http://localhost:3000)
#   token_path: Path to token file (optional, auto-detected)
#
# Exits: 0 on success, 1 on failure

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# simon_ide/ is 7 levels up from auth_verification/
# auth_verification/ -> simon_distrolocs/ -> src/ -> simon-distrolocs/ -> git-repos/ -> simon-public-github-repos/ -> 06_agents_working_directory/ -> simon_ide/
SIMON_IDE_DIR="$(cd "$SCRIPT_DIR/../../../../../../.." && pwd)"

_read_token_file() {
    local path="$1"
    if grep -q '"sops"[[:space:]]*:' "$path" 2>/dev/null \
        || grep -qE '^sops_version=|^\[sops\][[:space:]]*$|^sops:[[:space:]]*$' "$path" 2>/dev/null; then
        local sops_bin="${SOPS_BIN:-${LOCKODILE_SOPS_BIN:-sops}}"
        if ! command -v "$sops_bin" >/dev/null 2>&1; then
            echo "[ERROR] Token file is SOPS-encrypted but sops was not found: $path" >&2
            return 1
        fi
        local decrypted
        if ! decrypted=$("$sops_bin" --decrypt "$path"); then
            echo "[ERROR] Failed to decrypt SOPS token file: $path" >&2
            return 1
        fi
        printf '%s' "$decrypted" | tr -d '\r\n'
        return 0
    fi
    tr -d '\r\n' < "$path"
}

verify_forgejo_token() {
    local forgejo_base="${1:-}"
    local token_path="${2:-}"

    echo "Verifying Forgejo token authentication..."
    echo ""

    # Auto-detect forgejo_base from git remotes if not provided
    if [ -z "$forgejo_base" ]; then
        local remote_url
        remote_url=$(git remote get-url origin 2>/dev/null || true)
        if [ -n "$remote_url" ]; then
            # Extract host from URL like http://192.168.56.1:3000/simon/repo.git
            if [[ "$remote_url" =~ ^(https?://[^/]+) ]]; then
                forgejo_base="${BASH_REMATCH[1]}"
            fi
        fi
    fi

    if [ -z "$forgejo_base" ]; then
        echo "[ERROR] Forgejo base URL not provided and could not auto-detect"
        return 1
    fi

    echo "  Forgejo: $forgejo_base"

    # Auto-detect token path if not provided
    if [ -z "$token_path" ]; then
        if [ -f "$SIMON_IDE_DIR/02_configs/git/Forgejo/token" ]; then
            token_path="$SIMON_IDE_DIR/02_configs/git/Forgejo/token"
        else
            echo "[ERROR] No token file found for Forgejo"
            echo "Expected at: $SIMON_IDE_DIR/02_configs/git/Forgejo/token"
            return 1
        fi
    fi

    echo "  Token file: $token_path"

    if [ ! -f "$token_path" ]; then
        echo "[ERROR] Token file not found: $token_path"
        return 1
    fi

    # Read token (plaintext or SOPS-encrypted; handle URL format)
    local token
    if ! token=$(_read_token_file "$token_path"); then
        return 1
    fi

    # Handle URL-formatted tokens
    if [[ "$token" == *"@"* ]] && [[ "$token" == *"://"* ]]; then
        # Extract token from URL format: scheme://user:token@host
        token=$(echo "$token" | sed -n 's/.*:\/\/[^:]*:\([^@]*\)@.*/\1/p')
    fi

    # Test API access
    echo "  Testing API access to ${forgejo_base}/api/v1/user..."

    local response
    local http_code

    response=$(curl -s -w "\n%{http_code}" -H "Authorization: Bearer $token" "${forgejo_base}/api/v1/user" 2>&1) || true
    http_code=$(echo "$response" | tail -n1)
    response=$(echo "$response" | sed '$d')

    if [ "$http_code" = "200" ]; then
        local login
        login=$(echo "$response" | grep -o '"login":"[^"]*"' | head -1 | cut -d'"' -f4)
        echo "[OK] Forgejo token authentication successful"
        echo "  Logged in as: $login"
        return 0
    elif [ "$http_code" = "401" ]; then
        echo "[FAIL] Forgejo token authentication failed (401 Unauthorized)"
        return 1
    else
        echo "[FAIL] Forgejo API returned HTTP $http_code"
        echo "  Response: $response"
        return 1
    fi
}

verify_forgejo_token "${1:-}" "${2:-}"
