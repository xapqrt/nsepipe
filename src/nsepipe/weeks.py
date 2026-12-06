"""One definition of 'the week', shared by the backtest, the live run and the ledger.

A week is a pandas W-FRI period (Saturday..Friday). Weekend special sessions
(Budget Saturdays, Muhurat Sundays) therefore belong to the FOLLOWING Friday's week,
so they can never create a second decision inside one week.
"""
from __future__ import annotations

import pandas as pd


def week_key(d) -> str:
    return str(pd.Timestamp(d).to_period("W-FRI"))
