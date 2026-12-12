# VPS host files

Copies of the paintedpillars.com VPS configuration as of 2026-12-12 (`ssh mmm-vps` as `lucas`, `ssh mmm-vps-root` for `/etc`). Secrets are not here: the tunnel credentials JSON and every deployment's `env.json` stay on the host. The tunnel ID `4813d047-1a26-4b07-a6e1-a5ba11b719f0` is not secret.

| File | Installs to | Purpose |
| --- | --- | --- |
| `bin/production` | `~/MMM/bin/production` | loads `production.env`, runs `scripts/production.py` from `~/MMM/magical-masters` with the venv |
| `bin/pr-environments-mm` | `~/MMM/bin/pr-environments-mm` | loads `pr-environments-mm.env`, runs `scripts/pr_environments.py` from `~/MMM/magical-masters` |
| `production.env` | `~/MMM/production.env` (mode 600) | production slot, extra static, dashboard working repo |
| `pr-environments-mm.env` | `~/MMM/pr-environments-mm.env` (mode 600) | magical-masters PR slot, port 8500+, `mm-pr` hostnames |
| `caddy/Caddyfile` | `~/.config/caddy/Caddyfile` | `:8080` proxy: both managers' `routes.caddy` plus the `www` production block (`/etc/caddy/Caddyfile` is the unused package default) |
| `cloudflared/config.yml` | `~/.cloudflared/config.yml` | tunnel `mmm-vps`, `*.paintedpillars.com` → `:8080`; needs `<tunnel-id>.json` from `cloudflared tunnel create` |
| `systemd/mmm-*` | `/etc/systemd/system/` | `mmm-caddy`, `mmm-tunnel`, `mmm-production` (deploy on boot), `mmm-pr-sync{,-mm}` service+timer, `mmm-pr-sync.service.d/keep-servers.conf` |

Install on a fresh host, after the checkouts and venv from `scripts/production.md` (Host) exist:

```
scp -r deploy/vps/bin deploy/vps/*.env mmm-vps:MMM/ && ssh mmm-vps 'chmod 600 ~/MMM/*.env'
scp deploy/vps/caddy/Caddyfile mmm-vps:.config/caddy/Caddyfile
scp deploy/vps/cloudflared/config.yml mmm-vps:.cloudflared/config.yml
scp -r deploy/vps/systemd/* mmm-vps-root:/etc/systemd/system/
ssh mmm-vps-root 'systemctl daemon-reload && systemctl enable --now mmm-caddy mmm-tunnel mmm-production mmm-pr-sync.timer mmm-pr-sync-mm.timer'
```

Paths assume user `lucas` and `/home/lucas/MMM`; on another host, change them in every file. Refresh these copies after editing the live files.
