#!/usr/bin/env bash
# Cloud-init bootstrap for the bounded session-one CPU model trial.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

cat > /etc/systemd/system/cloudfinal-trial-stop.service <<'EOF'
[Unit]
Description=Stop the CloudFinal trial host after its time allowance

[Service]
Type=oneshot
ExecStart=/usr/bin/systemctl poweroff
EOF

cat > /etc/systemd/system/cloudfinal-trial-stop.timer <<'EOF'
[Unit]
Description=Limit each CloudFinal trial boot to two hours

[Timer]
OnBootSec=2h
AccuracySec=30s
Unit=cloudfinal-trial-stop.service

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now cloudfinal-trial-stop.timer

apt-get -o Acquire::Retries=3 update
apt-get -o Acquire::Retries=3 install -y docker.io python3 curl ca-certificates jq tmux
systemctl enable --now docker

# No AWS role, model key, application password, or other secret is embedded here.
install -d -m 0755 /opt/cloud-final-proof
touch /var/lib/cloud-final-bootstrap-complete
