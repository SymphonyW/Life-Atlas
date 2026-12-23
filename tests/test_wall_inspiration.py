from dataclasses import replace
from itertools import product

from movie_wall import (
    ARRANGEMENT_ORDER, PRESETS, WallStyle, layout_wall,
)
from wall_inspiration import inspiration_styles


def test_inspiration_returns_three_distinct_styles_different_from_current():
    current = replace(PRESETS['reel_film'], width=2400, fit='contain')
    for seed in range(12):
        proposals = inspiration_styles(current, seed=seed)
        assert len(proposals) == 3
        assert len(set(proposals)) == 3
        assert current not in proposals
        assert len({style.arrangement for style in proposals}) == 3
        for style in proposals:
            assert style == style.normalized()
            assert style.arrangement in ARRANGEMENT_ORDER
            assert style.width == current.width
            assert style.fit == current.fit
            assert 2 <= style.columns <= 8
            assert 0 <= style.frame <= 24
            assert 0 <= style.radius <= 36
            layout = layout_wall(style, 9)
            assert len(layout.slots) == 9

    # The current arrangement is tried last when other compositions exist.
    assert all(
        style.arrangement != current.arrangement
        for seed in range(6)
        for style in inspiration_styles(current, seed=seed)
    )


def test_inspiration_locks_are_always_honoured():
    cases = (
        PRESETS['black_wall'],
        PRESETS['salon_light'],
        replace(PRESETS['spotlight_noir'], width=3200, fit='contain'),
        WallStyle(columns=3, ratio='16:9', theme='white', gap=44, margin=92,
                  frame=16, radius=14, width=2400, fit='contain',
                  arrangement='hero'),
    )
    for current, flags in product(cases, product((False, True), repeat=3)):
        keep_arrangement, keep_ratio, keep_theme = flags
        for seed in (1, 7):
            proposals = inspiration_styles(
                current, limit=3, seed=seed,
                keep_arrangement=keep_arrangement,
                keep_ratio=keep_ratio,
                keep_theme=keep_theme,
            )
            assert len(proposals) == 3
            assert len(set(proposals)) == 3
            for style in proposals:
                assert style != current
                assert style.width == current.width
                assert style.fit == current.fit
                if keep_arrangement:
                    assert style.arrangement == current.arrangement
                    assert style.columns == current.columns
                if keep_ratio:
                    assert style.ratio == current.ratio
                if keep_theme:
                    assert style.theme == current.theme


def test_inspiration_can_start_a_fresh_batch_after_exclusions():
    current = PRESETS['black_wall']
    first = inspiration_styles(current, seed=10)
    second = inspiration_styles(current, seed=11, exclude=first)
    assert len(second) == 3
    assert not set(first) & set(second)

    # If an exclusion list covers the whole pool, valid proposals are still
    # returned (a refresh should never leave the dialog with fewer than 3 cards).
    locked_current = replace(current, arrangement='grid')
    everything = inspiration_styles(
        locked_current, limit=1000, seed=5, keep_arrangement=True,
        keep_ratio=True, keep_theme=True,
    )
    assert len(everything) > 3
    fallback = inspiration_styles(
        locked_current, limit=3, seed=5, keep_arrangement=True,
        keep_ratio=True, keep_theme=True, exclude=everything,
    )
    assert len(fallback) == 3
    assert len(set(fallback)) == 3
    assert locked_current not in fallback


def test_inspiration_is_deterministic_and_exports_honor_all_locks():
    current = PRESETS['black_wall']
    assert inspiration_styles(current, seed=42) == inspiration_styles(current, seed=42)
    assert inspiration_styles(current, seed=42) != inspiration_styles(current, seed=43)

    locked = inspiration_styles(
        current, seed=9,
        keep_arrangement=True, keep_ratio=True, keep_theme=True,
    )
    assert len(locked) == 3
    for style in locked:
        assert style.arrangement == current.arrangement == 'grid'
        assert style.ratio == current.ratio == '1:1'
        assert style.theme == current.theme == 'black'
        assert style.columns == current.columns == 6
        assert style.width == current.width == 1600
        assert style.fit == current.fit == 'crop'
        assert (style.gap, style.margin, style.frame, style.radius) != (
            current.gap, current.margin, current.frame, current.radius,
        )
