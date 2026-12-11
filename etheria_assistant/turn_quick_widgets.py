"""Compact first-three-action planning using the detailed simulator's rules."""

from fractions import Fraction

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout,
    QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from turn_simulator import (
    AEL_IDS, DREAMGUIDE_LIMIT, KETHOS_IDS, SKILLS, PlannedTurn, can_use_skill, dreamguide_points,
    dreamguide_teams, is_hero, quick_frames,
)
from turn_timeline import TurnPlayback


class QuickTurnPage(QWidget):
    def __init__(self, own_team, avatars, caption, edit_action):
        super().__init__()
        self.team = own_team or 'A'
        self.caption = caption
        self.edit_action = edit_action
        self.runners = ()
        self.frames = []
        self.rows = []
        self.effects = [{} for _ in range(3)]
        self.effect_buttons = []
        self.pull_points = []
        self.full_conditions = []
        layout = QVBoxLayout(self)
        settings = QHBoxLayout()
        self.kethos = QCheckBox('克索司血屠')
        self.kethos.setChecked(True)
        self.post_tick = QCheckBox('回合末自然推进')
        self.post_tick.setChecked(True)
        self.curtain = QCheckBox('净生花幕在场')
        self.curtain.toggled.connect(self.refresh_curtain)
        self.full_interruptions = QCheckBox('敌方插队也设置完整条件')
        settings.addWidget(self.kethos)
        settings.addWidget(self.post_tick)
        settings.addWidget(self.curtain)
        settings.addWidget(self.full_interruptions)
        settings.addStretch()
        layout.addLayout(settings)

        grid = QGridLayout()
        for number in range(3):
            actor, skill, target = QComboBox(), QComboBox(), QComboBox()
            crit = QCheckBox('全队暴击治疗')
            overflow = QCheckBox('全队溢出')
            curtain = QCheckBox('花幕治疗暴击')
            curtain.setToolTip('假设净生花幕在场，且本动角色回合开始时获得一次暴击治疗。')
            points = QDoubleSpinBox()
            points.setRange(-100, 100)
            points.setSingleStep(5)
            points.setValue(20)
            points.setSuffix('%')
            points.setToolTip('行动进度变化，正数拉条，负数推条。')
            self.pull_points.append(points)
            effects = QPushButton('本动增益')
            effects.clicked.connect(lambda _checked, row=number: self.edit_effects(row))
            self.effect_buttons.append(effects)
            full = QCheckBox('完整条件')
            full.setToolTip('本动到线时打开逐回合推演的同一套设置。')
            self.full_conditions.append(full)
            self.rows.append((actor, skill, target, crit, overflow, curtain))
            grid.addWidget(QLabel(f'第 {number + 1} 动'), 2 * number, 0)
            for column, widget in enumerate((actor, skill, target), 1):
                grid.addWidget(widget, 2 * number, column)
            grid.addWidget(effects, 2 * number, 4)
            grid.addWidget(full, 2 * number, 5)
            conditions = QHBoxLayout()
            for box in (points, curtain, crit, overflow):
                conditions.addWidget(box)
            conditions.addStretch()
            grid.addLayout(conditions, 2 * number + 1, 1, 1, 3)
            actor.currentIndexChanged.connect(lambda _value, row=number: self.refresh_skills(row))
            skill.currentIndexChanged.connect(lambda _value, row=number: self.refresh_options(row))
        grid.setColumnStretch(2, 2)
        layout.addLayout(grid)
        self.run_button = QPushButton('推演')
        self.run_button.setObjectName('primary')
        self.run_button.clicked.connect(self.run)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.order = QLabel()
        self.order.setTextFormat(Qt.TextFormat.PlainText)
        self.order.setWordWrap(True)
        layout.addWidget(self.order)
        self.playback = TurnPlayback(own_team, avatars, action=self.run_button)
        self.timeline, self.slider, self.frame_label = self.playback.timeline, self.playback.slider, self.playback.label
        layout.addWidget(self.playback, 1)
        self.slider.valueChanged.connect(self.show_frame)

    def set_roster(self, runners, opening_speed, seed):
        self.runners, self.opening_speed, self.seed = runners, opening_speed, seed
        self.effects = [{} for _ in self.rows]
        self.dreamguide_teams = dreamguide_teams(runners)
        self.kethos.setVisible(any(is_hero(unit, KETHOS_IDS, '克索司') for unit in runners))
        self.has_ael = any(unit.team == self.team and is_hero(unit, AEL_IDS, '艾莉尔') for unit in runners)
        self.curtain.setVisible(self.has_ael)
        for number, (actor, *_fields) in enumerate(self.rows):
            actor.blockSignals(True)
            actor.clear()
            actor.addItem('不推演此动', -1)
            actor.addItem('按实际先动', None)
            for index, unit in enumerate(runners):
                if unit.team == self.team:
                    actor.addItem(self.caption(unit), index)
            actor.setCurrentIndex(1 if number == 0 else 0)
            actor.blockSignals(False)
            self.refresh_skills(number)
        self.frames = [('开局 · 首位到线', runners)]
        self.playback.set_frames(self.frames)
        self.show_frame(0)
        self.status.clear()
        self.order.clear()

    def refresh_skills(self, number):
        actor, skill, *_fields = self.rows[number]
        index = actor.currentData()
        previous = skill.currentData()
        skill.blockSignals(True)
        skill.clear()
        candidates = tuple(unit for i, unit in enumerate(self.runners)
                           if unit.team == self.team and (index is None or index == i))
        for title, (hero, key) in SKILLS.items():
            if index != -1 and any(can_use_skill(unit, hero) for unit in candidates):
                skill.addItem(title, key)
        skill.setCurrentIndex(max(0, skill.findData(previous)))
        skill.blockSignals(False)
        self.refresh_options(number)

    def refresh_options(self, number):
        actor, skill, target, crit, overflow, curtain = self.rows[number]
        index, key = actor.currentData(), skill.currentData()
        target.clear()
        if key == 'manual':
            target.addItem('己方全体', 'team')
            target.addItem('本动角色', 'actor')
            target.addItem('敌方全体', 'enemies')
        for candidate, unit in enumerate(self.runners):
            if (key == 'manual' or key == 'durand_push' and unit.team != self.team
                    or key == 'moon' and unit.team == self.team and candidate != index
                    and (index is not None or not can_use_skill(unit, '月夜见'))):
                target.addItem(self.caption(unit), candidate)
        target.setVisible(key in ('manual', 'moon', 'durand_push'))
        self.pull_points[number].setVisible(key == 'manual')
        self.effect_buttons[number].setEnabled(index != -1)
        self.full_conditions[number].setEnabled(index != -1)
        self.refresh_effect_button(number)
        crit.setVisible(key in ('ael', 'ael_blessing'))
        overflow.setVisible(key == 'ael')
        curtain.setVisible(index != -1 and self.has_ael and self.curtain.isChecked())
        for box in (crit, overflow, curtain):
            if box.isHidden():
                box.setChecked(False)

    def refresh_effect_button(self, number):
        settings = self.effects[number]
        tags = []
        if settings.get('team_speed_up'):
            tags.append('加速')
        buffs = sum(count for _, count in settings.get('bonus_buffs', ()))
        if buffs:
            tags.append(f'梦引 +{buffs}')
        if settings.get('flower_targets'):
            tags.append('花种')
        self.effect_buttons[number].setText(' / '.join(tags) or (
            '本动增益 / 梦引' if self.dreamguide_teams else '本动增益'))

    def edit_effects(self, number):
        dialog = QDialog(self)
        dialog.setWindowTitle(f'第 {number + 1} 动增益')
        layout = QVBoxLayout(dialog)
        settings = self.effects[number]
        speed = QCheckBox('己方全队获得速度上升（+30%，2 回合）')
        speed.setChecked(settings.get('team_speed_up', False))
        layout.addWidget(speed)
        if self.dreamguide_teams:
            note = QLabel('梦引填写技能预设之外新增的增益。普通队友每次拉 4%，芙蕾雅自己拉 8%。')
            note.setWordWrap(True)
            layout.addWidget(note)
        if self.has_ael:
            layout.addWidget(QLabel('花种勾选本动收到艾莉尔暴击治疗的队友。'))
        form = QFormLayout()
        buff_fields, flower_fields = {}, {}
        for index, unit in enumerate(self.runners):
            row = QHBoxLayout()
            if unit.team in self.dreamguide_teams:
                field = QSpinBox()
                field.setRange(0, DREAMGUIDE_LIMIT)
                field.setSuffix(f' 次（每次 +{dreamguide_points(unit)}%）')
                field.setValue(dict(settings.get('bonus_buffs', ())).get(index, 0))
                field.setObjectName(f'quickBuffGains{index}')
                buff_fields[index] = field
                row.addWidget(field)
            if self.has_ael and unit.team == self.team:
                field = QCheckBox('花种')
                field.setChecked(index in settings.get('flower_targets', ()))
                field.setObjectName(f'quickFlower{index}')
                flower_fields[index] = field
                row.addWidget(field)
            if row.count():
                name = QLabel(self.caption(unit))
                name.setTextFormat(Qt.TextFormat.PlainText)
                form.addRow(name, row)
        layout.addLayout(form)
        if self.team in self.dreamguide_teams:
            team_buff = QPushButton('己方全队各加 1 次增益')
            team_buff.clicked.connect(lambda: self.add_team_buff(buff_fields))
            layout.addWidget(team_buff)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.effects[number] = dict(
                team_speed_up=speed.isChecked(),
                bonus_buffs=tuple((i, field.value()) for i, field in buff_fields.items() if field.value()),
                flower_targets=tuple(i for i, field in flower_fields.items() if field.isChecked()),
            )
            self.refresh_effect_button(number)
        dialog.deleteLater()

    def add_team_buff(self, fields):
        for index, field in fields.items():
            if self.runners[index].team == self.team:
                field.setValue(field.value() + 1)

    def refresh_curtain(self):
        for actor, _, _, _, _, curtain in self.rows:
            curtain.setVisible(actor.currentData() != -1 and self.curtain.isChecked())
            if curtain.isHidden():
                curtain.setChecked(False)

    def run(self):
        plan = []
        stopped = False
        for number, (actor, skill, target, crit, overflow, curtain) in enumerate(self.rows):
            if actor.currentData() == -1:
                stopped = True
                continue
            if stopped:
                self.status.setText('请从第 1 动开始连续设置。')
                return
            plan.append(PlannedTurn(actor.currentData(), skill.currentData(), target.currentData(),
                                    crit.isChecked(), overflow.isChecked(), curtain.isChecked(),
                                    full_conditions=self.full_conditions[number].isChecked(),
                                    points=Fraction(str(self.pull_points[number].value())), **self.effects[number]))
        if not plan:
            self.status.setText('先设置己方第 1 动。')
            return
        focus_by_frame = {}
        try:
            self.frames, status = quick_frames(
                self.runners, self.opening_speed, self.team, plan, post_tick=self.post_tick.isChecked(),
                kethos_enabled=self.kethos.isChecked(), seed=self.seed,
                edit_action=self.edit_action, edit_interruptions=self.full_interruptions.isChecked(),
                focus_by_frame=focus_by_frame,
            )
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.status.setText(status)
        order = []
        for title, _ in self.frames:
            if title.startswith('己方第 '):
                order.append(title.split(' · ')[1])
            elif title.startswith('敌方插队'):
                order.append(f'{title.split(" · ")[1]}（敌）')
            elif ' · 血屠 · ' in title:
                order.append(title)
        self.order.setText(' → '.join(order))
        self.playback.set_frames(self.frames, focus_by_frame=focus_by_frame)
        self.show_frame(self.slider.value())

    def show_frame(self, index):
        title, runners = self.frames[index]
        flowers = [f'{unit.name} {float(unit.speed):.1f} 速（'
                   + ('明花彩）' if unit.blossom_turns else f'花种 {unit.flower_seeds} 层）')
                   for unit in runners if unit.flower_seeds or unit.blossom_turns]
        if flowers:
            self.frame_label.setText(f'{index + 1} / {len(self.frames)} · {title}\n' + '　'.join(flowers))
