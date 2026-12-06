#!/usr/bin/env bash
# Zero-trust outbound egress allowlist for Fo's host/container (#36).
# Permits outbound HTTPS ONLY to official Indian market data endpoints.
# Run as root on the container/VM host if enforcing kernel-level egress filtering.
# NOTE: CDN-backed hosts rotate IPs; re-run this daily (e.g. from cron) or prefer a DNS-aware proxy.
# `pip install` needs pypi.org + files.pythonhosted.org: install BEFORE enabling the chain.
set -euo pipefail

ALLOWED_DOMAINS=(
  # market data
  "api.mfapi.in"
  "portal.amfiindia.com"
  "www.amfiindia.com"
  "nsearchives.nseindia.com"
  "archives.nseindia.com"
  "www.nseindia.com"
  "query1.finance.yahoo.com"
  "query2.finance.yahoo.com"
  "fc.yahoo.com"
  # news feeds (veto-only, sanitised)
  "news.google.com"
  "economictimes.indiatimes.com"
  "www.moneycontrol.com"
  # optional: repo anchoring of ledger/registry, and your digest webhook host if you set one
  "github.com"
)

echo "Resolving allowed market-data egress IPs..."
iptables -N NSEPIPE_EGRESS 2>/dev/null || iptables -F NSEPIPE_EGRESS
iptables -A NSEPIPE_EGRESS -o lo -j ACCEPT
iptables -A NSEPIPE_EGRESS -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -A NSEPIPE_EGRESS -p udp --dport 53 -j ACCEPT

for dom in "${ALLOWED_DOMAINS[@]}"; do
  for ip in $(getent ahostsv4 "$dom" | awk '{print $1}' | sort -u); do
    iptables -A NSEPIPE_EGRESS -p tcp -d "$ip" --dport 443 -j ACCEPT
    echo "  ALLOW 443 -> $dom ($ip)"
  done
done

iptables -A NSEPIPE_EGRESS -j REJECT --reject-with icmp-port-unreachable
echo "NSEPIPE_EGRESS chain ready. Attach to OUTPUT for Fo's UID to enforce."
