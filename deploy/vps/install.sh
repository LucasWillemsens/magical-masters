#!/bin/sh
# Idempotent user-level install of the paintedpillars.com host services.
# Run as the serving user (never root) after the one-time root step in README.md.
# Usage: deploy/vps/install.sh [--no-start]
set -eu

here=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
root=$(cd "$here/../../.." && pwd)
tunnel_id=${MMM_TUNNEL_ID:-4813d047-1a26-4b07-a6e1-a5ba11b719f0}

if [ "$(id -u)" = 0 ]; then
    echo "install.sh: run as the serving user, not root" >&2
    exit 1
fi
for checkout in magical-masters repo authentic-software-engineering-platform; do
    [ -d "$root/$checkout/.git" ] || echo "install.sh: warning: $root/$checkout is not a checkout yet" >&2
done

caddy=$(command -v caddy) || { echo "install.sh: caddy is not installed (root step)" >&2; exit 1; }
cloudflared=$(command -v cloudflared) || { echo "install.sh: cloudflared is not installed (root step)" >&2; exit 1; }
opencode=$(command -v opencode || echo "$HOME/.opencode/bin/opencode")
[ -x "$opencode" ] || { echo "install.sh: opencode is not installed (curl -fsSL https://opencode.ai/install | bash)" >&2; exit 1; }
opencode_dir=$(dirname "$(readlink -f "$opencode")")

if [ ! -x "$root/venv/bin/python" ]; then
    python3 -m venv "$root/venv"
    "$root/venv/bin/pip" install -q -r "$root/magical-masters/requirements.txt"
    "$root/venv/bin/python" -m playwright install chromium
fi

render() {
    sed -e "s|@MMM_ROOT@|$root|g" -e "s|@HOME@|$HOME|g" -e "s|@TUNNEL_ID@|$tunnel_id|g" \
        -e "s|@CADDY@|$caddy|g" -e "s|@CLOUDFLARED@|$cloudflared|g" -e "s|@OPENCODE_DIR@|$opencode_dir|g" \
        "$1" > "$2.tmp"
    mv "$2.tmp" "$2"
}

units_dir=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
mkdir -p "$HOME/.config/caddy" "$HOME/.cloudflared" "$units_dir"
chmod 700 "$HOME/.cloudflared"
render "$here/caddy/Caddyfile" "$HOME/.config/caddy/Caddyfile"
render "$here/cloudflared/config.yml" "$HOME/.cloudflared/config.yml"
for unit in "$here"/systemd/*; do
    render "$unit" "$units_dir/$(basename "$unit")"
done
[ -f "$HOME/.cloudflared/$tunnel_id.json" ] || echo "install.sh: warning: tunnel credentials $HOME/.cloudflared/$tunnel_id.json missing" >&2
[ "$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null)" = yes ] || echo "install.sh: warning: linger is off; services stop at logout and skip boot (root step)" >&2

services="mmm-caddy mmm-tunnel mmm-opencode mmm-production mmm-pr-sync.timer mmm-pr-sync-mm.timer"
systemctl --user daemon-reload
systemctl --user enable $services
if [ "${1:-}" != "--no-start" ]; then
    systemctl --user start mmm-caddy mmm-tunnel mmm-opencode mmm-pr-sync.timer mmm-pr-sync-mm.timer
    systemctl --user start --no-block mmm-production
fi
systemctl --user is-active $services || true
