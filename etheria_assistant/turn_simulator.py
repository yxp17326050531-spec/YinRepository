"""Read-only turn-meter model for manually selected skill effects."""

from dataclasses import dataclass, replace
from fractions import Fraction
from math import ceil
from random import Random
from opening_turn import DREAMGUIDE_PULL, FREYA_IDS
from turn_shells import ShellCondition, jackal_followup, resolve_shells


# SS7 skill effects in percentage points. The Doki calculator is the reference
# for the step size, the optional end-of-turn advance, and Doki's skill levels.
TURN_STEP_COUNT = 45
END_TURN_STEPS = Fraction(9, 2)
SPEED_EFFECT = Fraction(3, 10)
DREAMGUIDE_LIMIT = 3
KETHOS_IDS = (32051, 32052, 32053)
NILING_IDS = (31601, 31602, 31603)
AEL_IDS = (32601, 32602, 32603)
TEAM_SPEED_SKILLS = ('moon', 'qianyu', 'luowei')
TEAM_BUFF_COUNTS = {'moon': 1, 'durand': 2, 'ael_blessing': 1, 'jack_share': 1}
SKILLS = {
    '普通行动（无跑条效果）': ('', ''),
    '自定义推拉条': ('', 'manual'),
    '多琪 · 时序跃升': ('多琪', 'doki'),
    '月夜见 · 黄金时刻（Lv5）': ('月夜见', 'moon'),
    '艾莉尔 · 天予恩宠（Lv5）': ('艾莉尔', 'ael'),
    '艾莉尔 · 咏生之祝（Lv5）': ('艾莉尔', 'ael_blessing'),
    '千羽 · 明光裁定': ('千羽', 'qianyu'),
    '络薇 · 轮回绝影': ('络薇', 'luowei'),
    '玄骐 · 游鳞掣电（行动后）': ('玄骐', 'xuan'),
    '杜兰铎 · 飞天轮舞（觉醒）': ('杜兰铎', 'durand'),
    '杜兰铎 · 刃舞（觉醒，手选命中）': ('杜兰铎', 'durand_push'),
    '幻音千明 · 颂明华（觉醒前）': ('幻音千明', 'chiaki'),
    '幻音千明 · 颂明华（觉醒）': ('幻音千明', 'chiaki_awake'),
    '幻音千明 · 琴心慧（觉醒，本轮普通行动）': ('幻音千明', 'chiaki_passive_awake'),
    '婕克·欧 · 防御指令': ('婕克欧', 'jack_share'),
    '婕克·欧 · 使魔远射': ('婕克欧', 'jack_pull'),
}


def skill_matches(name, hero):
    return hero in name.replace('·', '').replace(' ', '').replace('捷克', '婕克').replace('洛薇', '络薇')


def is_hero(unit, ids, name):
    return unit.hero_id in ids or skill_matches(unit.name, name)


def can_use_skill(unit, hero):
    return is_hero(unit, AEL_IDS, hero) if hero == '艾莉尔' else skill_matches(unit.name, hero)


@dataclass(frozen=True)
class Runner:
    name: str
    team: str
    base_speed: Fraction
    meter: Fraction = Fraction(0)
    data_flow: int = 0
    flow_speed: Fraction = Fraction(3)
    speed_up_turns: int = 0
    attack_up_turns: int = 0
    hymn_turns: int = 0
    chiaki_awakened: bool = False
    strive: bool = False
    speed_down_turns: int = 0
    shared_speed: Fraction = Fraction(0)
    share_turns: int = 0
    shell: str = ''
    shell_awakened: bool = True
    shell_count: int = 0
    shell_cooldown: int = 0
    flower_seeds: int = 0
    blossom_turns: int = 0
    hero_id: int | None = None
    blood_stacks: int = 0
    blood_cooldown: int = 0

    @property
    def speed(self):
        multiplier = 1 + SPEED_EFFECT * (bool(self.speed_up_turns) - bool(self.speed_down_turns))
        multiplier += Fraction(30 if self.blossom_turns else 6 * self.flower_seeds, 100)
        return self.base_speed * multiplier + self.data_flow * self.flow_speed + self.shared_speed * bool(self.share_turns)


def dreamguide_points(unit):
    freya = unit.hero_id in FREYA_IDS if unit.hero_id is not None else unit.name in ('芙蕾雅', '忘忧梦火·芙蕾雅')
    return DREAMGUIDE_PULL * (2 if freya else 1)


def dreamguide_teams(runners):
    return {unit.team for unit in runners if dreamguide_points(unit) == 2 * DREAMGUIDE_PULL}


def default_buff_gains(runners, actor, skill, speed_effects, *, team_speed_up=False):
    team = runners[actor].team
    if team not in dreamguide_teams(runners):
        return {}
    base = TEAM_BUFF_COUNTS.get(skill, 0) + int(team_speed_up or speed_effects and skill in TEAM_SPEED_SKILLS)
    return {index: base + int(skill == 'jack_share' and index != actor)
            for index, unit in enumerate(runners) if unit.team == team and base}


def advance_to_turn(runners, opening_speed):
    """Advance both teams to the next ready tick, retaining overflow."""
    if not runners or opening_speed <= 0 or any(unit.speed <= 0 for unit in runners):
        raise ValueError('请为每名角色填写大于 0 的速度')
    if max(unit.meter for unit in runners) >= 100:
        return runners
    steps = min(ceil((100 - unit.meter) * TURN_STEP_COUNT * opening_speed / (100 * unit.speed))
                for unit in runners)
    return advance(runners, opening_speed, steps)


def advance(runners, opening_speed, steps):
    return tuple(replace(unit, meter=unit.meter + steps * unit.speed * 100 /
                         (TURN_STEP_COUNT * opening_speed)) for unit in runners)


def ready_actors(runners):
    highest = max(unit.meter for unit in runners)
    return tuple(index for index, unit in enumerate(runners) if unit.meter == highest and highest >= 100)


def finish_turn(runners, opening_speed, *, post_tick, extra_actor=None):
    post = advance(runners, opening_speed, END_TURN_STEPS) if post_tick else runners
    return post, post if extra_actor is not None else advance_to_turn(post, opening_speed)


def intercept_next(runners, due, *, enabled):
    """Replace the selected ready turn once. The skipped runner does not act."""
    if enabled and due is not None:
        for index, unit in enumerate(runners):
            if unit.team != runners[due].team and unit.blood_stacks == 3:
                updated = list(runners)
                updated[due] = replace(runners[due], meter=Fraction(0))
                updated[index] = replace(unit, meter=runners[due].meter, blood_stacks=0, blood_cooldown=4)
                return tuple(updated), index, f'{unit.name} · 血屠 · 跳过 {runners[due].name}，行动条归零'
    return runners, None, ''


@dataclass(frozen=True)
class PlannedTurn:
    actor: int | None
    skill: str = ''
    target: int | str | None = None
    heal_crit: bool = False
    overheal: bool = False
    curtain_crit: bool = False
    points: Fraction = Fraction(0)
    team_speed_up: bool = False
    bonus_buffs: tuple[tuple[int, int], ...] = ()
    flower_targets: tuple[int, ...] = ()
    full_conditions: bool = False


@dataclass(frozen=True)
class QuickAction:
    actor: int
    title: str
    after: tuple[Runner, ...]
    ready: tuple[Runner, ...]
    frames: list
    extra_actor: int | None
    replacement_actor: int | None


def quick_frames(runners, opening_speed, team, plan, *, post_tick, kethos_enabled, seed,
                 edit_action=None, edit_interruptions=False, focus_by_frame=None):
    frames = [('开局 · 首位到线', runners)]
    turn = 0
    extra_actor = replacement = None
    for number, move in enumerate(plan, 1):
        while turn < 32:
            forced = replacement if replacement is not None else extra_actor
            ready = (forced,) if forced is not None else ready_actors(runners)
            actor = move.actor if move.actor in ready else Random(seed + turn).choice(ready)
            tie = ' · 同条分支' if len(ready) > 1 else ''
            if replacement is None:
                runners, replacement, label = intercept_next(runners, actor, enabled=kethos_enabled)
                if replacement is not None:
                    frames.append((label + tie, runners))
                    actor, extra_actor = replacement, None
            source = runners[actor]
            friendly = source.team == team
            if friendly and move.actor is not None and actor != move.actor:
                return frames, f'己方第 {number} 动由{source.name}先行动，计划是{runners[move.actor].name}。{tie}'
            skill = move.skill if friendly else ''
            title, hero = next(((label, owner) for label, (owner, key) in SKILLS.items() if key == skill),
                               (skill, ''))
            detailed = edit_action is not None and (move.full_conditions if friendly else edit_interruptions)
            if friendly and not detailed and not can_use_skill(source, hero):
                return frames, f'己方第 {number} 动由{source.name}先行动，无法使用「{title}」。'
            side = f'己方第 {number} 动' if friendly else '敌方插队'
            if detailed:
                result = edit_action(runners, actor, move if friendly else PlannedTurn(actor),
                                     extra_actor, replacement, turn, side)
                if result is None:
                    return frames, '已取消本动设置。'
                title = result.title.split(' · ', 1)[-1]
                label = f'{side} · {runners[result.actor].name} · {title}{tie}'
                frames.extend((label if name == '技能结算' else name, frame) for name, frame in result.frames)
                runners, extra_actor, replacement = result.ready, result.extra_actor, result.replacement_actor
                forced = replacement if replacement is not None else extra_actor
                if forced is not None and focus_by_frame is not None:
                    focus_by_frame[len(frames) - 1] = (forced,)
                turn += 1
                if friendly:
                    break
                continue
            allies = tuple(index for index, unit in enumerate(runners) if unit.team == team)
            buffs = {}
            if friendly:
                buffs = default_buff_gains(runners, actor, skill, True, team_speed_up=move.team_speed_up)
                for index, count in move.bonus_buffs:
                    buffs[index] = min(DREAMGUIDE_LIMIT, buffs.get(index, 0) + count)
            trace = []
            after, events = cast(
                runners, actor, skill, target=move.target if friendly else None, hits=1,
                points=move.points if friendly else 0, team_speed_up=friendly and move.team_speed_up,
                buff_gains=buffs, flower_targets=move.flower_targets if friendly else (),
                seed=seed + turn, kethos_enabled=kethos_enabled,
                trace=trace,
                extra_turn=replacement is not None or extra_actor is not None,
                reset_extra_meter=replacement is not None, replacement_turn=replacement is not None,
                heal_crits=allies if friendly and move.heal_crit else (),
                overheals=allies if friendly and move.overheal else (),
                curtain_active=friendly and move.curtain_crit, curtain_heal_crit=friendly and move.curtain_crit,
            )
            title = title.split(' · ', 1)[-1]
            dreamguide = sum(event.startswith('梦引 ·') for event in events)
            note = f' · 梦引拉条 {dreamguide} 人' if dreamguide else ''
            frames.extend([('施放前', runners), *trace])
            frames.append((f'{side} · {source.name} · {title}{tie}{note}', after))
            post, runners = finish_turn(after, opening_speed, post_tick=post_tick)
            if post_tick:
                frames.append(('回合结束 · 全场自然推进', post))
            extra_actor = replacement = None
            ready = ready_actors(runners)
            label = ' / '.join(runners[index].name for index in ready)
            frames.append((f'下一位到线 · {label}', runners))
            turn += 1
            if friendly:
                break
        else:
            return frames, '已推演 32 动，当前计划未走完。'
    forced = replacement if replacement is not None else extra_actor
    ready = (forced,) if forced is not None else ready_actors(runners)
    if replacement is None and len(ready) == 1:
        replaced, actor, label = intercept_next(runners, ready[0], enabled=kethos_enabled)
        if actor is not None:
            frames.append((label, replaced))
            ready = (actor,)
    if focus_by_frame is not None:
        focus_by_frame[len(frames) - 1] = ready
    return frames, '下一位 · ' + ' / '.join(runners[index].name for index in ready) + (
        '（并列随机）' if len(ready) > 1 else '')


def cast(runners, actor, skill, *, target=None, points=0, hits=0, level=5, passive_level=5, seed=42,
         impacts=(), extra_turn=False, reset_extra_meter=False, trace=None, shell_conditions=(),
         speed_effects=True, heal_crits=(), buff_gains=(), overheals=(), curtain_active=False,
         curtain_heal_crit=False, kethos_enabled=False, active_cast=True, replacement_turn=False,
         team_speed_up=False, flower_targets=()):
    """Resolve the selected action and return its ending state and readable events."""
    if not 0 <= actor < len(runners) or (not extra_turn and actor not in ready_actors(runners)):
        raise ValueError('请从当前可以先行动的角色中选择施法者')
    if not (1 <= level <= 5 and 1 <= passive_level <= 5):
        raise ValueError('技能等级须为 1–5')
    source = runners[actor]
    team = [index for index, unit in enumerate(runners) if unit.team == source.team]
    allies = [index for index in team if index != actor]
    impacts = dict(impacts)
    shell_conditions = dict(shell_conditions)
    buffs = default_buff_gains(runners, actor, skill, speed_effects, team_speed_up=team_speed_up)
    buffs.update(buff_gains)
    freya_teams = dreamguide_teams(runners)
    if any(not isinstance(index, int) or not 0 <= index < len(runners)
           or runners[index].team not in freya_teams or not isinstance(count, int)
           or not 0 <= count <= DREAMGUIDE_LIMIT for index, count in buffs.items()):
        raise ValueError('梦引仅对有芙蕾雅的队伍生效，每名角色每动填 0–3 次')
    heal_crits = set(heal_crits)
    overheals = set(overheals)
    flower_targets = set(flower_targets)
    if not (heal_crits | overheals | flower_targets).issubset(team):
        raise ValueError('请选择接受暴击或溢出治疗的友方角色')
    has_ael = any(is_hero(runners[i], AEL_IDS, '艾莉尔') for i in team)
    if flower_targets and not has_ael:
        raise ValueError('只有艾莉尔所在队伍可以设置花种')
    if any(not isinstance(index, int) or not 0 <= index < len(runners) or index in team
           or not isinstance(count, int) or count < 1 for index, (count, _) in impacts.items()):
        raise ValueError('请填写敌方角色受到攻击的次数')
    receivers = list(runners)
    receivers[actor] = replace(source, meter=source.meter if extra_turn and not reset_extra_meter else Fraction(0),
                               shell_cooldown=max(0, source.shell_cooldown - 1))
    events = []

    def shift(index, amount):
        unit = receivers[index]
        if amount < 0 and unit.hymn_turns:
            return f'{unit.name} · 圣母颂免疫击退'
        if amount > 0 and any(member.chiaki_awakened and member.team == unit.team for member in receivers):
            amount *= Fraction(6, 5)
        updated = max(Fraction(0), unit.meter + amount)
        receivers[index] = replace(unit, meter=updated)
        return f'{unit.name} {float(unit.meter):.2f}% → {float(updated):.2f}%'

    def grant_attack_up(turns_of_hymn=0):
        for index in team:
            unit = receivers[index]
            hymn = turns_of_hymn if unit.attack_up_turns else 0
            receivers[index] = replace(unit, attack_up_turns=2, hymn_turns=max(hymn, unit.hymn_turns))

    def traced_pull(title, index, amount):
        events.append(f'{title} · {shift(index, amount)}')
        if trace is not None:
            trace.append((events[-1], tuple(receivers)))

    def grant_seed(index):
        unit = receivers[index]
        if unit.blossom_turns:
            return
        if unit.flower_seeds == 2:
            receivers[index] = replace(unit, flower_seeds=0, blossom_turns=3)
            events.append(f'明花彩 · {unit.name} · 速度 +30% · 3 回合')
        else:
            receivers[index] = replace(unit, flower_seeds=unit.flower_seeds + 1)
            events.append(f'瑠花种 · {unit.name} · {unit.flower_seeds + 1} 层 · 速度 +{6 * (unit.flower_seeds + 1)}%')

    if curtain_active and curtain_heal_crit and has_ael:
        events.append(f'净生花幕 · {source.name} 回合开始时受到暴击治疗')
        grant_seed(actor)

    team_speed_applied = team_speed_up or speed_effects and skill in TEAM_SPEED_SKILLS
    if team_speed_applied:
        for index in team:
            unit = receivers[index]
            receivers[index] = replace(unit, speed_up_turns=max(2, unit.speed_up_turns))
        events.append('本方获得 2 回合速度上升')

    awakened = source.chiaki_awakened or skill in ('chiaki_awake', 'chiaki_passive_awake')
    if awakened and not source.chiaki_awakened:
        receivers[actor] = replace(receivers[actor], chiaki_awakened=True)
        events.append('琴心慧首次触发 · 本方技能拉条效果 ×1.2')
    if '幻音千明' in source.name or skill in ('chiaki', 'chiaki_awake', 'chiaki_passive_awake'):
        grant_attack_up(turns_of_hymn=1)

    if skill == 'doki':
        if not allies:
            raise ValueError('多琪需要至少一名队友')
        count, amount = (8 if level >= 4 else 6), (12 if level >= 2 else 10)
        cap = (8, 10, 10, 12, 12)[passive_level - 1]
        per_stack = Fraction(3) if passive_level >= 3 else Fraction(5, 2)
        rng = Random(seed)
        for step in range(count):
            lowest = min(receivers[index].meter for index in allies)
            tied = [index for index in allies if receivers[index].meter == lowest]
            index = rng.choice(tied) if len(tied) > 1 else tied[0]
            movement = shift(index, amount)
            unit = receivers[index]
            if unit.data_flow < cap:
                receivers[index] = replace(unit, data_flow=unit.data_flow + 1, flow_speed=per_stack)
            stacks = receivers[index].data_flow
            tie_note = '（同条随机：' + ' / '.join(receivers[i].name for i in tied) + '）' if len(tied) > 1 else ''
            events.append(f'第 {step + 1} 次　{movement} · 数据流 {stacks} 层{tie_note}')
            if trace is not None:
                trace.append((events[-1], tuple(receivers)))
    elif skill == 'moon':
        if target not in allies:
            raise ValueError('黄金时刻需要指定一名其他队友')
        events.extend((shift(target, 100), shift(actor, 50)))
        grant_attack_up()
    elif skill == 'ael':
        for index in team:
            traced_pull('天予恩宠', index, 15)
            if index in overheals:
                traced_pull('治疗溢出', index, 10)
    elif skill == 'durand':
        events.extend(shift(index, 25) for index in team)
        grant_attack_up()
    elif skill == 'durand_push':
        if not isinstance(target, int) or not 0 <= target < len(runners) or target in team:
            raise ValueError('刃舞需要指定一名敌方角色')
        if not 0 <= hits <= 4:
            raise ValueError('刃舞成功击退次数须为 0–4')
        events.extend(f'第 {step + 1} 次击退　{shift(target, -30)}' for step in range(hits))
        if not hits:
            events.append('刃舞 · 未触发击退')
        impacts.setdefault(target, (1, True))
    elif skill in ('chiaki', 'chiaki_awake'):
        events.extend(shift(index, 25 if awakened else 20) for index in team)
        grant_attack_up(turns_of_hymn=2)
    elif skill == 'jack_share':
        amount = receivers[actor].speed / 10
        for index in allies:
            receivers[index] = replace(receivers[index], shared_speed=amount, share_turns=2,
                                       attack_up_turns=2)
        events.append(f'使魔之力 · 其他友方速度 +{float(amount):.2f} · 2 回合')
    elif skill == 'jack_pull':
        events.extend(f'使魔远射 · {shift(index, 10)}' for index in team if receivers[index].share_turns)
    elif skill == 'manual':
        indices = {'team': team, 'actor': [actor], 'enemies': [i for i in range(len(runners)) if i not in team]}.get(target)
        if indices is None:
            if not isinstance(target, int) or not 0 <= target < len(runners):
                raise ValueError('请选择推拉条目标')
            indices = [target]
        if not indices:
            raise ValueError('选中的一方没有角色')
        events.extend(shift(index, points) for index in indices)
    elif skill and skill not in ('chiaki_passive_awake', 'xuan', 'ael_blessing', 'qianyu', 'luowei'):
        raise ValueError('未知技能')

    if speed_effects and skill in ('ael', 'ael_blessing'):
        flower_targets.update(heal_crits)
    for index in sorted(flower_targets):
        grant_seed(index)

    for index, count in sorted(buffs.items()):
        if count:
            traced_pull(f'梦引 · 获得 {count} 个增益', index, count * dreamguide_points(receivers[index]))

    jackal_fired = jackal_followup(receivers, actor, shell_conditions.get(actor, ShellCondition()), impacts, traced_pull)

    # A multi-hit skill is one attack unless the scenario specifies separate
    # attacks. Each damaged teammate can trigger Xuan Qi at most once this turn.
    for index, (count, damaged) in impacts.items():
        defender = receivers[index]
        if defender.strive:
            events.append(f'奋进 ×{count} · {shift(index, 10 * count)}')
        if damaged:
            for other, unit in enumerate(receivers):
                if other != index and unit.team == defender.team and '玄骐' in unit.name:
                    events.append(f'游鳞掣电 · {defender.name}受伤 → {shift(other, 12)}')

    resolve_shells(receivers, actor, shell_conditions, impacts, traced_pull)

    if '玄骐' in source.name or skill == 'xuan':
        events.extend(f'游鳞掣电 · 行动后 · {shift(index, 15)}' for index in team)

    # An awakened Chiaki also upgrades a hymn granted before her first action.
    unit = receivers[actor]
    if unit.hymn_turns and any(receivers[index].chiaki_awakened for index in team):
        events.extend(f'圣母颂 · {shift(index, 10)}' for index in allies)
    if any(is_hero(member, NILING_IDS, '逆翎') and member.team != source.team for member in receivers):
        for index, member in enumerate(receivers):
            if member.team != source.team:
                traced_pull('逆翎 · 敌方行动后', index, 9)
    receivers[actor] = replace(unit,
                               speed_up_turns=unit.speed_up_turns if team_speed_applied or jackal_fired
                               else max(0, unit.speed_up_turns - 1),
                               speed_down_turns=max(0, unit.speed_down_turns - 1),
                               share_turns=max(0, unit.share_turns - 1),
                               blossom_turns=max(0, unit.blossom_turns - 1)
                               if source.blossom_turns else unit.blossom_turns,
                               attack_up_turns=unit.attack_up_turns if skill in ('chiaki', 'chiaki_awake', 'moon', 'durand')
                               else max(0, unit.attack_up_turns - 1),
                               hymn_turns=unit.hymn_turns if skill in ('chiaki', 'chiaki_awake')
                               else max(0, unit.hymn_turns - 1))
    for index, unit in enumerate(receivers):
        if not is_hero(unit, KETHOS_IDS, '克索司'):
            continue
        if not kethos_enabled:
            receivers[index] = replace(unit, blood_stacks=0, blood_cooldown=0)
        elif index == actor and unit.blood_cooldown and not replacement_turn:
            receivers[index] = replace(unit, blood_cooldown=unit.blood_cooldown - 1)
        elif unit.team != source.team and active_cast and not unit.blood_cooldown and unit.blood_stacks < 3:
            stacks = unit.blood_stacks + 1
            receivers[index] = replace(unit, blood_stacks=stacks)
            events.append(f'{unit.name} · 凝血 {stacks}/3')
    return tuple(receivers), tuple(events)
