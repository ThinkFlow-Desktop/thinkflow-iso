#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate a local, calendar-free 14-day agenda for Conky."""

import json
import pathlib
from datetime import date, timedelta


WEEKDAYS = ("SEN", "SEL", "RAB", "KAM", "JUM", "SAB", "MIN")
MONTHS = (
    "", "JAN", "FEB", "MAR", "APR", "MEI", "JUN",
    "JUL", "AGU", "SEP", "OKT", "NOV", "DES",
)


def _theme_vars() -> dict:
    cfg = pathlib.Path(__file__).resolve().parent / "theme_vars.json"
    try:
        return json.loads(cfg.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def agenda_lines(today: date | None = None, days: int = 14) -> list[tuple[str, str]]:
    if days < 1:
        raise ValueError("days must be positive")
    today = today or date.today()
    colors = _theme_vars().get("colors", {})
    accent = colors.get("accent", "#E2231A")
    weekend = colors.get("weekend", "#8A8A8E")
    text = colors.get("text", "#F2F2F2")
    rows = []
    for offset in range(days):
        current = today + timedelta(days=offset)
        prefix = "▸ " if offset == 0 else "  "
        label = f"{prefix}{WEEKDAYS[current.weekday()]:<3} {current.day:02d} {MONTHS[current.month]:<3}"
        color = accent if offset == 0 else weekend if current.weekday() >= 5 else text
        rows.append((label, color))
    return rows


def format_agenda(today: date | None = None, days: int = 14) -> str:
    vars_data = _theme_vars()
    font = vars_data.get("font_family", "JetBrains Mono")
    body_pt = int(vars_data.get("body_size_pt", 9))
    lines = []
    for idx, (label, color) in enumerate(agenda_lines(today, days)):
        if idx == 0:
            lines.append(f"${{font {font}:bold:size={body_pt}}}${{color {color}}}{label}${{color}}${{font}}")
        else:
            lines.append(f"${{color {color}}}{label}${{color}}")
    return "\n${voffset 3}".join(lines)


if __name__ == "__main__":
    print(format_agenda())
