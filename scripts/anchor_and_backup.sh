#!/usr/bin/env bash
# Encrypted off-VM backup + optional signed git anchor for ledger & hypothesis registry (#14, #19).
# Usage:
#   BACKUP_PASSPHRASE="your-strong-passphrase" ./scripts/anchor_and_backup.sh /path/to/backup_dir
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${1:-${ROOT}/backups}"
STAMP="$(date +%Y-%m-%d_%H%M%S)"
mkdir -p "${OUT_DIR}"

ARCHIVE="${OUT_DIR}/nsepipe_state_${STAMP}.tar.gz"
tar -czf "${ARCHIVE}" -C "${ROOT}" ledger research/hypotheses config/config.yaml

if [[ -n "${BACKUP_PASSPHRASE:-}" ]]; then
  openssl enc -aes-256-cbc -pbkdf2 -salt -in "${ARCHIVE}" -out "${ARCHIVE}.enc" -pass env:BACKUP_PASSPHRASE
  rm -f "${ARCHIVE}"
  echo "Encrypted backup written: ${ARCHIVE}.enc"
else
  echo "Backup written (set BACKUP_PASSPHRASE to encrypt): ${ARCHIVE}"
fi

# Verify hash chain integrity before anchoring
PYTHONPATH="${ROOT}/src" python3 -m nsepipe.cli registry >/dev/null
echo "Registry hash-chain verified."
