"""Small, tasteful style generator for the wall's "inspiration swap" feature.

The generator does not touch the collection order or the source images. It
only proposes complete :class:`WallStyle` combinations built from curated
theme/ratio recipes and a handful of breathing-room variations. Locks let the
caller keep the parts they already like while everything else is fair game.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import random
from typing import Collection

from movie_wall import (
    ARRANGEMENT_ORDER, PRESETS, WallStyle,
)


@dataclass(frozen=True)
class _Recipe:
    arrangement: str
    theme: str
    ratio: str
    columns: int
    gap: int
    margin: int
    frame: int
    radius: int = 0


_RECIPES: tuple[_Recipe, ...] = (
    # Classic grid: tighter on black, airier on white.
    _Recipe('grid', 'black', '1:1', 6, 16, 38, 8, 0),
    _Recipe('grid', 'black', '2:3', 6, 14, 32, 7, 0),
    _Recipe('grid', 'black', '3:4', 5, 20, 40, 9, 0),
    _Recipe('grid', 'black', '4:5', 5, 18, 38, 8, 0),
    _Recipe('grid', 'black', '16:9', 4, 22, 44, 7, 0),
    _Recipe('grid', 'white', '1:1', 6, 22, 52, 10, 2),
    _Recipe('grid', 'white', '2:3', 6, 18, 48, 10, 2),
    _Recipe('grid', 'white', '3:4', 4, 30, 64, 12, 2),
    _Recipe('grid', 'white', '4:5', 5, 24, 56, 10, 2),
    _Recipe('grid', 'white', '16:9', 4, 26, 52, 8, 2),
    # Hero mosaic: the lead frame needs a little more air around white walls.
    _Recipe('hero', 'black', '1:1', 6, 18, 44, 10, 0),
    _Recipe('hero', 'black', '2:3', 6, 16, 38, 9, 0),
    _Recipe('hero', 'black', '3:4', 6, 18, 40, 9, 0),
    _Recipe('hero', 'black', '4:5', 6, 16, 36, 8, 0),
    _Recipe('hero', 'black', '16:9', 6, 20, 40, 8, 0),
    _Recipe('hero', 'white', '1:1', 6, 24, 52, 8, 2),
    _Recipe('hero', 'white', '2:3', 6, 22, 48, 10, 2),
    _Recipe('hero', 'white', '3:4', 6, 26, 54, 10, 2),
    _Recipe('hero', 'white', '4:5', 6, 22, 50, 8, 2),
    _Recipe('hero', 'white', '16:9', 6, 26, 48, 8, 2),
    # Salon: generous breathing room, a little softer on white.
    _Recipe('salon', 'black', '1:1', 6, 18, 44, 9, 0),
    _Recipe('salon', 'black', '2:3', 6, 16, 38, 8, 0),
    _Recipe('salon', 'black', '3:4', 6, 18, 40, 9, 0),
    _Recipe('salon', 'black', '4:5', 6, 16, 38, 8, 0),
    _Recipe('salon', 'black', '16:9', 6, 20, 42, 8, 0),
    _Recipe('salon', 'white', '1:1', 6, 26, 58, 10, 4),
    _Recipe('salon', 'white', '2:3', 6, 24, 54, 10, 2),
    _Recipe('salon', 'white', '3:4', 6, 28, 64, 10, 2),
    _Recipe('salon', 'white', '4:5', 6, 22, 62, 10, 0),
    _Recipe('salon', 'white', '16:9', 6, 26, 56, 8, 2),
    # Spotlight: a touch denser so the centrepiece stays dominant.
    _Recipe('spotlight', 'black', '1:1', 6, 16, 48, 10, 0),
    _Recipe('spotlight', 'black', '2:3', 6, 14, 38, 8, 0),
    _Recipe('spotlight', 'black', '3:4', 6, 16, 40, 9, 0),
    _Recipe('spotlight', 'black', '4:5', 6, 14, 36, 8, 0),
    _Recipe('spotlight', 'black', '16:9', 6, 18, 42, 8, 0),
    _Recipe('spotlight', 'white', '1:1', 6, 22, 54, 10, 6),
    _Recipe('spotlight', 'white', '2:3', 6, 20, 48, 10, 2),
    _Recipe('spotlight', 'white', '3:4', 6, 24, 56, 10, 2),
    _Recipe('spotlight', 'white', '4:5', 6, 22, 52, 8, 2),
    _Recipe('spotlight', 'white', '16:9', 6, 24, 50, 8, 2),
    # Reel: compact rows read best with a little extra gap between strips.
    _Recipe('reel', 'white', '1:1', 6, 18, 44, 10, 0),
    _Recipe('reel', 'white', '2:3', 6, 16, 40, 9, 0),
    _Recipe('reel', 'white', '3:4', 6, 20, 46, 9, 2),
    _Recipe('reel', 'white', '4:5', 6, 18, 44, 8, 0),
    _Recipe('reel', 'white', '16:9', 6, 22, 50, 8, 0),
    _Recipe('reel', 'black', '1:1', 6, 20, 48, 9, 0),
    _Recipe('reel', 'black', '2:3', 6, 18, 42, 8, 0),
    _Recipe('reel', 'black', '3:4', 6, 20, 44, 9, 0),
    _Recipe('reel', 'black', '4:5', 6, 18, 40, 8, 0),
    _Recipe('reel', 'black', '16:9', 6, 24, 50, 8, 0),
)

# Small, coherent changes to breathing room. Applied to curated recipes they
# make enough distinct editions to keep "换一批" fresh even when everything
# except spacing has been locked.
_SPACING_VARIANTS: tuple[tuple[int, int, int, int], ...] = (
    (6, 8, 2, 2),
    (-4, -8, -2, 0),
    (4, -2, 4, 0),
    (-2, 10, 0, 4),
    (10, 4, -2, 0),
    (-6, 6, 2, 0),
    (8, 16, 2, 6),
    (2, -10, -4, 2),
)

_PRESET_STYLES = frozenset(PRESETS.values())


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def _adapt(recipe: _Recipe, current: WallStyle, keep_arrangement: bool,
           keep_ratio: bool, keep_theme: bool) -> WallStyle:
    arrangement = current.arrangement if keep_arrangement else recipe.arrangement
    return WallStyle(
        columns=current.columns if keep_arrangement else recipe.columns,
        ratio=current.ratio if keep_ratio else recipe.ratio,
        gap=recipe.gap,
        margin=recipe.margin,
        frame=recipe.frame,
        radius=recipe.radius,
        width=current.width,
        theme=current.theme if keep_theme else recipe.theme,
        fit=current.fit,
        arrangement=arrangement,
    ).normalized()


def _candidate_styles(current: WallStyle, keep_arrangement: bool,
                      keep_ratio: bool, keep_theme: bool) -> list[WallStyle]:
    candidates: list[WallStyle] = []
    for recipe in _RECIPES:
        base = _adapt(recipe, current, keep_arrangement, keep_ratio, keep_theme)
        candidates.append(base)
        for dg, dm, df, dr in _SPACING_VARIANTS:
            candidates.append(replace(
                base,
                gap=_clamp(base.gap + dg, 4, 64),
                margin=_clamp(base.margin + dm, 20, 160),
                frame=_clamp(base.frame + df, 0, 24),
                radius=_clamp(base.radius + dr, 0, 36),
            ).normalized())
    return list(dict.fromkeys(candidates))


def _pick_diverse(group: list[WallStyle], chosen: list[WallStyle],
                  current: WallStyle, rng: random.Random) -> WallStyle:
    """Pick the next edition with a mild bias toward fresh themes and ratios."""
    chosen_themes = {style.theme for style in chosen}
    chosen_ratios = {style.ratio for style in chosen}

    def score(style: WallStyle) -> float:
        result = rng.random() * 0.35
        if style.theme not in chosen_themes:
            result += 3.0
        if style.ratio not in chosen_ratios:
            result += 2.0
        if style.theme != current.theme:
            result += 0.8
        if style.ratio != current.ratio:
            result += 0.6
        if style in _PRESET_STYLES:
            result -= 0.35  # Prefer fresh combinations over re-serving a preset.
        return result

    return max(group, key=score)


def inspiration_styles(
    current: WallStyle,
    *,
    limit: int = 3,
    seed: int | None = None,
    keep_arrangement: bool = False,
    keep_ratio: bool = False,
    keep_theme: bool = False,
    exclude: Collection[WallStyle] = (),
) -> list[WallStyle]:
    """Return up to ``limit`` distinct wall styles honouring the requested locks.

    Always keeps the current export width and ``fit`` mode. Unless
    ``keep_arrangement`` is set, each proposal uses a different composition;
    the current arrangement is tried last so every batch feels like a real
    change. Styles in ``exclude`` are skipped when enough alternatives exist.
    """
    current = current.normalized()
    limit = max(1, int(limit))
    rng = random.Random(seed)
    candidates = _candidate_styles(
        current, keep_arrangement, keep_ratio, keep_theme,
    )
    blocked = set(exclude)
    available = [style for style in candidates
                 if style != current and style not in blocked]
    if len(available) < limit:
        available = [style for style in candidates if style != current]
    if len(available) < limit:
        available = list(candidates)

    groups: dict[str, list[WallStyle]] = {}
    for style in available:
        groups.setdefault(style.arrangement, []).append(style)

    chosen: list[WallStyle] = []
    if keep_arrangement:
        group_name = current.arrangement
        for _ in range(limit):
            group = [style for style in groups.get(group_name, [])
                     if style not in chosen]
            if not group:
                break
            chosen.append(_pick_diverse(group, chosen, current, rng))
    else:
        names = [name for name in ARRANGEMENT_ORDER
                 if name in groups and name != current.arrangement]
        rng.shuffle(names)
        if current.arrangement in groups:
            names.append(current.arrangement)
        for name in names[:limit]:
            group = [style for style in groups[name] if style not in chosen]
            if group:
                chosen.append(_pick_diverse(group, chosen, current, rng))
        # Very heavy exclusion lists can leave fewer than ``limit`` groups.
        while len(chosen) < limit:
            remaining = [style for style in available if style not in chosen]
            if not remaining:
                break
            chosen.append(_pick_diverse(remaining, chosen, current, rng))
    return chosen[:limit]
