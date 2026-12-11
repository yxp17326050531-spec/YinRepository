"""Two-team action progress chart used by the desktop turn simulator."""

from math import ceil

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget

from artwork import hero_portrait
from turn_simulator import ready_actors


class TurnPlayback(QWidget):
    def __init__(self, own_team, avatars, action=None):
        super().__init__()
        self.frames = ()
        self.final_focus = None
        self.focus_by_frame = {}
        self.extent = 120
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.timeline = TurnTimeline(own_team, avatars)
        layout.addWidget(self.timeline)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setAccessibleName('行动轨迹步骤')
        self.slider.valueChanged.connect(self.show_frame)
        self.slider.sliderPressed.connect(self.stop)
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        self.button = QPushButton('播放')
        self.button.clicked.connect(self.toggle)
        self.timer = QTimer(self)
        self.timer.setInterval(340)
        self.timer.timeout.connect(self.tick)
        controls = QHBoxLayout()
        controls.addWidget(self.label, 1)
        if action is not None:
            controls.addWidget(action)
        controls.addWidget(self.button)
        for title, callback in (('施放前', lambda: self.slider.setValue(0)),
                                ('上一步', lambda: self.slider.setValue(self.slider.value() - 1)),
                                ('下一步', lambda: self.slider.setValue(self.slider.value() + 1)),
                                ('结算后', lambda: self.slider.setValue(self.slider.maximum()))):
            button = QPushButton(title)
            button.clicked.connect(callback)
            controls.addWidget(button)
        layout.addLayout(controls)
        layout.addWidget(self.slider)

    def set_frames(self, frames, final_focus=None, *, focus_by_frame=None):
        self.stop()
        self.frames, self.final_focus = frames, final_focus
        self.focus_by_frame = focus_by_frame or {}
        self.extent = max(120, ceil(max(unit.meter for _, frame in frames for unit in frame) / 20) * 20)
        self.slider.setMaximum(len(frames) - 1)
        self.slider.setValue(self.slider.maximum())
        self.show_frame(self.slider.value())
        self.button.setEnabled(len(frames) > 1)

    def show_frame(self, index):
        if not self.frames:
            return
        title, runners = self.frames[index]
        self.label.setText(f'{index + 1} / {len(self.frames)} · {title}')
        focus = self.focus_by_frame.get(index)
        if focus is None:
            focus = self.final_focus if index == len(self.frames) - 1 else None
        if focus is None:
            focus = ready_actors(runners)
        self.timeline.set_frame(runners, focus, self.extent)

    def stop(self):
        self.timer.stop()
        self.button.setText('播放')

    def toggle(self):
        if self.timer.isActive():
            self.stop()
        elif len(self.frames) > 1:
            if self.slider.value() == self.slider.maximum():
                self.slider.setValue(0)
            self.button.setText('暂停')
            self.timer.start()

    def tick(self):
        self.slider.setValue(self.slider.value() + 1)
        if self.slider.value() == self.slider.maximum():
            self.stop()


class TurnTimeline(QWidget):
    def __init__(self, own_team, avatars):
        super().__init__()
        self.setMinimumHeight(206)
        self.setMinimumWidth(430)
        self.own_team = own_team
        self.avatars = avatars
        self.runners = ()
        self.focus = ()
        self.extent = 120

    def set_frame(self, runners, focus=(), extent=None):
        self.runners = runners
        self.focus = focus
        self.extent = extent or max(120, ceil(max((row.meter for row in runners), default=0) / 20) * 20)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor('#161919'))
        left, right = 72, self.width() - 40
        meter_y = self.height() - 25
        bottom = meter_y + 17

        def x(meter):
            return left + (right - left) * float(meter / self.extent)

        divisions = 20 if self.extent <= 200 else int(ceil(self.extent / 100)) * 20
        for mark in sorted(set(range(0, self.extent, divisions)) | {100, self.extent}):
            marker = x(mark)
            is_ready = mark == 100
            painter.setPen(QPen(QColor('#e4bf76' if is_ready else '#393d38'), 1,
                                Qt.PenStyle.DashLine if is_ready else Qt.PenStyle.SolidLine))
            painter.drawLine(round(marker), 17, round(marker), meter_y)
            painter.setPen(QColor('#e4bf76' if is_ready else '#a5aba4'))
            painter.drawText(QRectF(marker - 24, bottom - 11, 48, 15), Qt.AlignmentFlag.AlignCenter, f'{mark}%')

        for lane, team in enumerate((self.own_team or 'A', 'A' if self.own_team == 'B' else 'B')):
            y = 45 + lane * ((meter_y - 32) // 2)
            color = QColor('#87d9cc' if lane == 0 else '#bba9ea')
            painter.setPen(QPen(color, 1))
            painter.drawText(QRectF(10, y - 10, 53, 20), Qt.AlignmentFlag.AlignCenter,
                             ('己方' if not lane else '敌方') if self.own_team else f'{team} 方')
            painter.setPen(QPen(QColor('#4c5650'), 1))
            painter.drawLine(left, y + 23, right, y + 23)
            members = sorted(((i, row) for i, row in enumerate(self.runners) if row.team == team),
                             key=lambda pair: pair[1].meter)
            gap = min(58, (right - left) / max(1, len(members) - 1))
            centers = []
            for _, unit in members:
                centers.append(max(x(unit.meter), centers[-1] + gap if centers else left))
            for index in reversed(range(len(centers))):
                limit = centers[index + 1] - gap if index + 1 < len(centers) else right
                centers[index] = min(centers[index], limit)
            for (index, unit), center in zip(members, centers):
                marker = x(unit.meter)
                painter.setPen(QPen(color, 2 if index in self.focus else 1))
                painter.drawLine(round(center), y + 15, round(marker), y + 23)
                painter.setBrush(color)
                painter.drawEllipse(QRectF(marker - 2, y + 21, 4, 4))
                face = QRectF(center - 15, y - 17, 30, 30)
                hero_id, override = self.avatars.get(unit.name, (None, None))
                icon = hero_portrait(unit.name, 30, override, hero_id=hero_id)
                if icon.isNull():
                    painter.setBrush(QColor('#2b3230'))
                    painter.drawEllipse(face)
                    painter.drawText(face, Qt.AlignmentFlag.AlignCenter, unit.name[:1] or '？')
                else:
                    painter.save()
                    clip = QPainterPath()
                    clip.addEllipse(face)
                    painter.setClipPath(clip)
                    painter.drawPixmap(face, icon, QRectF(icon.rect()))
                    painter.restore()
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawEllipse(face)
                painter.setPen(QColor('#f6e2af' if unit.meter >= 100 else '#e5eae4'))
                label = painter.fontMetrics().elidedText(unit.name, Qt.TextElideMode.ElideRight, int(gap + 3))
                painter.drawText(QRectF(center - 31, y + 24, 62, 16), Qt.AlignmentFlag.AlignCenter, label)
                painter.drawText(QRectF(center - 34, y + 39, 68, 16), Qt.AlignmentFlag.AlignCenter,
                                 f'{float(unit.meter):.1f}%')
