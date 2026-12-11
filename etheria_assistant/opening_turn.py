"""Estimate first action from the battle snapshot and opening turn effects."""
from dataclasses import dataclass
from fractions import Fraction
from math import isfinite


# Base and reserved appearance mappings for the supported characters.
FREYA_IDS = frozenset((31251, 31252, 31253))
DIZZY_IDS = frozenset((32901, 32902))
DREAMGUIDE_PULL = 4


@dataclass(frozen=True)
class OpeningUnit:
    team: str
    unit: dict
    speed: Fraction | None
    advance: int
    effects: tuple[tuple[str, int], ...] = ()

    @property
    def advance_description(self):
        return '\n'.join(f'{label} · +{points} 个百分点' for label, points in self.effects)

    @property
    def arrival(self):
        return (100 - self.advance) / self.speed if self.speed else None


def has_active_matrix(unit, name, points):
    manual = (unit.get('manual') or {}).get('matrices')
    if manual is not None:
        return any(item['name'] == name and (item.get('points') or 0) >= points for item in manual)
    return any(item['name'] == name and (item.get('threshold') or 0) >= points
               and item.get('confidence') in ('已对照样本', '用户映射')
               for item in unit.get('matrix_effects_candidates', ()))


def has_opening_bulwark(unit):
    return has_active_matrix(unit, '戍卫', 8)


def opening_units(teams):
    rows = []
    for team, units in teams.items():
        has_freya = any(unit['hero_id'] in FREYA_IDS for unit in units)
        for unit in units:
            speed = (unit.get('stats') or {}).get('speed')
            speed = (Fraction(str(speed))
                     if isinstance(speed, (int, float)) and not isinstance(speed, bool)
                     and isfinite(speed) and speed >= 0 else None)
            hero_id = unit['hero_id']
            effects = []
            if hero_id in DIZZY_IDS:
                effects.append(('迪兹开场自拉', 25))
            if has_freya:
                points = DREAMGUIDE_PULL * (2 if hero_id in FREYA_IDS else 1)
                effects.append(('开场梦寐触发梦引', points))
                if has_opening_bulwark(unit):
                    effects.append(('戍卫触发梦引', points))
            rows.append(OpeningUnit(team, unit, speed, sum(points for _, points in effects), tuple(effects)))
    return rows


def first_arrival(rows):
    if not rows or any(row.speed is None for row in rows):
        return None
    return min((row.arrival for row in rows if row.speed), default=None)
