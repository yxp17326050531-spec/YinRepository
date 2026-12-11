"""Desktop controls for stepping through turns with the current battle roster."""

from dataclasses import replace
from fractions import Fraction
from PySide6.QtCore import Qt
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QScrollArea, QSpinBox, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from opening_turn import has_active_matrix
from opening_turn_widgets import OpeningTurnStrip
from turn_shells import known_turn_shell
from turn_shell_widgets import ShellConditionTable
from turn_quick_widgets import QuickTurnPage
from turn_simulator import (
    AEL_IDS, DREAMGUIDE_LIMIT, KETHOS_IDS, SKILLS, QuickAction, Runner, advance_to_turn, cast, default_buff_gains,
    dreamguide_points, dreamguide_teams, finish_turn, intercept_next, is_hero, ready_actors, skill_matches,
)
from turn_timeline import TurnPlayback


class TurnSimulatorDialog(QDialog):
    def __init__(self, parent, opening_rows, own_team, portraits=None, *, action_editor=False):
        super().__init__(parent)
        self.setWindowTitle('行动条分析')
        self.resize(1000, 760)
        self.setObjectName('turnSimulator')
        self.setStyleSheet('''
            QDialog#turnSimulator QPushButton { padding: 5px 9px; }
            QDialog#turnSimulator QComboBox, QDialog#turnSimulator QSpinBox { padding: 4px 8px; }
            QTableWidget#turnConditions::item { padding: 1px 4px; }
            QTableWidget#turnConditions QLineEdit { padding: 0px 3px; }
            QTableWidget#turnConditions QCheckBox::indicator {
                width: 14px; height: 14px; border: 1px solid #80725a; border-radius: 3px;
            }
            QTableWidget#turnConditions QCheckBox::indicator:checked {
                border-color: #97e1d2; background: #4e8e80;
            }
            QTableWidget#turnConditions QCheckBox::indicator:disabled {
                border-color: #484946; background: #242622;
            }
        ''')
        self.own_team = own_team
        self.runners = ()
        self.last_cast = None
        self.history = []
        self.turn_number = 0
        self.opening_speed = 0
        self.extra_actor = None
        self.replacement_actor = None
        self.frames = []
        self.condition_rows = {}
        self.heal_checks = {}
        self.overheal_checks = {}
        self.buff_gains = {}
        self.action_editor = action_editor
        self.planned_effects = None
        self.action_result = None
        portraits = portraits or {}
        self.avatars = {row.unit['hero_name']: (row.unit['hero_id'], portraits.get(str(row.unit['hero_id'])))
                        for row in opening_rows}

        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self.build_setup()
        self.build_simulation()
        if action_editor:
            self.tabs.setTabVisible(0, False)
            self.tabs.setCurrentIndex(1)
            self.apply_action.setText('结算并继续')
            self.undo_button.hide()
            return
        self.quick = QuickTurnPage(own_team, self.avatars, self.caption, self.edit_quick_action)
        self.tabs.addTab(self.quick, '前三动快推')
        self.tabs.setTabEnabled(1, False)
        self.tabs.setTabEnabled(2, False)
        if opening_rows:
            opening = OpeningTurnStrip()
            opening.set_rows(opening_rows, own_team, portraits)
            opening.forecast.setChecked(True)
            opening.forecast.hide()
            opening_page = QWidget()
            opening_layout = QVBoxLayout(opening_page)
            opening_layout.addWidget(opening)
            opening_layout.addStretch()
            self.tabs.addTab(opening_page, '首动推演')
            self.opening_summary = opening
            for row in opening_rows:
                self.add_runner(row.team, row.unit['hero_name'], row.speed, row.advance,
                                strive=has_active_matrix(row.unit, '奋进', 8), shell=known_turn_shell(row.unit),
                                hero_id=row.unit['hero_id'])
                if row.advance:
                    field = self.roster.cellWidget(self.roster.rowCount() - 1, 3)
                    field.setToolTip(row.advance_description)
            if all(row.speed and row.speed > 0 for row in opening_rows):
                self.start()
            self.tabs.setCurrentWidget(opening_page)
        else:
            for team in ('A', 'B'):
                for index in (1, 2):
                    self.add_runner(team, f'{team} 方 {index}')

    def side(self, team):
        if self.own_team:
            return '己方' if self.own_team == team else '敌方'
        return f'{team} 方'

    def caption(self, unit):
        return f'{self.side(unit.team)} · {unit.name}'

    def build_setup(self):
        page = QWidget()
        self.tabs.addTab(page, '阵容与起始状态')
        panel = QVBoxLayout(page)
        note = QLabel('可带入当前对局或手填阵容。速度填写未叠数据流的数值，起始行动条可填 0%、开场拉条或已知的中途进度。')
        note.setWordWrap(True)
        panel.addWidget(note)
        self.roster = QTableWidget(0, 8)
        self.roster.setHorizontalHeaderLabels(['阵营', '角色', '速度', '起始行动条', '数据流', '奋进 8 点',
                                               '速度↑', '速度↓'])
        self.roster.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column in (5, 6, 7):
            self.roster.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.roster.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        panel.addWidget(self.roster)
        options = QHBoxLayout()
        options.addStretch()
        options.addWidget(QLabel('多琪同条随机种子'))
        self.seed = QSpinBox()
        self.seed.setRange(0, 2147483647)
        self.seed.setValue(42)
        options.addWidget(self.seed)
        panel.addLayout(options)
        controls = QHBoxLayout()
        for title, callback in (
            ('添加 A 方', lambda: self.add_runner('A', 'A 方角色')),
            ('添加 B 方', lambda: self.add_runner('B', 'B 方角色')),
            ('移除所选', self.remove_runners),
            ('载入演示阵容', self.load_example),
        ):
            button = QPushButton(title)
            button.clicked.connect(callback)
            controls.addWidget(button)
        controls.addStretch()
        start = QPushButton('从此阵容开始')
        start.clicked.connect(self.start)
        controls.addWidget(start)
        panel.addLayout(controls)
        self.setup_status = QLabel('')
        self.setup_status.setWordWrap(True)
        panel.addWidget(self.setup_status)

    def add_runner(self, team, name, speed=None, meter=0, *, strive=False, shell='', hero_id=None):
        row = self.roster.rowCount()
        self.roster.insertRow(row)
        side = QComboBox()
        for key in ('A', 'B'):
            side.addItem(self.side(key), key)
        side.setCurrentIndex(side.findData(team))
        self.roster.setCellWidget(row, 0, side)
        character = QTableWidgetItem(name)
        character.setData(Qt.ItemDataRole.UserRole, shell)
        character.setData(Qt.ItemDataRole.UserRole + 1, hero_id)
        self.roster.setItem(row, 1, character)
        for column, value, maximum, suffix in ((2, speed, 1_000_000, ''), (3, meter, 1000, '%')):
            field = QDoubleSpinBox()
            field.setRange(0, maximum)
            field.setDecimals(4)
            field.setSuffix(suffix)
            field.setValue(float(value or 0))
            field.setAccessibleName(f'{name} · {self.roster.horizontalHeaderItem(column).text()}')
            self.roster.setCellWidget(row, column, field)
        stacks = QSpinBox()
        stacks.setRange(0, 12)
        stacks.setAccessibleName(f'{name} · 数据流层数')
        self.roster.setCellWidget(row, 4, stacks)
        for column, checked in ((5, strive), (6, False), (7, False)):
            state = QTableWidgetItem('')
            state.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            state.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            self.roster.setItem(row, column, state)

    def load_example(self):
        self.roster.setRowCount(0)
        own = self.own_team or 'A'
        enemy = 'A' if own == 'B' else 'B'
        for team, name, speed in ((own, '多琪', 400), (own, '弥瑟亚', 207), (own, '瑞玛丽', 217),
                                  (own, '宁芙涅', 353), (enemy, '玄骐', 384), (enemy, '杜兰铎', 362)):
            self.add_runner(team, name, speed)
        self.start()

    def remove_runners(self):
        for row in sorted({index.row() for index in self.roster.selectedIndexes()}, reverse=True):
            self.roster.removeRow(row)

    def build_simulation(self):
        page = QWidget()
        self.tabs.addTab(page, '逐回合推演')
        panel = QVBoxLayout(page)
        self.summary = QLabel('')
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        panel.addWidget(self.summary)
        self.playback = TurnPlayback(self.own_team, self.avatars)
        self.timeline, self.frame_slider, self.frame_label = self.playback.timeline, self.playback.slider, self.playback.label
        self.playback_button = self.playback.button
        panel.addWidget(self.playback)
        self.finished.connect(self.playback.stop)

        condition_group = QGroupBox('条件汇总')
        lower = QHBoxLayout(condition_group)
        condition_scroll = QScrollArea()
        condition_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        condition_scroll.setWidgetResizable(True)
        condition_scroll.setWidget(condition_group)
        panel.addWidget(condition_scroll, 1)
        detail = QVBoxLayout()
        actions = QVBoxLayout()
        lower.addLayout(actions, 3)
        lower.addLayout(detail, 7)
        self.meters = QTableWidget(0, 11)
        self.meters.setObjectName('turnConditions')
        self.meters.setHorizontalHeaderLabels(['角色', '实速', '技能后', '下一动前', '加速', '减速',
                                              '奋进', '受击', '受伤', '暴击治疗', '治疗溢出'])
        self.meters.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in enumerate((68, 74, 78, 45, 45, 45, 64, 45), 1):
            self.meters.setColumnWidth(column, width)
        self.meters.setColumnWidth(9, 70)
        self.meters.setColumnWidth(10, 70)
        self.meters.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.meters.verticalHeader().hide()
        self.meters.verticalHeader().setDefaultSectionSize(27)
        detail.addWidget(self.meters, 2)
        self.shell_toggle = QPushButton('智壳触发条件')
        self.shell_toggle.setCheckable(True)
        self.shell_table = ShellConditionTable()
        self.shell_table.hide()
        self.shell_toggle.toggled.connect(self.shell_table.setVisible)
        detail.addWidget(self.shell_toggle, alignment=Qt.AlignmentFlag.AlignLeft)
        detail.addWidget(self.shell_table)
        form = QFormLayout()
        form.setVerticalSpacing(4)
        self.actor = QComboBox()
        self.skill = QComboBox()
        self.target = QComboBox()
        self.points = QDoubleSpinBox()
        self.points.setRange(-100, 100)
        self.points.setDecimals(2)
        self.points.setValue(20)
        self.points.setSuffix(' 个百分点')
        self.level = QSpinBox()
        self.passive_level = QSpinBox()
        self.hits = QSpinBox()
        self.hits.setRange(0, 4)
        self.hits.setValue(1)
        self.post_tick = QCheckBox('回合末全场推进 4.5 步')
        self.post_tick.setChecked(True)
        self.reset_extra_meter = QCheckBox('额外回合清空原行动条')
        self.kethos = QCheckBox('克索司血屠')
        self.kethos.setChecked(True)
        self.active_cast = QCheckBox('本动主动施放技能')
        self.active_cast.setChecked(True)
        self.active_cast.setToolTip('取消勾选时，本动不为敌方克索司累积凝血。')
        self.curtain_active = QCheckBox('净生花幕在场')
        self.curtain_heal = QCheckBox('本动花幕治疗暴击')
        self.curtain_heal.setEnabled(False)
        self.curtain_heal.setToolTip('手动指定当前角色在回合开始时受到一次花幕暴击治疗。')
        self.curtain_active.toggled.connect(self.curtain_heal.setEnabled)
        self.speed_effects = QCheckBox('应用本技能速度效果')
        self.speed_effects.setChecked(True)
        self.speed_effects.setToolTip('千羽、络薇、月夜见应用群体加速，艾莉尔按勾选的暴击治疗叠瑠花种。')
        self.speed_effects.toggled.connect(self.update_heal_controls)
        self.rally_buffs = QPushButton('本动增益')
        self.rally_buffs.clicked.connect(self.edit_buff_gains)
        self.rally_buffs.setToolTip('填写本动实际获得的增益，计算芙蕾雅梦引。')
        self.rally_buffs.hide()
        self.speed_effects.toggled.connect(self.refresh_buff_preview)
        self.team_speed_up = QCheckBox('行动方全队已有速度上升')
        self.team_speed_up.setToolTip('批量设置本次行动前的速度上升状态。')
        self.team_speed_up.toggled.connect(self.apply_team_speed_up)
        self.extra_picker = QComboBox()
        self.extra_picker.setToolTip('结算技能及回合末推进后，由指定友方立即获得额外回合。')
        for box in (self.level, self.passive_level):
            box.setRange(1, 5)
            box.setValue(5)
        self.level.setPrefix('S3 ')
        self.passive_level.setPrefix('S2 ')
        self.doki_levels = QWidget()
        levels = QHBoxLayout(self.doki_levels)
        levels.setContentsMargins(0, 0, 0, 0)
        levels.addWidget(self.level)
        levels.addWidget(self.passive_level)
        for title, field in (
            ('行动角色', self.actor), ('技能', self.skill), ('目标', self.target),
            ('行动条变化', self.points), ('多琪技能等级', self.doki_levels),
            ('刃舞击退命中次数', self.hits),
            ('技能后额外回合', self.extra_picker),
        ):
            form.addRow(title, field)
        self.skill_form = form
        actions.addLayout(form)
        actions.addWidget(self.team_speed_up)
        actions.addWidget(self.speed_effects)
        actions.addWidget(self.rally_buffs)
        actions.addWidget(self.post_tick)
        actions.addWidget(self.reset_extra_meter)
        for boxes in ((self.kethos, self.active_cast), (self.curtain_active, self.curtain_heal)):
            options = QHBoxLayout()
            for box in boxes:
                options.addWidget(box)
            actions.addLayout(options)
        row = QHBoxLayout()
        self.apply_action = QPushButton('模拟本次行动')
        self.apply_action.setObjectName('primary')
        self.apply_action.clicked.connect(self.play)
        row.addWidget(self.apply_action)
        self.undo_button = QPushButton('撤回一步')
        self.undo_button.clicked.connect(self.undo)
        row.addWidget(self.undo_button)
        row.addStretch()
        actions.addLayout(row)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText('这里显示技能效果及多琪每一次拉条。')
        detail.addWidget(self.log, 1)
        model = QLabel('加减速各 30%。受击填独立攻击次数，单个多段技能暂记一次。勾选受伤可触发玄骐。')
        model.setWordWrap(True)
        actions.addWidget(model)
        actions.addStretch()
        self.actor.currentIndexChanged.connect(self.refresh_skills)
        self.actor.currentIndexChanged.connect(self.update_hit_controls)
        self.actor.currentIndexChanged.connect(self.sync_team_speed_up)
        self.skill.currentIndexChanged.connect(self.refresh_targets)

    def edit_quick_action(self, runners, actor, move, extra_actor, replacement_actor, turn, label):
        editor = TurnSimulatorDialog(self, (), self.own_team, action_editor=True)
        editor.setWindowTitle(f'{label} · {runners[actor].name} · 完整条件')
        editor.avatars.update(self.avatars)
        editor.timeline.avatars = editor.avatars
        editor.runners = runners
        editor.extra_actor = extra_actor
        editor.replacement_actor = replacement_actor
        editor.opening_speed = self.quick.opening_speed
        editor.base_seed, editor.turn_number = self.quick.seed, turn
        editor.frames = [('施放前', runners)]
        editor.kethos.setVisible(any(is_hero(unit, KETHOS_IDS, '克索司') for unit in runners))
        editor.kethos.setChecked(self.quick.kethos.isChecked())
        editor.post_tick.setChecked(self.quick.post_tick.isChecked())
        editor.shell_toggle.setChecked(any(unit.shell for unit in runners))
        editor.planned_effects = move
        editor.render()
        editor.actor.setCurrentIndex(editor.actor.findData(actor))
        editor.actor.setEnabled(False)
        if editor.skill.findData(move.skill) >= 0:
            editor.skill.setCurrentIndex(editor.skill.findData(move.skill))
        if editor.target.findData(move.target) >= 0:
            editor.target.setCurrentIndex(editor.target.findData(move.target))
        editor.points.setValue(float(move.points))
        editor.curtain_active.setChecked(move.curtain_crit)
        editor.curtain_heal.setChecked(move.curtain_crit)
        for index, check in editor.heal_checks.items():
            check.setChecked(check.isEnabled() and move.heal_crit)
            overflow = editor.overheal_checks[index]
            overflow.setChecked(overflow.isEnabled() and move.overheal)
        result = editor.action_result if editor.exec() == QDialog.DialogCode.Accepted else None
        editor.deleteLater()
        return result

    def start(self):
        roster = tuple(
            Runner(
                self.roster.item(row, 1).text().strip() or f'角色 {row + 1}',
                self.roster.cellWidget(row, 0).currentData(),
                Fraction(str(self.roster.cellWidget(row, 2).value())),
                Fraction(str(self.roster.cellWidget(row, 3).value())),
                self.roster.cellWidget(row, 4).value(),
                Fraction(3) if self.passive_level.value() >= 3 else Fraction(5, 2),
                strive=self.roster.item(row, 5).checkState() == Qt.CheckState.Checked,
                speed_up_turns=2 if self.roster.item(row, 6).checkState() == Qt.CheckState.Checked else 0,
                speed_down_turns=2 if self.roster.item(row, 7).checkState() == Qt.CheckState.Checked else 0,
                shell=self.roster.item(row, 1).data(Qt.ItemDataRole.UserRole) or '',
                hero_id=self.roster.item(row, 1).data(Qt.ItemDataRole.UserRole + 1),
            )
            for row in range(self.roster.rowCount())
        )
        if not roster or any(unit.base_speed <= 0 for unit in roster):
            self.setup_status.setText('请添加角色并填写每名角色大于 0 的速度。')
            return
        self.opening_speed = max(unit.speed for unit in roster)
        self.runners = advance_to_turn(roster, self.opening_speed)
        self.last_cast = None
        self.extra_actor = None
        self.replacement_actor = None
        self.frames = [('起始行动顺序', self.runners)]
        self.history.clear()
        self.turn_number = 0
        self.log.clear()
        self.base_seed = self.seed.value()
        self.shell_toggle.setChecked(any(unit.shell for unit in roster))
        self.setup_status.clear()
        self.tabs.setTabEnabled(1, True)
        self.tabs.setTabEnabled(2, True)
        self.quick.set_roster(self.runners, self.opening_speed, self.base_seed)
        self.kethos.setVisible(any(is_hero(unit, KETHOS_IDS, '克索司') for unit in roster))
        self.active_cast.setChecked(True)
        self.curtain_active.setChecked(False)
        self.tabs.setCurrentIndex(1)
        self.render()

    def refresh_skills(self):
        actor = self.actor.currentData()
        previous = self.skill.currentData()
        self.skill.blockSignals(True)
        self.skill.clear()
        if actor is not None:
            unit = self.runners[actor]
            for title, (hero, key) in SKILLS.items():
                if skill_matches(unit.name, hero) and not (key == 'chiaki' and unit.chiaki_awakened):
                    self.skill.addItem(title, key)
            self.skill.setCurrentIndex(max(0, self.skill.findData(previous)))
        self.skill.blockSignals(False)
        self.extra_picker.clear()
        self.extra_picker.addItem('无', None)
        if actor is not None:
            for index, unit in enumerate(self.runners):
                if unit.team == self.runners[actor].team:
                    self.extra_picker.addItem(self.caption(unit), index)
        self.refresh_targets()

    def refresh_targets(self):
        skill = self.skill.currentData()
        actor = self.actor.currentData()
        self.target.clear()
        if skill == 'manual':
            self.target.addItem('全体友方（含行动角色）', 'team')
            self.target.addItem('全体敌方', 'enemies')
            if self.action_editor:
                self.target.addItem('本动角色', 'actor')
            for index, unit in enumerate(self.runners):
                self.target.addItem(self.caption(unit), index)
        elif skill == 'moon':
            for index, unit in enumerate(self.runners):
                if index != actor and unit.team == self.runners[actor].team:
                    self.target.addItem(self.caption(unit), index)
        elif skill == 'durand_push':
            for index, unit in enumerate(self.runners):
                if unit.team != self.runners[actor].team:
                    self.target.addItem(self.caption(unit), index)
        self.skill_form.setRowVisible(self.target, skill in ('manual', 'moon', 'durand_push'))
        self.skill_form.setRowVisible(self.points, skill == 'manual')
        self.skill_form.setRowVisible(self.doki_levels, skill == 'doki')
        self.skill_form.setRowVisible(self.hits, skill == 'durand_push')
        self.speed_effects.setVisible(skill in ('qianyu', 'luowei', 'moon', 'ael', 'ael_blessing'))
        self.update_heal_controls()
        self.buff_gains.clear()
        self.refresh_buff_preview()

    def predicted_buff_gains(self):
        actor = self.actor.currentData()
        if actor is None:
            return {}
        move = self.planned_effects
        predicted = default_buff_gains(self.runners, actor, self.skill.currentData(), self.speed_effects.isChecked(),
                                       team_speed_up=bool(move and move.team_speed_up))
        if move:
            for index, count in move.bonus_buffs:
                predicted[index] = min(DREAMGUIDE_LIMIT, predicted.get(index, 0) + count)
        return predicted

    def refresh_buff_preview(self):
        teams = dreamguide_teams(self.runners)
        self.rally_buffs.setVisible(bool(teams))
        self.rally_buffs.setEnabled(self.actor.currentData() is not None)
        total = sum((self.predicted_buff_gains() | self.buff_gains).values())
        self.rally_buffs.setText(f'本动增益 · {total} 次' if total else '本动增益')

    def edit_buff_gains(self):
        actor = self.actor.currentData()
        if actor is None:
            return
        teams = dreamguide_teams(self.runners)
        defaults = self.predicted_buff_gains()
        current = defaults | self.buff_gains
        dialog = QDialog(self)
        dialog.setWindowTitle('本动增益 · 芙蕾雅梦引')
        dialog.resize(445, 0)
        layout = QVBoxLayout(dialog)
        intro = QLabel('填写本动实际获得的增益次数。已知技能增益会预填。右侧为梦引基础拉条，实际进度见行动轴。')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        fields = {}
        for index, unit in enumerate(self.runners):
            if unit.team not in teams:
                continue
            choices = QHBoxLayout()
            field = QSpinBox()
            field.setObjectName(f'buffGains{index}')
            field.setRange(0, DREAMGUIDE_LIMIT)
            field.setValue(current.get(index, 0))
            field.setSuffix(' 次')
            field.setAccessibleName(f'{self.caption(unit)} · 实际获得增益次数')
            points = dreamguide_points(unit)
            amount = QLabel(f'+{field.value() * points}%')
            field.valueChanged.connect(lambda count, label=amount, speed=points: label.setText(f'+{count * speed}%'))
            choices.addWidget(field)
            choices.addWidget(amount)
            choices.addStretch()
            label = QLabel(self.caption(unit))
            label.setTextFormat(Qt.TextFormat.PlainText)
            form.addRow(label, choices)
            fields[index] = field
        layout.addLayout(form)
        controls = QHBoxLayout()
        team = self.runners[actor].team
        whole_team = QPushButton('行动方全队 +1')
        whole_team.setEnabled(team in teams)

        def grant_team_buff():
            for index, field in fields.items():
                if self.runners[index].team == team:
                    field.setValue(field.value() + 1)

        whole_team.clicked.connect(grant_team_buff)
        controls.addWidget(whole_team)
        clear = QPushButton('清空')

        def clear_buffs():
            for field in fields.values():
                field.setValue(0)

        clear.clicked.connect(clear_buffs)
        controls.addWidget(clear)
        controls.addStretch()
        layout.addLayout(controls)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.buff_gains = {index: field.value() for index, field in fields.items()
                               if field.value() != defaults.get(index, 0)}
            self.refresh_buff_preview()
        dialog.deleteLater()

    def update_heal_controls(self):
        actor = self.actor.currentData()
        skill = self.skill.currentData()
        show = skill in ('ael', 'ael_blessing')
        self.meters.setColumnHidden(9, not show)
        self.meters.setColumnHidden(10, skill != 'ael')
        team = self.runners[actor].team if actor is not None else None
        has_curtain = any(unit.team == team and is_hero(unit, AEL_IDS, '艾莉尔') for unit in self.runners)
        self.curtain_active.setVisible(has_curtain)
        self.curtain_heal.setVisible(has_curtain)
        self.active_cast.setVisible(not self.kethos.isHidden())
        for index, check in self.heal_checks.items():
            ally = self.runners[index].team == team
            check.setEnabled(show and ally and self.speed_effects.isChecked())
            self.overheal_checks[index].setEnabled(skill == 'ael' and ally)

    def remember(self):
        self.history.append((self.runners, self.last_cast, self.extra_actor, self.replacement_actor, self.frames,
                             self.turn_number, self.log.toPlainText()))

    def update_hit_controls(self):
        actor = self.actor.currentData()
        for index, (_, _, _, count, damage) in self.condition_rows.items():
            enemy = actor is not None and self.runners[index].team != self.runners[actor].team
            count.setEnabled(enemy)
            damage.setEnabled(enemy and count.hasAcceptableInput() and int(count.text()) > 0)

    def acting_team_speed_boxes(self):
        actor = self.actor.currentData()
        if actor is None:
            return []
        team = self.runners[actor].team
        return [boxes[0] for index, boxes in self.condition_rows.items() if self.runners[index].team == team]

    def apply_team_speed_up(self, enabled):
        for box in self.acting_team_speed_boxes():
            box.setChecked(enabled)

    def sync_team_speed_up(self):
        boxes = self.acting_team_speed_boxes()
        self.team_speed_up.blockSignals(True)
        self.team_speed_up.setEnabled(bool(boxes))
        self.team_speed_up.setChecked(bool(boxes) and all(box.isChecked() for box in boxes))
        self.team_speed_up.blockSignals(False)

    def configured_runner(self, index):
        unit = self.runners[index]
        up, down, strive, _, _ = self.condition_rows[index]
        return replace(unit, speed_up_turns=(unit.speed_up_turns or 2) if up.isChecked() else 0,
                       speed_down_turns=(unit.speed_down_turns or 2) if down.isChecked() else 0,
                       strive=strive.isChecked())

    def show_configured_speed(self, index, row):
        self.meters.item(row, 1).setText(f'{float(self.configured_runner(index).speed):.2f}')

    def condition_checkbox(self, row, column, checked, title, unit):
        box = QCheckBox()
        box.setChecked(checked)
        box.setToolTip(title)
        box.setAccessibleName(f'{self.caption(unit)} · {title}')
        cell = QWidget()
        layout = QHBoxLayout(cell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(box)
        self.meters.setCellWidget(row, column, cell)
        return box

    def next_actors(self):
        if self.replacement_actor is not None:
            return (self.replacement_actor,)
        return (self.extra_actor,) if self.extra_actor is not None else ready_actors(self.runners)

    def render(self):
        ready = self.next_actors()
        self.actor.blockSignals(True)
        self.actor.clear()
        for index in ready:
            self.actor.addItem(self.caption(self.runners[index]), index)
        if len(ready) > 1:
            self.actor.insertItem(0, '选择一个并列分支', None)
            self.actor.setCurrentIndex(0)
        self.actor.blockSignals(False)
        names = ' / '.join(self.caption(self.runners[index]) for index in ready)
        prefix = ('血屠 · 顶替行动' if self.replacement_actor is not None
                  else '额外回合 · 立即行动' if self.extra_actor is not None
                  else '同条并列，先动可能随机' if len(ready) > 1 else '预计下一位')
        self.summary.setText(f'{prefix} · {names}')
        self.undo_button.setEnabled(bool(self.history))
        self.refresh_skills()
        self.playback.set_frames(self.frames, ready)

        ranked = sorted(range(len(self.runners)), key=lambda index: -self.runners[index].meter)
        self.condition_rows.clear()
        self.heal_checks.clear()
        self.overheal_checks.clear()
        self.curtain_heal.setChecked(False)
        self.meters.setRowCount(len(ranked))
        for row, index in enumerate(ranked):
            unit = self.runners[index]
            post = f'{float(self.last_cast[index].meter):.2f}%' if self.last_cast else '—'
            name = self.caption(unit)
            if unit.hymn_turns:
                name += f' · 圣母颂 {unit.hymn_turns}'
            if unit.share_turns:
                name += f' · 使魔 +{float(unit.shared_speed):.0f}'
            if unit.blossom_turns:
                name += f' · 明花彩 {unit.blossom_turns}'
            elif unit.flower_seeds:
                name += f' · 花种 {unit.flower_seeds}'
            if unit.blood_stacks:
                name += f' · 凝血 {unit.blood_stacks}/3'
            elif unit.blood_cooldown:
                name += f' · 血屠冷却 {unit.blood_cooldown}'
            for column, text in enumerate((name, f'{float(unit.speed):.2f}', post,
                                           f'{float(unit.meter):.2f}%')):
                self.meters.setItem(row, column, QTableWidgetItem(text))
            up = self.condition_checkbox(row, 4, bool(unit.speed_up_turns), '速度上升 +30%', unit)
            down = self.condition_checkbox(row, 5, bool(unit.speed_down_turns), '速度下降 −30%', unit)
            strive = self.condition_checkbox(row, 6, unit.strive, '奋进 8 点', unit)
            damage = self.condition_checkbox(row, 8, True, '受到伤害', unit)
            self.heal_checks[index] = self.condition_checkbox(row, 9, False, '本轮接受艾莉尔暴击治疗', unit)
            self.overheal_checks[index] = self.condition_checkbox(row, 10, False, '天予恩宠溢出，额外拉条 10%', unit)
            count = QLineEdit('0')
            count.setValidator(QIntValidator(0, 20, count))
            count.setMaxLength(2)
            count.setAlignment(Qt.AlignmentFlag.AlignCenter)
            count.setToolTip('本次行动中受到的独立攻击次数。奋进每次提升 10%。')
            count.setAccessibleName(f'{self.caption(unit)} · 受击次数')
            self.meters.setCellWidget(row, 7, count)
            self.condition_rows[index] = up, down, strive, count, damage
            count.textChanged.connect(self.update_hit_controls)
            up.toggled.connect(lambda checked, i=index, r=row: self.show_configured_speed(i, r))
            up.toggled.connect(self.sync_team_speed_up)
            down.toggled.connect(lambda checked, i=index, r=row: self.show_configured_speed(i, r))
        self.update_hit_controls()
        self.update_heal_controls()
        self.sync_team_speed_up()
        self.shell_table.fill(self.runners, ranked, self.caption)

    def play(self):
        actor = self.actor.currentData()
        if actor is None:
            self.summary.setText('有角色并列到线。请选择这一轮要查看的先动分支。')
            return
        if self.replacement_actor is None:
            state, replacement, label = intercept_next(self.runners, actor, enabled=self.kethos.isChecked())
            if replacement is not None:
                self.remember()
                self.runners, self.replacement_actor, self.extra_actor = state, replacement, None
                self.frames = [*self.frames, (label, state)]
                self.log.appendPlainText(label)
                self.render()
                return
        try:
            configured = tuple(self.shell_table.rows[index].collect(self.configured_runner(index))
                               for index in range(len(self.runners)))
            start = tuple(unit for unit, _ in configured)
            shell_conditions = {index: condition for index, (_, condition) in enumerate(configured)}
            impacts = {index: (int(count.text()), damage.isChecked())
                       for index, (_, _, _, count, damage) in self.condition_rows.items()
                       if count.isEnabled() and count.hasAcceptableInput() and int(count.text()) > 0}
            trace = []
            granted = self.extra_picker.currentData()
            after, events = cast(
                start, actor, self.skill.currentData(), target=self.target.currentData(),
                points=Fraction(str(self.points.value())), hits=self.hits.value(), level=self.level.value(),
                passive_level=self.passive_level.value(), seed=self.base_seed + self.turn_number,
                impacts=impacts, extra_turn=self.extra_actor is not None or self.replacement_actor is not None,
                reset_extra_meter=self.reset_extra_meter.isChecked() or self.replacement_actor is not None,
                replacement_turn=self.replacement_actor is not None, trace=trace,
                shell_conditions=shell_conditions, speed_effects=self.speed_effects.isChecked(),
                buff_gains=self.predicted_buff_gains() | self.buff_gains if self.planned_effects else self.buff_gains,
                team_speed_up=bool(self.planned_effects and self.planned_effects.team_speed_up),
                flower_targets=self.planned_effects.flower_targets if self.planned_effects else (),
                heal_crits=(index for index, check in self.heal_checks.items()
                            if check.isEnabled() and check.isChecked()),
                overheals=(index for index, check in self.overheal_checks.items()
                           if check.isEnabled() and check.isChecked()),
                curtain_active=self.curtain_active.isChecked() and not self.curtain_active.isHidden(),
                curtain_heal_crit=self.curtain_heal.isChecked(),
                kethos_enabled=self.kethos.isChecked(),
                active_cast=self.active_cast.isChecked() or self.active_cast.isHidden(),
            )
        except ValueError as error:
            self.summary.setText(str(error))
            return
        self.remember()
        self.turn_number += 1
        self.last_cast = after
        self.extra_actor = granted
        self.replacement_actor = None
        post, self.runners = finish_turn(after, self.opening_speed, post_tick=self.post_tick.isChecked(),
                                         extra_actor=granted)
        self.frames = [('施放前', start), *trace, ('技能结算', after)]
        if self.post_tick.isChecked():
            self.frames.append(('回合结束 · 全场自然推进', post))
        if granted is not None:
            label = f'{self.runners[granted].name} 获得额外回合'
            self.frames.append((label, self.runners))
            events = (*events, label)
        elif self.runners != post:
            self.frames.append(('下一位到线', self.runners))
        ready = self.next_actors()
        if len(ready) == 1:
            state, replacement, label = intercept_next(self.runners, ready[0], enabled=self.kethos.isChecked())
            if replacement is not None:
                self.runners, self.replacement_actor, self.extra_actor = state, replacement, None
                self.frames.append((label, state))
                events = (*events, label)
        action_title = self.skill.currentText()
        self.log.appendPlainText('\n'.join((
            f'{self.turn_number}. {self.caption(after[actor])} · {action_title}', *events,
        )))
        if self.action_editor:
            self.action_result = QuickAction(actor, action_title, after, self.runners, self.frames,
                                             self.extra_actor, self.replacement_actor)
            self.accept()
            return
        self.render()

    def undo(self):
        if self.history:
            (self.runners, self.last_cast, self.extra_actor, self.replacement_actor, self.frames,
             self.turn_number, log) = self.history.pop()
            self.log.setPlainText(log)
            self.render()
