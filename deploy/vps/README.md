# VPS host files

The paintedpillars.com host setup: wrappers, `systemd --user` unit templates, the Caddyfile, and the cloudflared config. Everything runs as one unprivileged user (any name) under one parent folder, the MMM root, holding the sibling checkouts:

```
<MMM root>/
├── magical-masters/                          this repository; its deploy/vps/ is the host setup
├── repo/                                     megans-magische-meesters on main; holds the production slot var/deployments/production/
├── authentic-software-engineering-platform/  scaffolding on main; OpenCode's and the dashboard's working repository
└── venv/                                     Python for both managers and the agents' shells
```

Nothing names a user or a fixed path: the wrappers resolve the MMM root as the parent of their own checkout, and `install.sh` writes the templates with the resolved root and `$HOME`. Secrets are not here: the tunnel credentials JSON, `~/.cloudflared/cert.pem`, the gh token, the OpenCode credentials, and every deployment's `env.json` stay on the host. The tunnel ID `4813d047-1a26-4b07-a6e1-a5ba11b719f0` is not secret.

| File | Installs to | Purpose |
| --- | --- | --- |
| `bin/production` | runs in place | `scripts/production.py` from `magical-masters/` against `repo/var/deployments` (production slot), extra static `repo/assets/downloaded`, `MMM_WORKING_REPO` = the scaffolding checkout |
| `bin/pr-environments` | runs in place | `scripts/pr_environments.py` from `repo/` with its defaults (`pr-<n>`, ports 8100+) |
| `bin/pr-environments-mm` | runs in place | `scripts/pr_environments.py` from `magical-masters/` (`mm-pr-<n>`, ports 8500+, own state dir) |
| `bin/mmm-env` | sourced | MMM root, optional `<root>/<wrapper>.env` overrides, venv first on `PATH` |
| `caddy/Caddyfile` | `~/.config/caddy/Caddyfile` | `:8080` proxy: both managers' `routes.caddy` plus the `www` production block |
| `cloudflared/config.yml` | `~/.cloudflared/config.yml` | tunnel `mmm-vps`, `*.paintedpillars.com` → `:8080` (`MMM_TUNNEL_ID` overrides the ID at install) |
| `systemd/mmm-*` | `~/.config/systemd/user/` | `mmm-caddy`, `mmm-tunnel`, `mmm-opencode`, `mmm-production` (deploy on boot), `mmm-pr-sync{,-mm}` service + 5-minute timer |

The oneshot units that start servers (`mmm-production`, both syncs) and `mmm-opencode` (whose agents run the managers) carry `KillMode=process`: with the default, the servers they spawn die when the unit stops.

An override file, e.g. `<root>/production.env`, is optional and holds only settings that differ from the wrapper defaults (`KEY=value` lines, mode 600).

## One-time root step

```
apt install caddy cloudflared       # Caddy from its official apt repo (Ubuntu's 2.6 rejects an empty routes import), cloudflared from Cloudflare's
loginctl enable-linger <user>       # user services start on boot and survive logout
<root>/venv/bin/python -m playwright install-deps chromium   # after install.sh created the venv
ufw allow OpenSSH && ufw enable     # 8000, 8080, 81xx, 85xx bind on all interfaces and stay closed
```

## Install (as the serving user, idempotent)

Prerequisites: the three checkouts above, `gh auth login` and a git identity in each checkout that differs from the user's own author name, OpenCode (`curl -fsSL https://opencode.ai/install | bash`) with its credentials (`opencode auth import`), and the tunnel's `~/.cloudflared/<tunnel-id>.json` plus `cert.pem` (mode 600).

```
<root>/magical-masters/deploy/vps/install.sh [--no-start]
```

It creates the venv when missing, renders the Caddyfile, the cloudflared config, and the units, enables them, and starts them (production `--no-block`). Re-run it after changing a template, then `systemctl --user restart <unit>` for each changed service. Check with `systemctl --user is-active mmm-caddy mmm-tunnel mmm-opencode mmm-production mmm-pr-sync.timer mmm-pr-sync-mm.timer`; logs with `journalctl --user -u <unit>`.
