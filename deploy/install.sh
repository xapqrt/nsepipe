#!/usr/bin/env bash
# Install nsepipe on a fresh Linux VM (Ubuntu/Debian, 2-4 vCPU, no GPU).
# Usage: bash deploy/install.sh            (installs into the current repo checkout)
# Creates a venv, installs the package, installs
# systemd user timers that catch up after the VM sleeps (Persistent=true), then
# runs fetch + backtest (the gate runs the firewall test-suite) + the first plan.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -e ".[dev]"

UNIT_DIR="$HOME/.config/systemd/user"
mkdir -p "$UNIT_DIR"
cat > "$UNIT_DIR/nsepipe-run.service" <<EOF
[Unit]
Description=nsepipe fetch+analyze+report (research only, never places orders)
[Service]
Type=oneshot
WorkingDirectory=$REPO
ExecStart=$REPO/.venv/bin/nsepipe run
Nice=10
TimeoutStartSec=2h
EOF
cat > "$UNIT_DIR/nsepipe-run.timer" <<EOF
[Unit]
Description=nsepipe 4x per trading day (IST)
[Timer]
# 08:45 pre-open (ADRs, news), 12:30, 16:30 after close (official on Fridays), 21:30 (late NSE files)
OnCalendar=Mon..Sat *-*-* 08:45:00 Asia/Kolkata
OnCalendar=Mon..Fri *-*-* 12:30:00 Asia/Kolkata
OnCalendar=Mon..Fri *-*-* 16:30:00 Asia/Kolkata
OnCalendar=Mon..Fri *-*-* 21:30:00 Asia/Kolkata
Persistent=true
RandomizedDelaySec=300
[Install]
WantedBy=timers.target
EOF
cat > "$UNIT_DIR/nsepipe-gate.service" <<EOF
[Unit]
Description=nsepipe monthly backtest gate re-validation
[Service]
Type=oneshot
WorkingDirectory=$REPO
ExecStart=$REPO/.venv/bin/nsepipe backtest
Nice=15
TimeoutStartSec=4h
EOF
cat > "$UNIT_DIR/nsepipe-gate.timer" <<EOF
[Unit]
Description=nsepipe gate on the first Saturday of each month
[Timer]
OnCalendar=Sat *-*-01..07 10:00:00 Asia/Kolkata
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload
cat > "$UNIT_DIR/nsepipe-weekly-audit.service" <<EOF
[Unit]
Description=nsepipe Sunday executive drift audit & encrypted ledger backup
[Service]
Type=oneshot
WorkingDirectory=$REPO
ExecStart=/usr/bin/env bash -c '$REPO/.venv/bin/nsepipe weekly-audit && $REPO/scripts/anchor_and_backup.sh'
Nice=10
TimeoutStartSec=30m
EOF
cat > "$UNIT_DIR/nsepipe-weekly-audit.timer" <<EOF
[Unit]
Description=nsepipe Sunday 18:00 IST audit & backup
[Timer]
OnCalendar=Sun *-*-* 18:00:00 Asia/Kolkata
Persistent=true
[Install]
WantedBy=timers.target
EOF
cat > "$UNIT_DIR/nsepipe-worker.service" <<UNIT
[Unit]
Description=nsepipe always-on research worker (fetch, sort, settle, check; never trades)
After=network-online.target
[Service]
WorkingDirectory=$REPO
ExecStart=$REPO/.venv/bin/nsepipe worker
Restart=always
RestartSec=60
Nice=15
CPUQuota=60%
[Install]
WantedBy=default.target
UNIT
systemctl --user daemon-reload
systemctl --user enable --now nsepipe-worker.service
systemctl --user enable --now nsepipe-run.timer nsepipe-gate.timer nsepipe-weekly-audit.timer
loginctl enable-linger "$USER" 2>/dev/null || true   # keep user timers alive without a login session
echo "First run: downloading 2012->today (~15 min), then the gate (~5 min)."
.venv/bin/nsepipe fetch
.venv/bin/nsepipe backtest
.venv/bin/nsepipe run
echo "Done. Read reports/latest/recommendation.md"
