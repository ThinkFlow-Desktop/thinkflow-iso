#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render Conky config files from the central theme_vars.json configuration."""

import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent


def load_vars(path: pathlib.Path | None = None) -> dict:
    cfg_path = path or (HERE / "theme_vars.json")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def render_configs(vars_data: dict, out_dir: pathlib.Path | None = None) -> None:
    target = out_dir or HERE
    font = vars_data["font_family"]
    clock_pt = int(vars_data["clock_size_pt"])
    body_pt = int(vars_data["body_size_pt"])
    header_pt = int(vars_data["agenda_header_size_pt"])
    margin_x = int(vars_data["edge_margin_x_px"])
    left_y = int(vars_data["left_gap_y_px"])
    media_y = int(vars_data["media_gap_y_px"])
    agenda_y = int(vars_data["agenda_gap_y_px"])
    colors = vars_data["colors"]
    text_hex = colors["text"].lstrip("#")
    label_hex = colors["label"].lstrip("#")
    accent_hex = colors["accent"]

    left_conf = f"""-- SPDX-License-Identifier: GPL-3.0-or-later
conky.config = {{
    alignment = 'top_left',
    background = false,
    border_width = 0,
    double_buffer = true,
    draw_borders = false,
    draw_graph_borders = false,
    draw_outline = false,
    draw_shades = true,
    default_color = '{text_hex}',
    color1 = '{label_hex}',
    font = '{font}:size={body_pt}',
    gap_x = {margin_x},
    gap_y = {left_y},
    minimum_width = 250,
    maximum_width = 300,
    no_buffers = true,
    own_window = true,
    own_window_argb_visual = true,
    own_window_argb_value = 0,
    own_window_class = 'FlowMintConky',
    own_window_hints = 'undecorated,below,sticky,skip_taskbar,skip_pager',
    own_window_transparent = true,
    own_window_type = 'desktop',
    update_interval = 1.0,
    use_xft = true,
    xftalpha = 0.96,
}}

conky.text = [[
${{font {font}:bold:size={clock_pt}}}${{color {accent_hex}}}${{time %H:%M}}${{color}}${{font}}
${{voffset -2}}${{font {font}:size={body_pt}}}${{color {colors['label']}}}${{execi 60 date '+%A, %d %B %Y' | tr '[:lower:]' '[:upper:]'}}${{color}}${{font}}
${{voffset 8}}${{font {font}:size={body_pt}}}${{execpi 2 python3 "$HOME/.config/flowmint/desktop/stats.py"}}${{font}}
]]
"""

    agenda_conf = f"""-- SPDX-License-Identifier: GPL-3.0-or-later
conky.config = {{
    alignment = 'top_right',
    background = false,
    border_width = 0,
    double_buffer = true,
    draw_borders = false,
    draw_graph_borders = false,
    draw_outline = false,
    draw_shades = true,
    default_color = '{text_hex}',
    color1 = '{label_hex}',
    font = '{font}:size={body_pt}',
    gap_x = {margin_x},
    gap_y = {agenda_y},
    minimum_width = 150,
    maximum_width = 185,
    no_buffers = true,
    own_window = true,
    own_window_argb_visual = true,
    own_window_argb_value = 0,
    own_window_class = 'FlowMintConky',
    own_window_hints = 'undecorated,below,sticky,skip_taskbar,skip_pager',
    own_window_transparent = true,
    own_window_type = 'desktop',
    update_interval = 60.0,
    use_xft = true,
    xftalpha = 0.96,
}}

conky.text = [[
${{font {font}:size={header_pt}}}${{color {colors['label']}}}14 HARI KE DEPAN${{color}}${{font}}
${{voffset 6}}${{font {font}:size={body_pt}}}${{execpi 300 python3 "$HOME/.config/flowmint/desktop/agenda.py"}}${{font}}
]]
"""

    media_conf = f"""-- SPDX-License-Identifier: GPL-3.0-or-later
conky.config = {{
    alignment = 'top_right',
    background = false,
    border_width = 0,
    double_buffer = true,
    draw_borders = false,
    draw_graph_borders = false,
    draw_outline = false,
    draw_shades = true,
    default_color = '{text_hex}',
    color1 = '{label_hex}',
    font = '{font}:size={body_pt}',
    gap_x = {margin_x},
    gap_y = {media_y},
    minimum_width = 320,
    maximum_width = 460,
    no_buffers = true,
    own_window = true,
    own_window_argb_visual = true,
    own_window_argb_value = 0,
    own_window_class = 'FlowMintConky',
    own_window_hints = 'undecorated,below,sticky,skip_taskbar,skip_pager',
    own_window_transparent = true,
    own_window_type = 'desktop',
    update_interval = 3.0,
    use_xft = true,
    xftalpha = 0.96,
}}

conky.text = [[
${{alignr}}${{font {font}:size={body_pt}}}${{execpi 3 python3 "$HOME/.config/flowmint/desktop/media.py"}}${{font}}
]]
"""

    (target / "left.conf").write_text(left_conf, encoding="utf-8")
    (target / "agenda.conf").write_text(agenda_conf, encoding="utf-8")
    (target / "media.conf").write_text(media_conf, encoding="utf-8")


if __name__ == "__main__":
    render_configs(load_vars())
