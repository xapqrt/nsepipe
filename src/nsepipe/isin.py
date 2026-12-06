"""Canonical 12-character ISIN resolver for NSE equities & Direct Mutual Funds.

Prevents silent history breaks across symbol renames, mergers, and demergers.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

ISIN_RE = re.compile(r"^IN[EF0-9][0-9A-Z]{9}$")


def is_valid_isin(isin: str) -> bool:
    return bool(isin and ISIN_RE.match(str(isin).strip().upper()))


class ISINMapper:
    """Bidirectional symbol <-> canonical ISIN mapper supporting historical renames."""

    def __init__(self, sym_to_isin: dict[str, str] | None = None):
        self._s2i: dict[str, str] = {}
        self._i2s: dict[str, str] = {}
        for s, i in (sym_to_isin or {}).items():
            self.register(s, i)

    def register(self, symbol: str, isin: str, is_current: bool = True) -> None:
        s = str(symbol).strip().upper()
        i = str(isin).strip().upper()
        if not s or not is_valid_isin(i):
            return
        self._s2i[s] = i
        if is_current or i not in self._i2s:
            self._i2s[i] = s

    def register_rename(self, old_symbol: str, new_symbol: str) -> None:
        old_s, new_s = old_symbol.strip().upper(), new_symbol.strip().upper()
        isin = self._s2i.get(new_s) or self._s2i.get(old_s)
        if isin:
            self._s2i[old_s] = isin
            self._s2i[new_s] = isin
            self._i2s[isin] = new_s

    def to_isin(self, symbol: str) -> str | None:
        return self._s2i.get(str(symbol).strip().upper())

    def canonical_symbol(self, symbol_or_isin: str) -> str:
        key = str(symbol_or_isin).strip().upper()
        if is_valid_isin(key):
            return self._i2s.get(key, key)
        isin = self._s2i.get(key)
        return self._i2s.get(isin, key) if isin else key

    @classmethod
    def from_equity_csv(cls, csv_path: str | Path) -> "ISINMapper":
        df = pd.read_csv(csv_path)
        cols = {c.strip().upper(): c for c in df.columns}
        sym_col = cols.get("SYMBOL")
        isin_col = cols.get("ISIN NUMBER") or cols.get("ISIN")
        mapper = cls()
        if sym_col and isin_col:
            for s, i in zip(df[sym_col], df[isin_col]):
                mapper.register(str(s), str(i))
        return mapper
