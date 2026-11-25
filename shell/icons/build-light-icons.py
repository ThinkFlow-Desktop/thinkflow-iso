#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate FlowMint-Light icon theme (inherits FlowMint apps + crisp dark-on-light status & logo icons)."""

import pathlib
import sys

INDEX_THEME = """[Icon Theme]
Name=FlowMint-Light
Comment=FlowMint Light icon theme with dark-on-light top bar status icons
Inherits=FlowMint,Mint-Y,Adwaita
Directories=scalable/status,scalable/apps,scalable/places

[scalable/status]
Context=Status
Size=24
MinSize=16
MaxSize=64
Type=Scalable

[scalable/apps]
Context=Applications
Size=48
MinSize=16
MaxSize=256
Type=Scalable

[scalable/places]
Context=Places
Size=48
MinSize=16
MaxSize=256
Type=Scalable
"""

LIGHT_LOGO_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<!-- SPDX-License-Identifier: GPL-3.0-or-later -->
<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">
  <rect x="4" y="4" width="56" height="56" rx="14" fill="#FFFFFF" stroke="rgba(24,24,31,0.16)" stroke-width="2"/>
  <path d="M20 16h24v7.5H28.5v7.5H41v7.2H28.5V48H20V16z" fill="#18181F"/>
  <circle cx="43.5" cy="43.5" r="5.5" fill="#E2231A"/>
</svg>
"""


def bat_svg_light(pct: int, charging: bool = False) -> str:
    fill_w = max(0.0, min(14.0, 14.0 * pct / 100.0))
    fill_color = "#E2231A" if pct <= 20 else ("#059669" if charging else "#18181F")
    bar = f'<rect x="3.8" y="7.8" width="{fill_w:.1f}" height="8.4" rx="1.5" fill="{fill_color}"/>' if fill_w > 0 else ""
    bolt = '<path d="M12.2 5.2L8.4 12.2h3.1l-1.1 6.6 4.4-7.4h-3.1l.5-6.2z" fill="#E2231A" stroke="#FFFFFF" stroke-width="0.9" stroke-linejoin="round"/>' if charging else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">
  <rect x="2" y="6" width="17.6" height="12" rx="2.8" fill="rgba(24,24,31,0.08)" stroke="#18181F" stroke-width="1.6"/>
  <rect x="20.6" y="9.4" width="1.9" height="5.2" rx="0.9" fill="#18181F"/>
  {bar}
  {bolt}
</svg>
"""


def build_light_icons(out_dir: pathlib.Path) -> pathlib.Path:
    status_dir = out_dir / "scalable/status"
    apps_dir = out_dir / "scalable/apps"
    places_dir = out_dir / "scalable/places"
    for d in (status_dir, apps_dir, places_dir):
        d.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.theme").write_text(INDEX_THEME, encoding="utf-8")

    # Light-mode FlowMint logo (dark F + Red Dot)
    for dst in (
        apps_dir / "distributor-logo.svg",
        apps_dir / "start-here.svg",
        places_dir / "start-here.svg",
        places_dir / "start-here-symbolic.svg",
    ):
        dst.write_text(LIGHT_LOGO_SVG, encoding="utf-8")

    # Dark-on-light horizontal Windows-style battery icons
    named = {
        "battery-empty": (0, False),
        "battery-caution": (10, False),
        "battery-low": (25, False),
        "battery-good": (65, False),
        "battery-full": (100, False),
        "battery-full-charged": (100, True),
        "battery-empty-charging": (10, True),
        "battery-caution-charging": (15, True),
        "battery-low-charging": (30, True),
        "battery-good-charging": (65, True),
        "battery-full-charging": (100, True),
        "battery-missing": (0, False),
        "ac-adapter": (100, True),
    }
    for k, (p, c) in named.items():
        svg = bat_svg_light(p, c)
        (status_dir / f"{k}.svg").write_text(svg, encoding="utf-8")
        (status_dir / f"{k}-symbolic.svg").write_text(svg, encoding="utf-8")

    for lvl in range(0, 101, 10):
        for chg in (False, True):
            suf = "-charging" if chg else ""
            svg = bat_svg_light(lvl, chg)
            (status_dir / f"battery-level-{lvl}{suf}.svg").write_text(svg, encoding="utf-8")
            (status_dir / f"battery-level-{lvl}{suf}-symbolic.svg").write_text(svg, encoding="utf-8")
    return out_dir


if __name__ == "__main__":
    target = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else (pathlib.Path.home() / ".local/share/icons/FlowMint-Light")
    build_light_icons(target)
    print(f"Generated FlowMint-Light icon theme in {target}")
