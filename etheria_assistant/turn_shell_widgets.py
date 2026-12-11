"""Editable shell presets and scenario conditions for the action-order dialog."""

from dataclasses import replace
from fractions import Fraction

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QHeaderView, QLabel,
    QSpinBox, QStackedWidget, QTableWidget, QTableWidgetItem,
)

from turn_shells import PULL_SHELLS, ShellCondition


class ShellInputs:
    def __init__(self, unit, roster, index, caption):
        self.unit = unit
        self.roster = roster
        self.index = index
        self.caption = caption
        self.shell = QComboBox()
        self.shell.addItem('无 / 未导入', '')
        for name in PULL_SHELLS:
            self.shell.addItem(name, name)

        self.awakened = QCheckBox('已觉醒')
        self.counter = QSpinBox()
        self.trigger = QStackedWidget()
        self.target = QComboBox()
        self.damage = QDoubleSpinBox()
        self.damage.setRange(0, 1000)
        self.damage.setDecimals(2)
        self.damage.setPrefix('累计受伤 ')
        self.damage.setSuffix('%')
        self.resisted = QCheckBox('本轮抵抗减益')
        for field in (QLabel('自动统计敌方行动'), self.target, self.damage, self.resisted):
            self.trigger.addWidget(field)
        self.shell.setCurrentIndex(max(0, self.shell.findData(unit.shell)))
        self.shell.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        name = self.shell.currentData()
        self.awakened.setEnabled(bool(name))
        self.awakened.setChecked(self.unit.shell_awakened if name == self.unit.shell else True)
        counts = name in ('千兆字节', '萤灯使者')
        cooldown = name in ('灯塔', '胡狼卫士')
        self.counter.setEnabled(counts or cooldown)
        self.counter.setRange(0, 2 if counts else 9)
        self.counter.setPrefix('累计 ' if counts else '冷却 ' if cooldown else '')
        current = self.unit.shell_count if counts else self.unit.shell_cooldown
        self.counter.setValue(current if name == self.unit.shell else 0)
        self.trigger.setEnabled(bool(name))
        self.trigger.setCurrentIndex({'灯塔': 2, '死神脚步': 3, '胡狼卫士': 1, '萤灯使者': 1}.get(name, 0))
        self.damage.setValue(0)
        self.resisted.setChecked(False)
        self.target.clear()
        self.target.addItem('选择当前生命最低队友' if name == '萤灯使者' else '本轮无追击 / 选择敌方', None)
        for i, unit in enumerate(self.roster):
            ally = i != self.index and unit.team == self.unit.team
            enemy = unit.team != self.unit.team
            if (name == '萤灯使者' and ally) or (name == '胡狼卫士' and enemy):
                self.target.addItem(self.caption(unit), i)

    def collect(self, runner):
        name = self.shell.currentData()
        return replace(runner, shell=name, shell_awakened=self.awakened.isChecked(),
                       shell_count=self.counter.value() if name in ('千兆字节', '萤灯使者') else 0,
                       shell_cooldown=self.counter.value() if name in ('灯塔', '胡狼卫士') else 0), ShellCondition(
                           target=self.target.currentData(), damage_percent=Fraction(str(self.damage.value())),
                           resisted=self.resisted.isChecked())


class ShellConditionTable(QTableWidget):
    def __init__(self):
        super().__init__(0, 5)
        self.rows = {}
        self.setObjectName('turnShellConditions')
        self.setHorizontalHeaderLabels(['角色', '智壳', '觉醒', '当前状态', '本轮触发条件'])
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.setColumnWidth(1, 100)
        self.setColumnWidth(2, 75)
        self.setColumnWidth(3, 84)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(29)
        self.setMaximumHeight(184)
        self.setToolTip('累计和冷却随推演更新，可手动设置中途状态。萤灯使者按你选定的当前生命最低队友结算。')

    def fill(self, runners, order, caption):
        self.rows.clear()
        self.setRowCount(len(order))
        for row, index in enumerate(order):
            unit = runners[index]
            item = QTableWidgetItem(caption(unit))
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.setItem(row, 0, item)
            inputs = ShellInputs(unit, runners, index, caption)
            self.rows[index] = inputs
            for column, field in enumerate((inputs.shell, inputs.awakened, inputs.counter, inputs.trigger), 1):
                self.setCellWidget(row, column, field)
