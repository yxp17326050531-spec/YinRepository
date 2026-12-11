"""Action-meter effects for selected combat shells in the SS7 model."""

from dataclasses import dataclass, replace
from fractions import Fraction


PULL_SHELLS = ('灯塔', '千兆字节', '胡狼卫士', '死神脚步', '萤灯使者')


@dataclass(frozen=True)
class ShellCondition:
    target: int | None = None
    damage_percent: Fraction = Fraction(0)
    resisted: bool = False


def known_turn_shell(unit):
    manual = (unit.get('manual') or {}).get('shell')
    if manual is not None:
        return manual if manual in PULL_SHELLS else ''
    confirmed = {entry['name'] for entry in unit.get('shells', ())
                 if entry.get('confidence') in ('已对照样本', '用户映射')}
    if len(confirmed) == 1:
        name = next(iter(confirmed))
        return name if name in PULL_SHELLS else ''
    return ''


def jackal_followup(runners, actor, condition, impacts, pull):
    unit = runners[actor]
    if unit.shell != '胡狼卫士' or unit.shell_cooldown or condition.target is None:
        return False
    target = condition.target
    if not 0 <= target < len(runners) or runners[target].team == unit.team:
        raise ValueError('胡狼卫士需要指定敌方追击目标')
    count, _ = impacts.get(target, (0, False))
    impacts[target] = (count + 1, True)
    runners[actor] = replace(unit, speed_up_turns=3 if unit.shell_awakened else 2, shell_cooldown=3)
    pull('胡狼卫士', actor, 25)
    return True


def resolve_shells(runners, actor, conditions, impacts, pull):
    acting_team = runners[actor].team
    for index, unit in enumerate(runners):
        if unit.team == acting_team:
            continue
        condition = conditions.get(index, ShellCondition())
        if unit.shell == '千兆字节':
            count = unit.shell_count + 1
            runners[index] = replace(unit, shell_count=count % 3)
            if count >= 3:
                pull('千兆字节 · 敌方累计行动 3 次', index, 35 if unit.shell_awakened else 30)
        elif unit.shell == '死神脚步' and condition.resisted:
            pull('死神脚步 · 抵抗减益', index, 40 if unit.shell_awakened else 30)
        elif unit.shell == '灯塔' and not unit.shell_cooldown and condition.damage_percent > 20:
            runners[index] = replace(unit, shell_cooldown=1)
            pull('灯塔 · 本回合累计受伤超过 20%', index, 35 if unit.shell_awakened else 25)
        elif unit.shell == '萤灯使者' and index in impacts:
            times, remaining = divmod(unit.shell_count + impacts[index][0], 3)
            runners[index] = replace(unit, shell_count=remaining)
            if times:
                other_allies = [i for i, ally in enumerate(runners) if i != index and ally.team == unit.team]
                if other_allies and condition.target not in other_allies:
                    raise ValueError(f'请为 {unit.name} 的萤灯使者指定当前生命最低的队友')
                gain = 20 if unit.shell_awakened else 10
                for _ in range(times):
                    pull('萤灯使者 · 累计受击 3 次', index, gain)
                    if other_allies:
                        pull('萤灯使者 · 当前生命最低的队友', condition.target, gain)
