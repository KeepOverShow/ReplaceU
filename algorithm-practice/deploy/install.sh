#!/bin/bash
set -euo pipefail
id algorithm-practice >/dev/null 2>&1 || useradd --system --home /nonexistent --shell /usr/sbin/nologin algorithm-practice
usermod -a -G docker algorithm-practice
install -d -m 755 /opt/algorithm-practice
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
tar -xzf /tmp/algorithm-practice-release.tgz -C "$stage"
cp -a "$stage"/. /opt/algorithm-practice/
chmod 755 /opt/algorithm-practice
chown -R root:root /opt/algorithm-practice
cat > /etc/systemd/system/algorithm-practice.service <<'EOF'
[Unit]
Description=Algorithm practice site
After=network.target docker.service
Requires=docker.service
[Service]
User=algorithm-practice
SupplementaryGroups=docker
WorkingDirectory=/opt/algorithm-practice
StateDirectory=algorithm-practice
Environment=PRACTICE_STATE_DIR=/var/lib/algorithm-practice
EnvironmentFile=/etc/replaceu-course-auth.env
Environment=PRACTICE_ORIGINS=https://showmax.cloud,https://www.showmax.cloud
Environment=PRACTICE_GO_IMAGE=public.ecr.aws/docker/library/golang:1.23-bookworm
ExecStart=/usr/bin/python3 /opt/algorithm-practice/server.py
Restart=on-failure
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/tmp
ProtectHome=true
MemoryMax=160M
TasksMax=64
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now algorithm-practice
systemctl restart algorithm-practice
candidate=$(mktemp)
python3 - "$candidate" <<'PY'
from pathlib import Path
import sys
p=Path('/etc/caddy/Caddyfile');s=p.read_text();marker='\t@courseRoot path /course\n';new='\t@algorithmsRoot path /algorithms\n\tredir @algorithmsRoot /algorithms/ 308\n\thandle_path /algorithms/* {\n\t\treverse_proxy 127.0.0.1:18910\n\t}\n'
if '@algorithmsRoot path /algorithms' not in s:
 assert s.count(marker)==1
 s=s.replace(marker,new+marker,1)
Path(sys.argv[1]).write_text(s)
PY
caddy validate --adapter caddyfile --config "$candidate" >/dev/null
cp -p /etc/caddy/Caddyfile /etc/caddy/Caddyfile.before-algorithm-practice
install -m 644 "$candidate" /etc/caddy/Caddyfile
rm -f "$candidate"
systemctl reload caddy
systemctl is-active algorithm-practice caddy hami-course
