from dataclasses import replace
from fractions import Fraction
from unittest import TestCase

from turn_simulator import PlannedTurn, Runner, advance_to_turn, cast, finish_turn, intercept_next, quick_frames, ready_actors
from turn_shells import ShellCondition


class TurnSimulatorTests(TestCase):
    def test_quick_auto_actor_resolves_skill_and_additional_buffs(self):
        state = (
            Runner('杜兰铎', 'A', Fraction(400), Fraction(100)),
            Runner('芙蕾雅', 'A', Fraction(300), Fraction(60), hero_id=31252),
            Runner('艾莉尔', 'A', Fraction(300), Fraction(45)),
            Runner('对手', 'B', Fraction(390), Fraction(90)),
        )
        frames, _ = quick_frames(
            state, Fraction(400), 'A',
            [PlannedTurn(None, 'durand', bonus_buffs=((1, 1),), flower_targets=(2,))],
            post_tick=False, kethos_enabled=True, seed=42,
        )
        title, after = next((title, state) for title, state in frames if title.startswith('己方第 1 动'))
        self.assertIn('梦引拉条 3 人', title)
        self.assertEqual([unit.meter for unit in after], [33, 109, 78, 90])
        self.assertEqual((after[2].flower_seeds, after[2].speed), (1, 318))
        _, status = quick_frames(
            state, Fraction(400), 'A', [PlannedTurn(None, 'ael')], post_tick=False, kethos_enabled=True, seed=42,
        )
        self.assertIn('由杜兰铎先行动，无法使用', status)

    def test_quick_custom_pull_and_team_speed_apply_to_current_turn(self):
        state = (
            Runner('芙蕾雅', 'A', Fraction(400), Fraction(100), hero_id=31252),
            Runner('艾莉尔', 'A', Fraction(300), Fraction(70)),
            Runner('对手', 'B', Fraction(390), Fraction(90)),
        )
        frames, _ = quick_frames(
            state, Fraction(400), 'A', [PlannedTurn(None, 'manual', 'team', points=20, team_speed_up=True)],
            post_tick=False, kethos_enabled=True, seed=42,
        )
        _, after = next((title, state) for title, state in frames if title.startswith('己方第 1 动'))
        self.assertEqual([(unit.meter, unit.speed) for unit in after], [(28, 520), (94, 390), (90, 390)])

    def test_kethos_replaces_fourth_opposing_turn_and_clears_meter(self):
        state = (
            Runner('甲', 'A', Fraction(350), Fraction(110)),
            Runner('昵称映射', 'B', Fraction(300), Fraction(40), hero_id=32052),
            Runner('逆翎', 'B', Fraction(320), Fraction(38)),
        )
        for count in (1, 2, 3):
            state, _ = cast(state, 0, '', kethos_enabled=True)
            self.assertEqual(state[1].blood_stacks, count)
            self.assertEqual(state[1].meter, 40 + 9 * count)
            state = (replace(state[0], meter=Fraction(110)), *state[1:])
        self.assertEqual(intercept_next(state, 0, enabled=False), (state, None, ''))
        self.assertEqual(intercept_next(state, 2, enabled=True), (state, None, ''))
        swapped, actor, label = intercept_next(state, 0, enabled=True)
        self.assertEqual(actor, 1)
        self.assertIn('甲', label)
        self.assertEqual((swapped[0].meter, swapped[1].meter, swapped[1].blood_cooldown), (0, 110, 4))
        state, _ = cast(swapped, actor, '', kethos_enabled=True, replacement_turn=True)
        self.assertEqual((state[1].meter, state[1].blood_cooldown, state[2].meter), (0, 4, 65))
        state = (replace(state[0], meter=Fraction(100)), *state[1:])
        state, _ = cast(state, 0, '', kethos_enabled=True, active_cast=False)
        self.assertEqual(state[1].blood_stacks, 0)

    def test_curtain_manual_crit_and_ael_overheal_are_recipient_specific(self):
        state = (
            Runner('艾莉尔', 'A', Fraction(360), Fraction(100)),
            Runner('甲', 'A', Fraction(300), Fraction(50), flower_seeds=2),
            Runner('乙', 'A', Fraction(300), Fraction(45)),
        )
        after, _ = cast(state, 0, 'ael', overheals=(1,), heal_crits=(1,),
                        curtain_active=False, curtain_heal_crit=True)
        self.assertEqual([(unit.meter, unit.speed) for unit in after], [(15, 360), (75, 390), (60, 300)])
        after, _ = cast(state, 0, '', curtain_active=True, curtain_heal_crit=True)
        self.assertEqual((after[0].flower_seeds, after[0].speed), (1, Fraction(1908, 5)))
        self.assertEqual(after[1].flower_seeds, 2)

    def test_quick_plan_reports_interruption_and_keeps_the_input_roster(self):
        state = (
            Runner('杜兰铎', 'A', Fraction(400), Fraction(100)),
            Runner('艾莉尔', 'A', Fraction(300), Fraction(71)),
            Runner('逆翎', 'B', Fraction(350), Fraction(91)),
        )
        frames, status = quick_frames(
            state, Fraction(400), 'A', [PlannedTurn(0, 'durand'), PlannedTurn(1, 'ael', overheal=True)],
            post_tick=False, kethos_enabled=True, seed=42,
        )
        actions = [title for title, _ in frames if '己方第' in title or '敌方插队' in title]
        self.assertEqual(len(actions), 3)
        self.assertIn('逆翎', actions[1])
        self.assertIn('艾莉尔', actions[2])
        self.assertIn('下一位', status)
        self.assertEqual(state[0].meter, 100)
        _, status = quick_frames(state, Fraction(400), 'A', [PlannedTurn(1)], post_tick=False,
                                 kethos_enabled=True, seed=42)
        self.assertIn('杜兰铎先行动', status)

    def test_doki_reselects_lowest_ally_after_each_pull(self):
        runners = (
            Runner('多琪', 'A', Fraction(380), Fraction(100)),
            Runner('快队友', 'A', Fraction(350), Fraction(80)),
            Runner('慢队友', 'A', Fraction(300), Fraction(60)),
            Runner('敌方', 'B', Fraction(370), Fraction(99)),
        )
        after, log = cast(runners, 0, 'doki')
        self.assertEqual([(unit.meter, unit.data_flow) for unit in after],
                         [(0, 0), (116, 3), (120, 5), (99, 0)])
        self.assertEqual(len(log), 8)
        self.assertEqual(ready_actors(advance_to_turn(after, 380)), (2,))
        self.assertEqual(runners[0].meter, 100)

    def test_doki_low_level_and_ties_are_visible_and_reproducible(self):
        runners = (
            Runner('多琪', 'A', Fraction(400), Fraction(100)),
            Runner('甲', 'A', Fraction(300), Fraction(80), data_flow=8),
            Runner('乙', 'A', Fraction(300), Fraction(80), data_flow=8),
        )
        after, log = cast(runners, 0, 'doki', level=1, passive_level=1, seed=7)
        self.assertEqual(len(log), 6)
        self.assertIn('同条随机', log[0])
        self.assertEqual([unit.meter for unit in after], [0, 110, 110])
        self.assertEqual([unit.data_flow for unit in after], [0, 8, 8])
        self.assertEqual((after, log), cast(runners, 0, 'doki', level=1, passive_level=1, seed=7))

    def test_moon_overflow_and_timed_speed_up(self):
        runners = (
            Runner('月夜见', 'A', Fraction(400), Fraction(100)),
            Runner('队友', 'A', Fraction(300), Fraction(70)),
            Runner('敌方', 'B', Fraction(390), Fraction(99)),
        )
        after, _ = cast(runners, 0, 'moon', target=1)
        self.assertEqual([unit.meter for unit in after], [50, 170, 99])
        self.assertEqual([unit.speed for unit in after], [520, 390, 390])
        self.assertEqual(ready_actors(after), (1,))
        after, _ = cast(after, 1, '')
        self.assertEqual(after[1].speed_up_turns, 1)
        self.assertEqual(ready_actors(advance_to_turn(after, 400)), (2,))

    def test_team_pull_manual_enemy_push_and_opening_tie(self):
        initial = (Runner('艾莉尔', 'A', Fraction(100)), Runner('敌方', 'B', Fraction(100)))
        tied = advance_to_turn(initial, 100)
        self.assertEqual(ready_actors(tied), (0, 1))
        after, _ = cast(tied, 0, 'ael')
        self.assertEqual([unit.meter for unit in after], [15, 100])
        after, _ = cast(tied, 0, 'manual', target='enemies', points=-30)
        self.assertEqual([unit.meter for unit in after], [0, 70])
        self.assertEqual(ready_actors(advance_to_turn(after, 100)), (1,))

    def test_durand_lifts_own_team_and_pushes_only_confirmed_hits(self):
        roster = (
            Runner('杜兰铎', 'A', Fraction(400), Fraction(100)),
            Runner('队友', 'A', Fraction(300), Fraction(80)),
            Runner('敌人', 'B', Fraction(390), Fraction(95)),
        )
        after, _ = cast(roster, 0, 'durand')
        self.assertEqual([unit.meter for unit in after], [25, 105, 95])
        self.assertEqual([unit.attack_up_turns for unit in after], [2, 2, 0])
        after, log = cast(roster, 0, 'durand_push', target=2, hits=2)
        self.assertEqual([unit.meter for unit in after], [0, 80, 35])
        self.assertEqual(len(log), 2)

    def test_awakening_amplifies_team_pulls_but_not_natural_advance(self):
        roster = (
            Runner('幻音千明', 'A', Fraction(400), Fraction(100)),
            Runner('多琪', 'A', Fraction(300), Fraction(90)),
            Runner('敌人', 'B', Fraction(390), Fraction(90)),
        )
        normal, _ = cast(roster, 0, 'chiaki')
        self.assertEqual([unit.meter for unit in normal], [20, 110, 90])
        self.assertFalse(normal[0].chiaki_awakened)
        awake, log = cast(roster, 0, 'chiaki_awake')
        self.assertEqual([unit.meter for unit in awake], [30, 132, 90])
        self.assertTrue(any('圣母颂' in line for line in log))
        after, _ = cast(awake, 1, 'doki')
        self.assertEqual([unit.meter for unit in after], [Fraction('157.2'), 0, 90])
        self.assertEqual(after[1].hymn_turns, 1)
        ready = advance_to_turn((Runner('幻音千明', 'A', Fraction(400), chiaki_awakened=True),
                                 roster[2]), 400)
        self.assertEqual(ready[0].meter, Fraction(100, 9))

    def test_hymn_blocks_enemy_push_and_nightwing_pulls_after_enemy_cast(self):
        roster = (
            Runner('杜兰铎', 'A', Fraction(400), Fraction(100)),
            Runner('逆翎', 'B', Fraction(390), Fraction(55), hymn_turns=1),
        )
        after, log = cast(roster, 0, 'durand_push', target=1, hits=1)
        self.assertEqual(after[1].meter, 64)
        self.assertIn('免疫击退', log[0])
        self.assertIn('逆翎', log[-1])

    def test_xuan_qi_counts_distinct_damaged_allies_and_strive_counts_attacks(self):
        roster = (
            Runner('敌方施法者', 'A', Fraction(400), Fraction(100)),
            Runner('玄骐', 'B', Fraction(300), Fraction(70), strive=True),
            Runner('同队受伤', 'B', Fraction(370), Fraction(40), strive=True),
            Runner('同队仅受击', 'B', Fraction(360), Fraction(95), strive=True),
            Runner('另一名同队受伤', 'B', Fraction(350), Fraction(30)),
        )
        after, log = cast(roster, 0, '', impacts={1: (1, True), 2: (2, True), 3: (1, False), 4: (1, True)})
        self.assertEqual([unit.meter for unit in after], [0, 104, 60, 105, 30])
        self.assertEqual(ready_actors(after), (3,))
        self.assertEqual(sum('受伤 →' in line for line in log), 2)
        self.assertEqual(sum('奋进' in line for line in log), 3)

    def test_xuan_qi_pulls_once_after_any_action(self):
        roster = (
            Runner('玄骐', 'A', Fraction(400), Fraction(100)),
            Runner('队友', 'A', Fraction(370), Fraction(90)),
            Runner('敌方', 'B', Fraction(350), Fraction(95)),
        )
        after, _ = cast(roster, 0, '')
        self.assertEqual([unit.meter for unit in after], [15, 105, 95])
        self.assertEqual(cast(roster, 0, 'xuan')[0], after)

    def test_extra_turn_bypasses_ready_order_and_each_end_advances_everyone(self):
        roster = (Runner('甲', 'A', Fraction(400), Fraction(100)),
                  Runner('乙', 'B', Fraction(350), Fraction(98)))
        after, _ = cast(roster, 0, '')
        post, next_state = finish_turn(after, 400, post_tick=True, extra_actor=0)
        self.assertEqual(next_state, post)
        self.assertEqual([u.meter for u in next_state], [10, Fraction('106.75')])
        self.assertEqual(ready_actors(next_state), (1,))
        extra, _ = cast(next_state, 0, '', extra_turn=True)
        _, end = finish_turn(extra, 400, post_tick=True)
        self.assertEqual([u.meter for u in end], [20, Fraction('115.5')])
        reset, _ = cast(next_state, 0, '', extra_turn=True, reset_extra_meter=True)
        self.assertEqual(reset[0].meter, 0)

    def test_speed_states_and_jack_o_share_affect_natural_advance(self):
        roster = (
            Runner('婕克·欧', 'A', Fraction(300), Fraction(100), speed_up_turns=1),
            Runner('友方', 'A', Fraction(200), Fraction(60), speed_down_turns=2),
            Runner('对手', 'B', Fraction(300), Fraction(70), speed_up_turns=1, speed_down_turns=1),
        )
        after, _ = cast(roster, 0, 'jack_share')
        self.assertEqual([unit.speed for unit in after], [300, 179, 300])
        self.assertEqual(after[1].share_turns, 2)
        post, _ = finish_turn(after, 400, post_tick=True)
        self.assertEqual(post[1].meter, Fraction('64.475'))
        repeated, _ = cast(post, 0, 'jack_pull', extra_turn=True)
        self.assertEqual(repeated[1].meter, Fraction('74.475'))
        expired, _ = cast(post, 1, '', extra_turn=True)
        expired, _ = cast(expired, 1, '', extra_turn=True)
        self.assertEqual(expired[1].speed, 200)

    def test_shells_trigger_from_distinct_conditions_and_preserve_counters(self):
        roster = (
            Runner('进攻方', 'A', Fraction(400), Fraction(100), shell='胡狼卫士'),
            Runner('灯塔持有者', 'B', Fraction(350), Fraction(40), shell='灯塔'),
            Runner('字节持有者', 'B', Fraction(350), Fraction(30), shell='千兆字节', shell_count=2),
            Runner('死神持有者', 'B', Fraction(350), Fraction(40), shell='死神脚步'),
            Runner('萤灯持有者', 'B', Fraction(350), Fraction(40), shell='萤灯使者', shell_count=1, strive=True),
        )
        frames = []
        conditions = {0: ShellCondition(target=4), 1: ShellCondition(damage_percent=Fraction('20.1')),
                      3: ShellCondition(resisted=True), 4: ShellCondition(target=1)}
        after, events = cast(roster, 0, '', impacts={4: (1, True)}, shell_conditions=conditions, trace=frames)
        self.assertEqual([unit.meter for unit in after], [25, 95, 65, 80, 80])
        self.assertEqual(after[0].speed_up_turns, 3)
        self.assertEqual([unit.shell_cooldown for unit in after], [3, 1, 0, 0, 0])
        self.assertEqual([after[index].shell_count for index in (2, 4)], [0, 0])
        self.assertEqual(len(frames), 6)
        self.assertIn('奋进 ×2', '\n'.join(events))

    def test_shell_threshold_awakening_and_missing_lantern_target(self):
        roster = (
            Runner('进攻方', 'A', Fraction(400), Fraction(100)),
            Runner('灯塔持有者', 'B', Fraction(350), Fraction(40), shell='灯塔', shell_awakened=False),
            Runner('萤灯持有者', 'B', Fraction(350), Fraction(40), shell='萤灯使者', shell_count=2),
        )
        with self.assertRaisesRegex(ValueError, '生命最低'):
            cast(roster, 0, '', impacts={2: (1, False)})
        after, _ = cast(roster, 0, '', shell_conditions={1: ShellCondition(damage_percent=20)})
        self.assertEqual(after[1].meter, 40)
        after, _ = cast(roster, 0, '', shell_conditions={1: ShellCondition(damage_percent=21)})
        self.assertEqual(after[1].meter, 65)
        cooling = (roster[0], after[1], after[2])
        after, _ = cast(cooling, 0, '', shell_conditions={1: ShellCondition(damage_percent=21)})
        self.assertEqual(after[1].meter, 65)

    def test_team_speed_toggle_and_ailerie_critical_healing(self):
        roster = (
            Runner('千羽', 'A', Fraction(400), Fraction(100), flower_seeds=2),
            Runner('艾莉尔', 'A', Fraction(300), Fraction(90)),
            Runner('敌方', 'B', Fraction(390), Fraction(90)),
        )
        after, _ = cast(roster, 0, 'qianyu')
        self.assertEqual([unit.speed_up_turns for unit in after], [2, 2, 0])
        self.assertEqual([unit.meter for unit in after], [0, 90, 90])
        off, _ = cast(roster, 0, 'qianyu', speed_effects=False)
        self.assertEqual(off[0].speed, 448)
        second_action = (after[0], replace(after[1], meter=Fraction(100)), after[2])
        healed, _ = cast(second_action, 1, 'ael', heal_crits=(0,))
        self.assertEqual(healed[0].blossom_turns, 3)
        self.assertEqual(healed[0].speed, 640)
        self.assertEqual(healed[1].flower_seeds, 0)
        unchanged, _ = cast(second_action, 1, 'ael', heal_crits=(0,), speed_effects=False)
        self.assertEqual((unchanged[0].flower_seeds, unchanged[0].meter), (2, 15))

    def test_dreamguide_counts_each_receivers_buffs_per_action(self):
        roster = (
            Runner('施法者', 'A', Fraction(400), Fraction(100)),
            Runner('芙蕾雅别名', 'A', Fraction(300), Fraction(80), hero_id=31252),
            Runner('其他队友', 'A', Fraction(350), Fraction(85)),
            Runner('敌方', 'B', Fraction(390), Fraction(95)),
        )
        frames = []
        after, _ = cast(roster, 0, '', buff_gains={0: 1, 1: 3, 2: 2}, trace=frames)
        self.assertEqual([unit.meter for unit in after], [4, 104, 93, 95])
        self.assertEqual(ready_actors(after), (1,))
        self.assertEqual(len(frames), 3)
        self.assertTrue(all('梦引' in label for label, _ in frames))
        after, _ = cast(after, 1, '', buff_gains={1: 1, 2: 2})
        self.assertEqual([unit.meter for unit in after], [4, 8, 101, 95])
        with self.assertRaisesRegex(ValueError, '0–3'):
            cast(roster, 0, '', buff_gains={1: 4})
        with self.assertRaisesRegex(ValueError, '有芙蕾雅'):
            cast(roster, 0, '', buff_gains={3: 1})

    def test_dreamguide_known_buffs_can_be_overridden_without_double_counting(self):
        roster = (
            Runner('千羽', 'A', Fraction(400), Fraction(100)),
            Runner('芙蕾雅', 'A', Fraction(300), Fraction(88)),
            Runner('敌方', 'B', Fraction(390), Fraction(95)),
        )
        default, _ = cast(roster, 0, 'qianyu')
        edited, _ = cast(roster, 0, 'qianyu', buff_gains={0: 0, 1: 2})
        off, _ = cast(roster, 0, 'qianyu', speed_effects=False)
        self.assertEqual([unit.meter for unit in default], [4, 96, 95])
        self.assertEqual([unit.meter for unit in edited], [0, 104, 95])
        self.assertEqual([unit.meter for unit in off], [0, 88, 95])
