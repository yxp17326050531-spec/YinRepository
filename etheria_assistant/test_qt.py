"""Offscreen integration tests for real Qt widgets and persistence."""
import copy
import json
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QPlainTextEdit, QCheckBox, QLabel, QComboBox, QMessageBox
from qt_app import MainWindow, Editor, VERSION
from core import decode_battle, load_mappings
from storage import Archive
from test_core import battle_body, pcapng, tcp, frame
from equipment import normalize_filters
from test_equipment import gear, attr

class QtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.archive=Archive(self.temp.name)
        self.window=MainWindow(self.archive); self.window.navigate(0)
        self.battle=decode_battle(battle_body(),load_mappings()); self.battle['capture_time']=1700000000.25
        self.bid=self.archive.save_battle(self.battle,'Qt test'); self.window.current_id=self.bid; self.window.live_id=self.bid
        self.window.refresh_all(); self.app.processEvents()
    def tearDown(self):
        self.window.close(); self.app.processEvents()
        for h in self.archive.logger.handlers[:]:h.close(); self.archive.logger.removeHandler(h)
        self.temp.cleanup()
    def modal(self,operation):
        def run():
            d=QApplication.activeModalWidget()
            self.assertIsInstance(d,Editor)
            try:operation(d)
            finally:
                if d.isVisible():d.reject()
        QTimer.singleShot(0,run)
    def test_sidebar_and_window_title_show_the_same_full_version(self):
        self.assertEqual(self.window.version_label.text(),VERSION)
        self.assertTrue(self.window.windowTitle().endswith(VERSION))
        self.assertEqual(self.window.version_label.toolTip(),VERSION)

    def test_startup_update_prompts_before_preparing_a_download(self):
        from PySide6.QtTest import QTest

        controller = self.window.updates
        release = {'version': '9.9.9-calc-test', 'notes': '示例'}
        seen = []
        answer = QTimer(self.window)

        def dismiss():
            dialog = QApplication.activeModalWidget()
            if isinstance(dialog, QMessageBox):
                seen.append(dialog.text())
                dialog.defaultButton().click()

        with (patch('update_widgets.updater.install_root', return_value=Path(self.temp.name)),
              patch('update_widgets.updater.check', return_value=release) as check,
              patch('update_widgets.updater.prepare') as prepare):
            answer.timeout.connect(dismiss)
            answer.start(10)
            controller.startup_check.start(1)
            deadline = time.monotonic() + 2
            while not seen and time.monotonic() < deadline:
                QTest.qWait(25)
            answer.stop()
            check.assert_called_once_with(VERSION)
            prepare.assert_not_called()
            self.assertEqual(len(seen), 1)
            self.assertIn(release['version'], seen[0])
            self.assertTrue(controller.button.isEnabled())

    def test_theme_changes_live_and_persists_with_nicknames_and_team_sides(self):
        self.archive.save_settings({'own_nickname': '示例甲#1001'})
        self.archive.set_review(self.bid, names={'A': '示例甲#1001', 'B': '示例乙#1002'})
        self.window.preferences.update(self.archive.settings())
        self.window.refresh_all()
        expected = ['示例甲#1001 · 己方', '示例乙#1002 · 敌方']
        titles = lambda window: [window.team_titles[team].text() for team in ('A', 'B')]
        self.assertEqual(self.window.theme_picker.currentData(), 'gold')
        self.assertEqual(self.window.gear_overview.radar.theme, 'gold')
        self.assertEqual(titles(self.window), expected)
        self.assertTrue(self.window.overview_header.property('decorated'))
        self.assertTrue(all(not button.icon().isNull() for button in self.window.nav.buttons()))
        self.window.navigate(5)
        self.assertFalse(self.window.overview_header.property('decorated'))
        self.window.theme_picker.setCurrentIndex(self.window.theme_picker.findData('classic'))
        self.assertEqual(self.archive.settings()['interface_theme'], 'classic')
        self.assertEqual(self.window.gear_overview.radar.theme, 'classic')
        self.window.navigate(0)
        self.assertFalse(self.window.overview_header.property('decorated'))
        self.assertEqual(titles(self.window), expected)
        reopened = MainWindow(self.archive)
        try:
            self.assertEqual(reopened.theme_picker.currentData(), 'classic')
            self.assertEqual(reopened.gear_overview.radar.theme, 'classic')
            reopened.browse_battle(self.bid)
            self.assertEqual(titles(reopened), expected)
            reopened.theme_picker.setCurrentIndex(reopened.theme_picker.findData('gold'))
            self.assertTrue(reopened.overview_header.property('decorated'))
            self.assertEqual(titles(reopened), expected)
        finally:
            reopened.close()

    def test_hidden_statistics_are_lazy_and_use_lightweight_dataset(self):
        with patch.object(self.archive,'dataset',side_effect=AssertionError('full export on tab switch')):
            with patch.object(self.archive,'analysis_dataset',wraps=self.archive.analysis_dataset) as build:
                self.window.refresh_all();self.assertEqual(build.call_count,0)
                self.window.navigate(1);self.assertEqual(build.call_count,1)
                self.window.navigate(3);self.window.navigate(1);self.assertEqual(build.call_count,1)
                self.window.stats_min.setValue(2);self.assertEqual(build.call_count,1)

    def test_delete_key_only_applies_to_focused_table_and_mappings_support_multi_delete(self):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        self.window.show();self.window.navigate(3);self.window.history_table.selectAll()
        self.window.navigate(5);self.window.own_nickname.setText('AB');self.window.own_nickname.setCursorPosition(0)
        self.window.own_nickname.setFocus();QTest.keyClick(self.window.own_nickname,Qt.Key.Key_Delete)
        self.assertEqual(self.archive.history()[0],1);self.assertEqual(self.window.own_nickname.text(),'B')
        for identifier in ('9999001','9999002'):self.archive.set_mapping('heroes',identifier,'SyntheticBatch')
        self.window.mapping_changed();self.window.navigate(4);self.window.map_query.setText('SyntheticBatch')
        self.window.mapping_table.setFocus();self.window.mapping_table.selectAll()
        QTest.keyClick(self.window.mapping_table,Qt.Key.Key_Delete);self.app.processEvents()
        self.assertEqual(self.window.mapping_table.rowCount(),0)
        self.window.undo_mapping_delete();self.assertEqual(self.window.mapping_table.rowCount(),2)
        b=copy.deepcopy(self.battle);b['capture_time']+=50;self.archive.save_battle(b,'second')
        self.window.navigate(3);self.window.history_table.setFocus();self.app.processEvents()
        table=self.window.history_table
        QTest.mouseClick(table.viewport(),Qt.MouseButton.LeftButton,pos=table.visualRect(table.model().index(0,0)).center())
        QTest.mouseClick(table.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,
                         table.visualRect(table.model().index(1,0)).center())
        self.assertEqual(len(self.window.selected_ids()),2)
        QTest.keyClick(table,Qt.Key.Key_Delete);self.assertEqual(self.archive.history()[0],0)
        self.window.restore_history();self.assertEqual(self.archive.history()[0],2)

    def test_filtered_batch_delete_crosses_pages_and_search_survives_navigation(self):
        from test_battle_metadata import unique_battle
        for i in range(105):
            b=unique_battle(200+i);b['teams']={t:units[:3] for t,units in b['teams'].items()}
            b['participants']=[{'nickname':'FindMe#1234','team':'A'}];self.archive.save_battle(b,'synthetic')
        self.window.history_filter.setCurrentText('GVG');self.window.history_search.setText('FindMe');self.window.apply_history_search()
        self.assertEqual(len(self.window.history_ids),100);self.assertIn('105',self.window.history_search_info.text())
        self.window.history_page(1);self.assertEqual(len(self.window.history_ids),5)
        self.window.browse_battle(self.window.history_ids[0]);self.window.back_to_history()
        self.assertEqual(self.window.history_query,'FindMe');self.assertEqual(self.window.history_offset,100)
        self.window.delete_filtered_history();self.assertEqual(self.archive.history(sample_kind='GVG')[0],0)
        self.assertEqual(self.archive.history()[0],1)
        self.window.restore_history();self.assertEqual(self.archive.history(sample_kind='GVG')[0],105)

    def test_own_nickname_setting_saves_refreshes_result_and_clears(self):
        from capture import CaptureJob
        from test_rating_results import opening,ending
        job=CaptureJob(lambda k,d:self.window.handle_event(k,d),20001,load_mappings(),self.archive)
        bid=opening(job,2000000000,swapped=True);ending(job,stamp=2000000010)
        self.window.browse_battle(bid)
        self.window.own_nickname.setText('First#1234');self.window.save_preferences()
        self.assertEqual(self.archive.settings()['own_nickname'],'First#1234')
        self.assertEqual(self.window.battle_info.text(),'胜利')
        self.window.own_nickname.setText('Second');self.window.save_preferences()
        self.assertEqual(self.window.battle_info.text(),'失败')
        self.window.clear_player_identity()
        self.assertEqual(self.window.own_nickname.text(),'')
        self.assertIsNone(self.archive.context(bid)['own_team'])
    def test_confirm_b_side_updates_result_labels_and_keeps_protocol_roster(self):
        self.archive.set_context(self.bid,'A','BP排位')
        original=copy.deepcopy(self.archive.get(self.bid)['original'])
        def edit(d):
            d.findChildren(QComboBox)[0].setCurrentText('B 方是我'); d.commit()
        self.modal(edit);self.window.edit_context(self.bid)
        self.assertIn('失败',self.window.battle_info.text())
        self.assertEqual(self.window.team_outcomes['A'].text(),'胜')
        self.assertEqual(self.window.team_outcomes['B'].text(),'负')
        self.assertIn('己方',self.window.team_titles['B'].text())
        self.assertEqual(self.window.team_titles['B'].objectName(),'ownTeam')
        self.assertEqual(self.archive.get(self.bid)['original'],original)
        self.assertEqual(self.window.history_table.item(0,5).text(),'失败')

    def test_history_type_filter_applies_to_navigation_and_return(self):
        self.archive.set_classification(self.bid,'BP排位')
        b=copy.deepcopy(self.battle);b['capture_time']+=1
        arena=self.archive.save_battle(b,'arena');self.archive.set_classification(arena,'竞技场')
        self.window.history_filter.setCurrentText('BP排位')
        self.assertEqual(self.window.history_ids,[self.bid])
        self.window.browse_battle(self.bid)
        self.assertEqual(self.window.battle_jump.count(),1)
        self.window.step_battle(-1);self.assertEqual(self.window.current_id,self.bid)
        self.window.browse_battle(arena);self.window.back_to_history()
        self.assertIsNone(self.window.history_filter.currentData())
        self.assertIn(arena,self.window.selected_ids())

    def test_remember_player_checkbox_and_named_observer_victor(self):
        from capture import CaptureJob
        from test_player_identity import round_start
        from test_core import scalar
        events=[];job=CaptureJob(lambda k,d:events.append((k,d)),20001,load_mappings(),self.archive)
        bid=round_start(job,2000000000)
        job.engine.message(0x6004,scalar(1,383)+scalar(6,17),2000000010,'one')
        self.archive.set_review(bid,'B')
        for kind,data in events:self.window.handle_event(kind,data)
        def edit(d):
            d.findChildren(QComboBox)[0].setCurrentText('B 方是我')
            check=next(c for c in d.findChildren(QCheckBox) if '记住所选玩家' in c.text())
            self.assertTrue(check.isEnabled());check.setChecked(True);d.commit()
        self.modal(edit);self.window.edit_context(bid)
        self.assertIn('胜利',self.window.battle_info.text())
        self.assertTrue(self.archive.settings()['own_player_key'])
        self.archive.set_perspective(bid,None)
        self.archive.save_settings({'own_player_key':'f'*64});self.window.refresh_all()
        self.assertIn('SyntheticTwo',self.window.battle_info.toolTip())
        self.assertIn('己方待确认',self.window.battle_info.toolTip())
        self.archive.set_classification(bid,'回放/观战');self.window.refresh_all()
        self.assertIn('不计本人战绩',self.window.battle_info.toolTip())
        self.assertEqual(self.window.team_titles['B'].text(),'SyntheticTwo')
        self.window.clear_player_identity();self.assertIsNone(self.archive.settings()['own_player_key'])

    def test_eight_characters_and_full_attributes_fit_a_normal_window(self,windows=None):
        from PySide6.QtCore import QPoint,QRect
        from PySide6.QtTest import QTest
        b=copy.deepcopy(self.battle);b['capture_time']+=100
        names=list(load_mappings()['heroes'])[:8]
        for ti,team in enumerate(('A','B')):
            base=b['teams'][team][0];b['teams'][team]=[]
            for i in range(4):
                u=copy.deepcopy(base);u['hero_id']=int(names[ti*4+i])
                u['percent_attributes_tentative']={'crit':77.8,'crit_damage':245.5,'effect_hit':42.1,'effect_resist':15.2}
                u['attributes_raw'] += [(n<<8)|tag for tag,n in [(171,121),(174,187),(41,73),(58,116),(80,63),(83,74)]]
                b['teams'][team].append(u)
        bid=self.archive.save_battle(b,'synthetic eight');self.window.browse_battle(bid);self.window.show()
        for width,height in windows or ((1280,800),(2048,1017),(1366,768),(1280,800)):
            self.window.resize(width,height)
            # Font polishing, reflow and scrollbar removal can each post a
            # layout request. Wait for convergence, then keep the exact bounds
            # and clipping checks below; two processEvents calls are not enough.
            for _ in range(50):
                QTest.qWait(10)
                viewport=self.window.battle_scroll.viewport()
                cards=[roster.itemAt(i).widget() for roster in self.window.team_layouts.values() for i in range(roster.count())]
                metrics=[w for c in cards for w in c.findChildren(QLabel) if w.objectName() in ('speed','statValue')]
                values_fit=all(w.width()>=w.sizeHint().width() and w.height()>=w.sizeHint().height() for w in metrics)
                if values_fit and all(viewport.rect().contains(QRect(c.mapTo(viewport,QPoint(0,0)),c.size())) for c in cards) and not any((self.window.battle_scroll.horizontalScrollBar().maximum(),self.window.battle_scroll.verticalScrollBar().maximum())):
                    break
            viewport=self.window.battle_scroll.viewport();count=0
            for roster in self.window.team_layouts.values():
                self.assertEqual(roster.count(),4)
                for i in range(roster.count()):
                    card=roster.itemAt(i).widget();rect=QRect(card.mapTo(viewport,QPoint(0,0)),card.size())
                    self.assertTrue(viewport.rect().contains(rect),(width,height,rect,viewport.rect(),getattr(card,'configuration',None),card.minimumSizeHint(),card.minimumWidth(),card.root.minimumSize(),[(c.minimumWidth(),c.minimumSizeHint().width(),c.layout().minimumSize().width()) for c in card.cells]));count+=1
                    for metric in card.findChildren(QLabel):
                        if metric.objectName() in ('speed','statValue'):
                            self.assertGreaterEqual(metric.width(),metric.sizeHint().width(),metric.accessibleName())
                            self.assertGreaterEqual(metric.height(),metric.sizeHint().height(),metric.accessibleName())
            self.assertEqual(count,8)
            self.assertEqual(self.window.battle_scroll.horizontalScrollBar().maximum(),0)
            self.assertEqual(self.window.battle_scroll.verticalScrollBar().maximum(),0)
        self.assertFalse(self.window.record_info.isVisible());self.assertFalse(self.window.capture_info.isVisible())

    def test_eight_character_layout_handles_wider_windows_font_metrics(self):
        # An extra 5px per glyph reproduces a minimum-width overflow with the
        # former inline percentage row, without requiring a proprietary font.
        style=self.window.styleSheet()
        self.window.setStyleSheet(style+'\nQLabel#attributeTitle, QLabel#statValue, QLabel#speed {letter-spacing:5px;}')
        self.test_eight_characters_and_full_attributes_fit_a_normal_window()

    def test_opening_track_orders_speed_applies_opening_dreamguide_and_marks_ties(self):
        from PySide6.QtTest import QTest

        battle = copy.deepcopy(self.battle)
        battle['capture_time'] += 100
        roster = {
            'A': [(32351, 403, []), (31253, 377, [1051]), (32601, 351, [1051]), (32401, 292, [])],
            'B': [(40901, 324, [1051]), (32101, 305, []), (30051, 287, []), (33101, 251, [])],
        }
        for team, specs in roster.items():
            battle['teams'][team] = [dict(battle['teams'][team][0], hero_id=hero_id,
                                          effects_raw=effects, stats={'speed': speed})
                                      for hero_id, speed, effects in specs]
        bid = self.archive.save_battle(battle, 'synthetic opening turn')
        self.window.browse_battle(bid)
        self.window.resize(1050, 700)
        self.window.show()
        strip = self.window.opening_turn

        def metrics():
            return [tile.findChild(QLabel, 'openingMetric') for tile, _ in strip.track.markers]

        QTest.qWait(50)
        self.assertEqual([w.text() for w in metrics()], ['403','377','351','324','305','292','287','251'])
        self.assertIn('A 方', metrics()[0].accessibleName())
        self.assertIn('B 方', metrics()[3].accessibleName())
        from opening_turn_widgets import OpeningTurnStrip
        forecast = OpeningTurnStrip()
        self.addCleanup(forecast.deleteLater)
        forecast.resize(strip.width(), strip.height())
        forecast.set_rows(strip.rows, strip.own_team, strip.portraits)
        strip = forecast
        strip.forecast.click()
        QTest.qWait(50)
        values = metrics()
        self.assertEqual(values[-1].text(), '100%')
        self.assertEqual(strip.title.text(), '首次到线')
        self.assertIn('面板速度 377', values[-1].accessibleName())
        self.assertIn('开场 16%', values[-1].accessibleName())
        self.assertIn('戍卫触发梦引 · +8 个百分点', values[-1].accessibleName())
        self.assertIn('预计先到 100%', values[-1].accessibleName())
        self.assertEqual(values[-2].text(), '93.7%')
        self.assertIn('开场 8%', next(w.accessibleName() for w in values if '351' in w.accessibleName()))
        self.assertNotIn('梦引', next(w.accessibleName() for w in values if '324' in w.accessibleName()))
        tiles = [tile for tile, _ in strip.track.markers]
        self.assertTrue(all(left.geometry().right() < right.x() for left, right in zip(tiles, tiles[1:])))
        self.assertLess(tiles[-1].geometry().right(), strip.track.width())

        teams = copy.deepcopy(self.window.latest['teams'])
        teams['B'][0]['stats']['speed'] = 403
        teams['B'][0]['manual'] = {'matrices': []}
        teams['B'][3]['hero_id'] = 31251
        teams['A'][1]['manual'] = {'matrices': []}
        strip.set_roster(teams, 'B', {})
        self.assertEqual(strip.title.text(), '随机先动')
        self.assertEqual([w.text() for w in metrics()][-2:], ['100%', '100%'])
        self.assertIn('己方', metrics()[-1].accessibleName())
        # Dreamguide checks the recipient's opening buff, independently of Freya's own set.
        self.assertIn('+4 个百分点', next(w.accessibleName() for w in metrics() if '面板速度 351' in w.accessibleName()))
        self.assertNotIn('戍卫触发梦引', next(w.accessibleName() for w in metrics() if '面板速度 377' in w.accessibleName()))
        teams['B'][0]['stats'].pop('speed')
        strip.set_roster(teams, 'B', {})
        self.assertEqual(strip.title.text(), '到线待定')
        self.assertTrue(all(w.text() == '—' for w in metrics()))
        self.assertEqual(self.archive.get(bid)['original']['teams'], battle['teams'])

    def test_ss7_opening_dizzy_and_freya_advance_flows_into_simulator(self):
        from turn_simulator_dialog import TurnSimulatorDialog

        confirmed = [{'name': '戍卫', 'threshold': 8, 'confidence': '已对照样本'}]
        units = {
            'A': [
                {'hero_id': 31253, 'hero_name': '芙蕾雅', 'stats': {'speed': 345},
                 'matrix_effects_candidates': confirmed},
                {'hero_id': 32902, 'hero_name': '女王·迪兹', 'stats': {'speed': 320},
                 'matrix_effects_candidates': confirmed},
                {'hero_id': 30051, 'hero_name': '多琪', 'stats': {'speed': 301},
                 'matrix_effects_candidates': [{'name': '戍卫', 'threshold': 8, 'confidence': '候选'}]},
            ],
            'B': [{'hero_id': 12345, 'hero_name': '敌方', 'stats': {'speed': 400},
                   'matrix_effects_candidates': confirmed}],
        }
        strip = self.window.opening_turn
        strip.set_roster(units, 'A', {})
        self.assertEqual([row.advance for row in strip.rows], [16, 33, 4, 0])
        self.assertIn('迪兹开场自拉 · +25 个百分点', strip.rows[1].advance_description)
        dialog = TurnSimulatorDialog(self.window, strip.rows, 'A')
        self.addCleanup(dialog.deleteLater)
        self.assertEqual([dialog.roster.cellWidget(row, 3).value() for row in range(4)],
                         [16, 33, 4, 0])
        self.assertIn('迪兹', dialog.actor.currentText())

        units['A'].pop(0)
        strip.set_roster(units, 'A', {})
        dizzy = strip.rows[0]
        self.assertEqual(dizzy.advance, 25)
        self.assertEqual(dizzy.arrival * dizzy.speed, 75)

    def test_turn_simulator_uses_displayed_roster_and_can_undo_doki(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        from turn_simulator_dialog import TurnSimulatorDialog

        roster = {
            'A': [
                {'hero_id': 30051, 'hero_name': '多琪', 'stats': {'speed': 380}},
                {'hero_id': 12345, 'hero_name': '队友', 'stats': {'speed': 300}},
            ],
            'B': [{'hero_id': 12346, 'hero_name': '敌人', 'stats': {'speed': 370}}],
        }
        self.window.opening_turn.set_roster(roster, 'A', {})
        observed = {}

        def interact():
            dialog = QApplication.activeModalWidget()
            if not isinstance(dialog, TurnSimulatorDialog):
                return
            try:
                observed['roster'] = dialog.roster.rowCount()
                observed['tab'] = dialog.tabs.tabText(dialog.tabs.currentIndex())
                observed['opening'] = dialog.opening_summary.title.text()
                observed['first'] = dialog.summary.text()
                observed['enemy'] = dialog.meters.item(1, 0).text()
                dialog.skill.setCurrentIndex(dialog.skill.findData('doki'))
                dialog.play()
                observed['eighth'] = '第 8 次' in dialog.log.toPlainText()
                observed['overflow'] = dialog.meters.item(0, 2).text()
                dialog.undo()
                observed['undo'] = dialog.log.toPlainText()
                observed['restored'] = dialog.summary.text()
            finally:
                dialog.reject()

        QTimer.singleShot(0, interact)
        self.window.turn_simulator_button.click()
        self.assertEqual(self.window.turn_simulator_button.text(), '行动条分析')
        self.assertEqual(observed['tab'], '首动推演')
        self.assertEqual(observed['opening'], '首次到线')
        self.assertEqual(observed['roster'], 3)
        self.assertIn('多琪', observed['first'])
        self.assertIn('敌人', observed['enemy'])
        self.assertTrue(observed['eighth'])
        self.assertGreater(float(observed['overflow'].rstrip('%')), 100)
        self.assertEqual(observed['undo'], '')
        self.assertEqual(observed['restored'], observed['first'])

    def test_turn_simulator_offers_awakening_presets_and_durand_enemy_target(self):
        from opening_turn import opening_units
        from turn_simulator_dialog import TurnSimulatorDialog

        teams = {
            'A': [
                {'hero_id': 46161, 'hero_name': '杜兰铎', 'stats': {'speed': 400}},
                {'hero_id': 40186, 'hero_name': '幻音千明', 'stats': {'speed': 380}},
            ],
            'B': [{'hero_id': 30051, 'hero_name': '多琪', 'stats': {'speed': 390}}],
        }
        dialog = TurnSimulatorDialog(self.window, opening_units(teams), 'A')
        self.addCleanup(dialog.deleteLater)
        dialog.skill.setCurrentIndex(dialog.skill.findData('durand_push'))
        self.assertEqual(dialog.target.count(), 1)
        self.assertIn('多琪', dialog.target.currentText())
        self.assertFalse(dialog.hits.isHidden())
        dialog.skill.setCurrentIndex(dialog.skill.findData('durand'))
        dialog.play()
        self.assertIn('幻音千明', dialog.actor.currentText())
        self.assertGreaterEqual(dialog.skill.findData('chiaki'), 0)
        dialog.skill.setCurrentIndex(dialog.skill.findData('chiaki_awake'))
        dialog.play()
        self.assertIn('琴心慧首次触发', dialog.log.toPlainText())
        self.assertIn('圣母颂', dialog.log.toPlainText())

    def test_quick_turn_page_plans_separately_and_shows_ael_options(self):
        from opening_turn import opening_units
        from turn_simulator_dialog import TurnSimulatorDialog

        teams = {
            'A': [
                {'hero_id': 46161, 'hero_name': '杜兰铎', 'stats': {'speed': 400}},
                {'hero_id': 32601, 'hero_name': '艾莉尔', 'stats': {'speed': 360}},
                {'hero_id': 31252, 'hero_name': '芙蕾雅', 'stats': {'speed': 180}},
            ],
            'B': [{'hero_id': 32051, 'hero_name': '克索司', 'stats': {'speed': 200}}],
        }
        dialog = TurnSimulatorDialog(self.window, opening_units(teams), 'A')
        self.addCleanup(dialog.deleteLater)
        old_state = dialog.runners
        dialog.tabs.setCurrentWidget(dialog.quick)
        actor, skill, *_ = dialog.quick.rows[0]
        self.assertIsNone(actor.currentData())
        self.assertGreaterEqual(skill.findData('manual'), 0)
        self.assertGreaterEqual(skill.findData('durand'), 0)
        skill.setCurrentIndex(skill.findData('durand'))

        def set_first_move_buffs():
            from PySide6.QtWidgets import QSpinBox
            popup = QApplication.activeModalWidget()
            try:
                popup.findChild(QSpinBox, 'quickBuffGains2').setValue(1)
                popup.findChild(QCheckBox, 'quickFlower0').setChecked(True)
            finally:
                popup.accept()

        QTimer.singleShot(0, set_first_move_buffs)
        dialog.quick.effect_buttons[0].click()
        self.assertIn('梦引 +1', dialog.quick.effect_buttons[0].text())
        actor, skill, _, crit, overflow, curtain = dialog.quick.rows[1]
        actor.setCurrentIndex(actor.findData(1))
        skill.setCurrentIndex(skill.findData('ael'))
        self.assertTrue(curtain.isHidden())
        dialog.quick.curtain.setChecked(True)
        for check in (crit, overflow, curtain):
            self.assertFalse(check.isHidden())
            check.setChecked(True)
        dialog.quick.run_button.click()
        self.assertIn('杜兰铎 → 艾莉尔', dialog.quick.order.text())
        self.assertEqual(dialog.quick.frames[-1][1][1].flower_seeds, 2)
        first = next(state for title, state in dialog.quick.frames if title.startswith('己方第 1 动'))
        self.assertEqual(first[0].flower_seeds, 1)
        self.assertEqual(dialog.runners, old_state)
        dialog.quick.slider.setValue(0)
        self.assertIn('首位到线', dialog.quick.frame_label.text())
        self.assertNotIn('花种', dialog.quick.frame_label.text())

    def test_quick_full_conditions_match_detailed_and_keep_extra_turn(self):
        from opening_turn import opening_units
        from turn_simulator_dialog import TurnSimulatorDialog

        teams = {
            'A': [
                {'hero_id': 30051, 'hero_name': '多琪', 'stats': {'speed': 400}},
                {'hero_id': 12345, 'hero_name': '队友', 'stats': {'speed': 195}},
            ],
            'B': [{'hero_id': 12346, 'hero_name': '敌人', 'stats': {'speed': 375}}],
        }
        dialog = TurnSimulatorDialog(self.window, opening_units(teams), 'A')
        self.addCleanup(dialog.deleteLater)

        def configure(editor):
            editor.skill.setCurrentIndex(editor.skill.findData('doki'))
            editor.level.setValue(1)
            editor.passive_level.setValue(2)
            editor.extra_picker.setCurrentIndex(editor.extra_picker.findData(1))
            _, _, strive, hits, _ = editor.condition_rows[2]
            strive.setChecked(True)
            hits.setText('2')

        configure(dialog)
        dialog.play()
        expected = dialog.last_cast
        self.assertEqual(dialog.extra_actor, 1)
        quick = dialog.quick
        dialog.tabs.setCurrentWidget(quick)
        quick.full_conditions[0].setChecked(True)
        quick.rows[1][0].setCurrentIndex(quick.rows[1][0].findData(1))
        observed = []

        def complete_editor():
            editor = QApplication.activeModalWidget()
            try:
                configure(editor)
                editor.apply_action.click()
                observed.append(editor.last_cast)
            finally:
                editor.reject() if editor.isVisible() else None

        QTimer.singleShot(0, complete_editor)
        quick.run_button.click()
        self.assertEqual(observed, [expected])
        self.assertIn('多琪 → 队友', quick.order.text())
        self.assertTrue(any('第 6 次' in title for title, _ in quick.frames))
        self.assertIs(quick.timeline, quick.playback.timeline)

    def test_turn_simulator_imports_strive_and_resolves_selected_attacks(self):
        from opening_turn import opening_units
        from turn_simulator_dialog import TurnSimulatorDialog

        teams = {
            'A': [{'hero_id': 30051, 'hero_name': '多琪', 'stats': {'speed': 400}}],
            'B': [
                {'hero_id': 32451, 'hero_name': '玄骐', 'stats': {'speed': 344},
                 'matrix_effects_candidates': [
                     {'name': '奋进', 'threshold': 8, 'confidence': '已对照样本'},
                 ]},
                {'hero_id': 12345, 'hero_name': '队友', 'stats': {'speed': 360}},
                {'hero_id': 12346, 'hero_name': '待确认配置', 'stats': {'speed': 350},
                 'matrix_effects_candidates': [
                     {'name': '奋进', 'threshold': 8, 'confidence': '候选'},
                 ]},
            ],
        }
        dialog = TurnSimulatorDialog(self.window, opening_units(teams), 'A')
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.runners[1].strive)
        self.assertFalse(dialog.runners[3].strive)

        dialog.condition_rows[1][3].setText('2')
        dialog.condition_rows[2][3].setText('1')
        dialog.play()
        self.assertIn('玄骐', dialog.actor.currentText())
        self.assertIn('奋进 ×2', dialog.log.toPlainText())
        self.assertIn('队友受伤', dialog.log.toPlainText())
        self.assertEqual(dialog.last_cast[1].meter, 118)

    def test_turn_timeline_scrubs_each_doki_pull_and_keeps_extra_action(self):
        from turn_simulator_dialog import TurnSimulatorDialog

        dialog = TurnSimulatorDialog(self.window, (), None)
        self.addCleanup(dialog.deleteLater)
        dialog.load_example()
        dialog.skill.setCurrentIndex(dialog.skill.findData('doki'))
        actor = dialog.actor.currentData()
        dialog.extra_picker.setCurrentIndex(dialog.extra_picker.findData(actor))
        dialog.play()
        end = dialog.runners
        self.assertIn('额外回合', dialog.summary.text())
        self.assertEqual(dialog.actor.currentData(), actor)
        self.assertEqual(dialog.frame_slider.maximum(), 11)
        dialog.frame_slider.setValue(0)
        self.assertIn('施放前', dialog.frame_label.text())
        dialog.frame_slider.setValue(1)
        self.assertIn('第 1 次', dialog.frame_label.text())
        self.assertNotEqual(dialog.timeline.runners, end)
        dialog.frame_slider.setValue(dialog.frame_slider.maximum())
        self.assertEqual(dialog.timeline.runners, end)
        self.assertFalse(dialog.timeline.grab().isNull())
        dialog.play()
        self.assertIsNone(dialog.extra_actor)
        dialog.undo()
        self.assertEqual(dialog.extra_actor, actor)

    def test_turn_simulator_imports_shell_and_applies_speed_switch(self):
        from opening_turn import opening_units
        from turn_simulator_dialog import TurnSimulatorDialog

        teams = {
            'A': [
                {'hero_id': 40901, 'hero_name': '千羽', 'stats': {'speed': 400}},
                {'hero_id': 12345, 'hero_name': '己方队友', 'stats': {'speed': 300}},
            ],
            'B': [
                {'hero_id': 30051, 'hero_name': '多琪', 'stats': {'speed': 320},
                 'shells': [{'name': '灯塔', 'confidence': '已对照样本'}]},
            ],
        }
        dialog = TurnSimulatorDialog(self.window, opening_units(teams), 'A')
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.shell_toggle.isChecked())
        self.assertEqual(dialog.shell_table.rows[2].shell.currentData(), '灯塔')
        dialog.team_speed_up.setChecked(True)
        self.assertTrue(dialog.condition_rows[1][0].isChecked())
        self.assertFalse(dialog.condition_rows[2][0].isChecked())
        dialog.team_speed_up.setChecked(False)
        dialog.skill.setCurrentIndex(dialog.skill.findData('qianyu'))
        dialog.speed_effects.setChecked(False)
        dialog.shell_table.rows[2].damage.setValue(21)
        dialog.play()
        self.assertEqual(dialog.last_cast[1].speed_up_turns, 0)
        self.assertEqual(dialog.last_cast[2].meter, 115)
        self.assertIn('灯塔', dialog.log.toPlainText())
        self.assertTrue(any('灯塔' in name for name, _ in dialog.frames))
        dialog.undo()
        self.assertEqual(dialog.shell_table.rows[2].counter.value(), 0)
        dialog.skill.setCurrentIndex(dialog.skill.findData('qianyu'))
        dialog.speed_effects.setChecked(True)
        dialog.play()
        self.assertEqual(dialog.last_cast[1].speed_up_turns, 2)

    def test_dreamguide_window_edits_current_action_and_adds_timeline_frames(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QSpinBox
        from opening_turn import opening_units
        from turn_simulator_dialog import TurnSimulatorDialog

        teams = {
            'A': [
                {'hero_id': 40901, 'hero_name': '千羽', 'stats': {'speed': 420}},
                {'hero_id': 31253, 'hero_name': '芙蕾雅', 'stats': {'speed': 350}},
            ],
            'B': [{'hero_id': 12345, 'hero_name': '敌方', 'stats': {'speed': 380}}],
        }
        dialog = TurnSimulatorDialog(self.window, opening_units(teams), 'A')
        self.addCleanup(dialog.deleteLater)
        dialog.skill.setCurrentIndex(dialog.skill.findData('qianyu'))
        self.assertIn('2 次', dialog.rally_buffs.text())
        found = {}

        def edit_buffs():
            popup = QApplication.activeModalWidget()
            try:
                fields = {i: popup.findChild(QSpinBox, f'buffGains{i}') for i in range(3)}
                found['prefill'] = fields[1].value()
                found['enemy'] = fields[2]
                fields[1].setValue(2)
            finally:
                popup.accept()
        QTimer.singleShot(0, edit_buffs)
        dialog.rally_buffs.click()
        self.assertEqual(found['prefill'], 1)
        self.assertIsNone(found['enemy'])
        self.assertIn('3 次', dialog.rally_buffs.text())
        before = dialog.runners[1].meter
        dialog.play()
        self.assertEqual(dialog.last_cast[1].meter - before, 16)
        self.assertEqual(dialog.buff_gains, {})
        frames = [name for name, _ in dialog.frames if name.startswith('梦引')]
        self.assertEqual(len(frames), 2)
        self.assertIn('2 个增益', frames[-1])

    def test_eight_character_layout_adapts_to_long_attribute_headings(self):
        # Stress heading and number widths independently: a fixed three-column
        # extra grid and a fixed compact basic row both overflow this case.
        self.window.setStyleSheet(self.window.styleSheet()+
            '\nQLabel#attributeTitle {letter-spacing:12px;}'
            'QLabel#statValue,QLabel#speed {letter-spacing:5px;}')
        # Extreme heading widths may need more height with tall CJK fonts;
        # keep the 1280px width and all exact clipping/scrollbar assertions.
        self.test_eight_characters_and_full_attributes_fit_a_normal_window(
            ((1280,960),(2048,1017),(1536,960),(1280,960)))

    def test_wrapped_headings_preserve_metrics_after_wide_window(self):
        # The old non-wrapping headings overflow horizontally with CJK fonts
        # and Windows style. Keep the original normal-window tests unchanged.
        self.window.setStyleSheet(self.window.styleSheet()+
            '\nQLabel#attributeTitle {letter-spacing:20px;}'
            'QLabel#statValue,QLabel#speed {letter-spacing:5px;}')
        self.test_eight_characters_and_full_attributes_fit_a_normal_window(
            ((1280,960),(2048,1017),(1280,960)))
        for roster in self.window.team_layouts.values():
            for i in range(roster.count()):
                for heading in roster.itemAt(i).widget().findChildren(QLabel):
                    if heading.objectName()=='attributeTitle':
                        expected=heading.heightForWidth(heading.width())
                        self.assertGreaterEqual(heading.height(),expected,heading.text())

    def test_windows_numeric_widths_have_a_fitting_balanced_fallback(self):
        from PySide6.QtCore import QSize
        from battle_widgets import unit_card
        unit=copy.deepcopy(self.battle['teams']['A'][0])
        card=unit_card(unit,'A',self.window.action,lambda u:None,lambda u:None,lambda u:None)
        try:
            widths=[115,92,92,150,115,138,115,115,115,92,115,115,92,92]
            for cell,width in zip(card.cells,widths):
                metric=cell.layout().itemAt(1).widget();height=metric.sizeHint().height()
                metric.sizeHint=lambda width=width,height=height:QSize(width,height)
            card.fit_width(593)
            self.assertLessEqual(card.minimumSizeHint().width(),593)
            self.assertTrue(card.configuration[-1])
        finally:card.close();card.deleteLater();self.app.processEvents()

    def test_capture_help_is_informational_and_redetection_uses_installed_tool(self):
        from PySide6.QtWidgets import QPushButton
        with patch('qt_app.QDesktopServices.openUrl') as opened:
            def inspect(d):
                buttons=[w.text() for w in d.findChildren(QPushButton)]
                self.assertIn('Wireshark官方下载',buttons);self.assertIn('Npcap官方网站',buttons)
                opened.assert_not_called()
            self.modal(inspect);self.window.capture_setup_help()
            opened.assert_not_called()
        with patch('qt_app.find_dumpcap',return_value='C:/synthetic/dumpcap.exe'),patch.object(self.window,'refresh_interfaces') as refresh:
            self.window.detect_dumpcap();self.assertEqual(self.window.dumpcap.text(),'C:/synthetic/dumpcap.exe');refresh.assert_called_once()

    def test_team_result_badges_follow_review_and_clear_without_guessing(self):
        b=copy.deepcopy(self.battle);b['capture_time']+=123
        bid=self.archive.save_battle(b,'synthetic review badges');self.window.browse_battle(bid)
        self.assertEqual([self.window.team_outcomes[t].text() for t in ('A','B')],['待确认','待确认'])
        self.archive.set_review(bid,'B');self.window.render_battle()
        self.assertEqual([self.window.team_outcomes[t].text() for t in ('A','B')],['负','胜'])
        self.archive.set_review(bid,None);self.window.render_battle()
        self.assertEqual([self.window.team_outcomes[t].text() for t in ('A','B')],['待确认','待确认'])
        self.assertEqual(self.archive.get(bid)['original'],b)

    def test_captured_unassigned_nicknames_can_be_selected_for_team_headers(self):
        b=copy.deepcopy(self.battle);b['capture_time']+=100
        b['participants']=[{'nickname':'SyntheticLeft','team':None},{'nickname':'SyntheticRight','team':None}]
        bid=self.archive.save_battle(b,'synthetic names');before=copy.deepcopy(self.archive.get(bid)['original'])
        self.window.browse_battle(bid);self.window.show();self.app.processEvents()
        self.assertEqual(self.window.team_titles['A'].text(),'记录 A 方')
        self.assertTrue(self.window.nickname_buttons['A'].isVisible())
        def assign(d):
            boxes=d.findChildren(QComboBox);self.assertEqual(boxes[0].currentData(),None)
            boxes[0].setCurrentText('SyntheticRight');boxes[1].setCurrentText('SyntheticLeft');d.commit()
        self.modal(assign);self.window.assign_nicknames()
        self.assertEqual(self.window.team_titles['A'].text(),'SyntheticRight')
        self.assertEqual(self.window.team_titles['B'].text(),'SyntheticLeft')
        self.assertFalse(self.window.nickname_buttons['A'].isVisible())
        self.assertEqual(self.archive.get(bid)['original'],before)

    def test_small_portraits_matrix_colors_and_readable_metrics(self):
        from artwork import portrait,matrix_color
        self.assertFalse(portrait('heroes','瑞玛丽',48).isNull())
        self.assertFalse(portrait('shells','琥珀',32).isNull())
        for name in ('浴血之躯','不屈之誓','荆棘','奋进','时光驾驭','涌泉'):
            self.assertFalse(portrait('matrices',name,24).isNull())
        self.assertEqual(matrix_color('浴血之躯'),'#ff6475');self.assertEqual(matrix_color('不屈之誓'),'#ff6475')
        self.assertEqual(matrix_color('荆棘'),'#ffd34e');self.assertEqual(matrix_color('时光驾驭'),'#6fb8ff')
        self.assertEqual(matrix_color('涌泉'),'#8de56d')
        self.window.show();self.app.processEvents()
        metrics=[w for w in self.window.findChildren(QLabel) if w.objectName()=='statValue']
        self.assertTrue(all(w.font().pixelSize()>=18 for w in metrics))

    def test_role_editor_saves_an_exact_name_and_local_portrait(self):
        from artwork import portrait
        from PySide6.QtGui import QColor, QImage
        from PySide6.QtWidgets import QPushButton

        self.assertFalse(portrait('heroes', '达罗斯', 28).isNull())
        battle = copy.deepcopy(self.battle)
        battle['capture_time'] += 10
        battle['teams']['A'][0]['hero_id'] = 32352
        battle['teams']['B'][0]['hero_id'] = 9999001
        bid = self.archive.save_battle(battle, 'synthetic avatar identities')
        self.window.browse_battle(bid)

        def avatar_for(side):
            card = self.window.team_layouts[side].itemAt(0).widget()
            return next(w for w in card.findChildren(QLabel, 'artIcon')
                        if w.accessibleName().startswith('heroes'))

        self.assertEqual(self.window.latest['teams']['A'][0]['hero_name'], '奥萨尔')
        self.assertFalse(avatar_for('A').pixmap().isNull())
        self.assertEqual(avatar_for('B').text(), '？')
        original = avatar_for('A').pixmap().toImage()
        self.archive.save_hero_profile(32352, '本地简称', (None, None))
        self.window.mapping_changed()
        self.window.browse_battle(bid)
        self.assertEqual(self.window.latest['teams']['A'][0]['hero_name'], '本地简称')
        self.assertEqual(avatar_for('A').pixmap().toImage(), original)
        image = QImage(96, 128, QImage.Format.Format_RGB32)
        image.fill(QColor('red'))
        path = str(Path(self.temp.name) / 'portrait.png')
        self.assertTrue(image.save(path))

        def edit(dialog):
            dialog.findChild(QLineEdit).setText('本地名称')
            upload = next(b for b in dialog.findChildren(QPushButton) if b.text() == '选择图像…')
            with patch('qt_app.QFileDialog.getOpenFileName', return_value=(path, '')):
                upload.click()
            dialog.commit()

        self.modal(edit)
        self.window.edit_hero(self.window.latest['teams']['A'][0])
        Path(path).unlink()
        self.window.browse_battle(bid)
        self.assertEqual(self.window.latest['teams']['A'][0]['hero_name'], '本地名称')
        self.assertNotIn('疑似', avatar_for('A').toolTip())
        self.assertEqual(avatar_for('A').pixmap().toImage().pixelColor(10, 10), QColor('red'))
        alias, png = self.archive.hero_portraits([32352])['32352']
        self.assertIsNone(alias)
        self.assertTrue(png.startswith(b'\x89PNG'))
        self.assertEqual(avatar_for('B').text(), '？')
        self.assertEqual(self.archive.get(bid)['original'], battle)

        def use_library(dialog):
            dialog.findChild(QComboBox).setCurrentText('达罗斯')
            dialog.commit()

        self.modal(use_library)
        self.window.edit_hero(self.window.latest['teams']['A'][0])
        self.assertEqual(self.archive.hero_portraits([32352])['32352'], ('达罗斯', None))
        self.assertFalse(avatar_for('A').pixmap().isNull())

    def test_review_dialog_sets_b_win_nicknames_and_own_replay_classification(self):
        from core import decode_replay
        from test_replay import replay_body
        b=decode_replay(replay_body(),load_mappings());b['capture_time']=2000000000
        bid=self.archive.save_battle(b,'synthetic replay');self.window.browse_battle(bid)
        def edit(d):
            own=next(c for c in d.findChildren(QCheckBox) if '计入所选分类' in c.text());own.setChecked(True)
            boxes=d.findChildren(QComboBox);boxes[0].setCurrentText('B 方是我');boxes[1].setCurrentText('BP排位');boxes[2].setCurrentText('B 方获胜')
            lines=d.findChildren(QLineEdit);lines[-1].setText('SyntheticLocal');d.commit()
        self.modal(edit);self.window.edit_context(bid)
        self.assertIn('胜利',self.window.battle_info.text());self.assertIn('己方',self.window.team_titles['B'].text())
        self.assertIn('SyntheticLocal',self.window.team_titles['B'].text())
        self.assertEqual(self.archive.context(bid)['sample_kind'],'BP排位')

    def test_exact_name_save_and_scoped_manual_loadout(self):
        u=self.window.latest['teams']['A'][0]; hid=u['hero_id']; original=copy.deepcopy(self.battle)
        self.modal(lambda d:(d.findChild(QLineEdit).setText('我的皮肤名称'),d.commit()))
        self.window.edit_hero(u)
        self.assertEqual(self.window.latest['teams']['A'][0]['hero_name'],'我的皮肤名称')
        self.assertEqual(self.archive.get(self.bid)['original'],original)
        def edit(d):
            d.findChild(QLineEdit).setText('伯爵')
            checks=d.findChildren(QCheckBox); checks[0].setChecked(True)
            d.findChildren(QPlainTextEdit)[0].setPlainText('狂怒,9\n洞悉穿刺,12'); d.commit()
        self.modal(edit); self.window.edit_loadout(self.window.latest['teams']['A'][0])
        annotation=list(self.archive.get(self.bid)['annotations'].values())[0]
        self.assertEqual(annotation['shell'],'伯爵'); self.assertEqual(annotation['matrices'][0]['points'],9)
        self.assertEqual(self.archive.get(self.bid)['original'],original)
    def test_multiselect_delete_restore_and_late_event(self):
        b=copy.deepcopy(self.battle); b['capture_time']+=1; second=self.archive.save_battle(b,'second')
        self.window.refresh_history(); self.window.history_table.selectAll(); self.window.delete_history()
        self.assertEqual(self.archive.history()[0],0); self.assertIsNone(self.window.latest)
        self.window.handle_event('battle',dict(self.battle,archive_id=self.bid)); self.assertIsNone(self.window.latest)
        self.window.restore_history(); self.assertEqual(self.archive.history()[0],2)
        self.assertFalse(self.archive.is_deleted(second))
    def test_worker_import_and_navigation_from_saved_archive(self):
        path=os.path.join(self.temp.name,'sample.pcapng')
        # Use the same packet fixtures as the parser regression tests.
        with open(path,'wb') as f:f.write(pcapng(tcp(frame(0x6003,battle_body()),1000)))
        self.window.start_job(path=path)
        deadline=time.monotonic()+4
        while (self.window.job.thread.is_alive() or not self.window.events.empty()) and time.monotonic()<deadline:
            self.app.processEvents(); self.window.poll(); time.sleep(.01)
        self.assertFalse(self.window.job.thread.is_alive()); self.assertTrue(self.window.start_btn.isEnabled())
        self.assertIsNotNone(self.window.current_id)
        for i in range(6):self.window.navigate(i); self.app.processEvents(); self.assertEqual(self.window.stack.currentIndex(),i)
    def test_storage_failure_keeps_current_exportable_and_warning(self):
        self.window.current_id=None
        self.window.handle_event('storage_error','disk full')
        self.window.handle_event('battle',self.battle)
        self.assertEqual(self.window.latest['teams'],self.battle['teams'])
        self.window.handle_event('done',{'failed':False})
        self.assertIn('自动保存发生错误',self.window.statusBar().currentMessage())
        self.assertIsNotNone(self.window.latest)

    def test_skin_name_is_not_merged_and_stats_respect_context(self):
        self.archive.set_perspective(self.bid,'A'); self.archive.set_context(self.bid,'A','竞技场','S1'); self.archive.set_opponent(self.bid,'B 队')
        self.window.stats_kind.setCurrentText('竞技场'); self.window.stats_min.setValue(1); self.window.refresh_stats()
        self.assertGreater(self.window.stat_tables[0].rowCount(),0)
        self.window.stats_group.setText('other'); self.window.refresh_stats(); self.assertEqual(self.window.stat_tables[0].rowCount(),0)
        self.archive.set_mapping('heroes',32101,'斐莫莉安'); self.window.mapping_changed()
        self.assertEqual(self.window.hero_name(32101),'斐莫莉安'); self.assertEqual(self.window.hero_name(32102),load_mappings()['heroes'].get('32102','角色 #32102'))

    def test_equipment_filter_dialog_persistence_and_live_selection(self):
        self.window.bag_snapshot={'gear':[gear(),gear(43,matrix=15)],'capture_time':100}
        self.window.render_inventory(); self.window.navigate(2)
        self.assertEqual(self.window.gear_table.rowCount(),2)
        from inventory_widgets import GearFilterDialog
        def choose():
            d=QApplication.activeModalWidget(); self.assertIsInstance(d,GearFilterDialog)
            d.choices['matrix']['1'].setChecked(True)
            d.choices['subs']['16'].setChecked(True); d.choices['subs']['22'].setChecked(True); d.accept()
        QTimer.singleShot(0,choose); self.window.edit_gear_filters()
        self.assertEqual(self.window.gear_table.rowCount(),1)
        self.assertEqual(self.archive.settings()['gear_filters']['matrix'],['1'])
        self.window.gear_table.selectRow(0)
        changed=gear(level=6,attrs=[attr(8,15000),attr(22,64,1),attr(16,570,1)])
        self.window.set_inventory_snapshot({'gear':[gear(43,matrix=15),changed],'capture_time':101})
        self.assertEqual(self.window.gear_display[self.window.gear_table.currentRow()]['uid'],42)
        self.assertIn('速度 +5.7',self.window.gear_details.toPlainText())
        self.window.gear_filters=normalize_filters({'subs':['16','25']}); self.window.render_inventory()
        self.assertEqual(self.window.gear_table.rowCount(),0)
        self.window.clear_gear_filters(); self.assertEqual(self.window.gear_table.rowCount(),2)

    def test_equipment_metadata_editor_does_not_modify_raw_snapshot(self):
        original=gear(); self.window.bag_snapshot={'gear':[original],'capture_time':100}
        self.window.render_inventory(); self.window.gear_table.selectRow(0)
        from PySide6.QtWidgets import QComboBox
        def edit(d):
            boxes=d.findChildren(QComboBox); boxes[0].setCurrentText('超凡'); boxes[1].setCurrentText('3'); d.commit()
        self.modal(edit); self.window.edit_gear_metadata()
        self.assertEqual(self.archive.gear_metadata()[42],{'rarity':'超凡','initial_sub_count':3})
        self.assertEqual(self.window.bag_snapshot['gear'][0],original)

    def test_matrix_distribution_uses_inventory_and_includes_exact_level(self):
        win = self.window
        win.bag_snapshot = {'gear': [gear(1, level=15, matrix=1), gear(2, level=15, matrix=1),
                                    gear(3, level=14, matrix=15), dict(gear(4, level=15), matrix=None),
                                    gear(5, level=None)], 'capture_time': 100}
        win.render_inventory()
        win.gear_query.setText('no matching gear')
        self.assertEqual(win.gear_table.rowCount(), 0)

        def check(dialog):
            self.assertEqual(dialog.pie.total, 5)
            dialog.level.setCurrentIndex(dialog.level.findData(15))
            self.assertEqual(dialog.pie.total, 3)
            self.assertEqual(dialog.legend.rowCount(), 2)
            self.assertEqual(dialog.legend.item(0, 1).text(), '2')
            self.assertEqual(dialog.legend.item(0, 2).text(), '66.7%')
            self.assertIn('未知矩阵', dialog.legend.item(1, 0).text())
            return 1

        from inventory_widgets import GearDistributionDialog
        with patch.object(GearDistributionDialog, 'exec', check):
            win.show_gear_distribution()
        self.assertEqual(self.archive.settings()['gear_distribution_level'], 15)

    def test_inventory_column_visibility_survives_refresh_and_restart(self):
        win = self.window
        self.assertTrue(win.gear_table.isColumnHidden(6))
        win.gear_column_actions['初始副属性'].setChecked(True)
        win.gear_column_actions['主属性'].setChecked(False)
        win.render_inventory()
        self.assertFalse(win.gear_table.isColumnHidden(6))
        self.assertTrue(win.gear_table.isColumnHidden(7))
        reopened = MainWindow(self.archive)
        try:
            self.assertFalse(reopened.gear_table.isColumnHidden(6))
            self.assertTrue(reopened.gear_table.isColumnHidden(7))
            reopened.reset_gear_columns()
            self.assertTrue(reopened.gear_table.isColumnHidden(6))
            self.assertFalse(reopened.gear_table.isColumnHidden(7))
        finally:
            reopened.close()

    def test_inventory_confirmation_cancellation_and_reopening_selected_file(self):
        win = self.window
        old = {'gear': [gear(42)], 'capture_time': 100}
        self.archive.save_inventory(old, 'legacy')
        win.set_inventory_snapshot(old)
        snapshot = {'schema': 'etheria-local-inventory-v1', 'capture_time': 200,
                    'gear': [gear(51)], 'shells': [], 'components': [], 'heroes': []}
        counts = {'gear': 1, 'shells': 0, 'components': 0, 'heroes': 0}
        ready = {'id': 'current', 'counts': counts, 'snapshot': snapshot}
        win.inventory_request = ('current', 200)
        with patch('qt_app.QMessageBox.question', return_value=QMessageBox.StandardButton.Cancel) as confirmation:
            win.handle_event('inventory_entry', dict(ready, id='discarded'))
            confirmation.assert_not_called()
            win.handle_event('inventory_entry', {'id': 'current', 'counts': {'gear': 1}})
            self.assertIn('智壳 待读取', win.inventory_record_info.text())
            win.handle_event('inventory_entry', ready)
            self.assertIn('源器 1 件', confirmation.call_args.args[2])
            self.assertIsNone(win.inventory_preview)
        self.assertEqual(win.bag_snapshot, old)

        win.inventory_request = ('current', 200)
        directory = Path(self.temp.name) / 'inventory'
        file = directory / '账号B.json'
        with (patch.object(win, 'inventory_directory', return_value=directory),
              patch('qt_app.QMessageBox.question', return_value=QMessageBox.StandardButton.Yes),
              patch('qt_app.QFileDialog.getSaveFileName', return_value=('', '')) as chooser,
              patch('qt_app.QMessageBox.warning') as warning):
            win.handle_event('inventory_entry', ready)
            self.assertTrue(chooser.call_args.args[2].startswith(str(directory / 'etheria-inventory-')))
            self.assertEqual(win.bag_snapshot, old)
            self.assertEqual(win.inventory_preview, snapshot)
            self.assertIsNone(self.archive.settings().get('inventory_path'))
            chooser.return_value = (str(directory / 'missing' / '账号B.json'), '')
            win.record_inventory()
            self.assertEqual(warning.call_args.args[1], '库存保存失败')
            self.assertEqual(win.bag_snapshot, old)
            self.assertEqual(win.inventory_preview, snapshot)
            chooser.return_value = (str(file), '')
            win.record_inventory()
        self.assertEqual(json.loads(file.read_text(encoding='utf-8')), snapshot)
        self.assertEqual(self.archive.latest_inventory()['data'], old)
        self.assertEqual([item['uid'] for item in win.gear_display], [51])
        self.assertIsNotNone(self.archive.get(self.bid))
        reopened = MainWindow(self.archive)
        try:
            self.assertEqual([item['uid'] for item in reopened.gear_display], [51])
            other = directory / '账号A.json'
            other.write_text(json.dumps(dict(snapshot, gear=[gear(42)])), encoding='utf-8')
            with patch('qt_app.QFileDialog.getOpenFileName', return_value=(str(other), '')):
                reopened.open_inventory()
            self.assertEqual([item['uid'] for item in reopened.gear_display], [42])
            self.assertTrue(Path(self.archive.settings()['inventory_path']).samefile(other))
        finally:
            reopened.close()

    def test_attribute_sort_controls_persist_and_retain_selected_uid(self):
        bag=[gear(1,attrs=[attr(8,33000),attr(16,1560)]),
             gear(2,attrs=[attr(8,33000),attr(16,1620)]),
             gear(3,attrs=[attr(8,33000)]),
             gear(4,attrs=[attr(8,33000),attr(16,1590)])]
        self.window.bag_snapshot={'gear':bag,'capture_time':100};self.window.render_inventory()
        self.window.gear_table.selectRow(0)
        control=self.window.gear_sort_key;control.setCurrentIndex(control.findData('attr:16'))
        self.assertEqual([g['uid'] for g in self.window.gear_display],[2,4,1,3])
        self.assertEqual(self.window.gear_display[self.window.gear_table.currentRow()]['uid'],1)
        self.assertEqual(self.window.gear_table.item(0,2).text(),'16.2')
        self.window.gear_sort_order.setCurrentText('从低到高')
        self.assertEqual([g['uid'] for g in self.window.gear_display],[1,4,2,3])
        self.assertEqual(self.archive.settings()['gear_sort'],{'key':'attr:16','scope':'subs','descending':False})
        fresh=MainWindow(self.archive)
        self.assertEqual(fresh.gear_sort,self.window.gear_sort);fresh.close()
        self.window.gear_filters=normalize_filters({'subs':['16']});self.window.render_inventory()
        self.assertEqual([g['uid'] for g in self.window.gear_display],[1,4,2])

    def test_continuous_history_navigation_skips_deleted_and_live_does_not_interrupt(self):
        ids=[]
        for i in range(4):
            b=copy.deepcopy(self.battle);b['capture_time']+=i+1;ids.append(self.archive.save_battle(b,'navigation'))
        self.archive.trash_battles([ids[1]])
        self.window.browse_battle(ids[0]);self.window.step_battle(-1)
        self.assertEqual(self.window.current_id,ids[2])
        self.window.step_battle(1);self.assertEqual(self.window.current_id,ids[0])
        index=self.window.battle_jump.findData(ids[3]);self.window.battle_jump.setCurrentIndex(index)
        self.assertEqual(self.window.current_id,ids[3])
        self.assertFalse(self.window.next_battle.isEnabled())
        newer=copy.deepcopy(self.battle);newer['capture_time']+=20;newid=self.archive.save_battle(newer,'live')
        self.window.handle_event('battle',dict(newer,archive_id=newid))
        self.assertEqual(self.window.current_id,ids[3]);self.assertEqual(self.window.live_id,newid)
        self.assertGreaterEqual(self.window.battle_jump.findData(newid),0)
        self.assertTrue(self.window.next_battle.isEnabled())
        self.window.return_live();self.assertEqual(self.window.current_id,newid)
        self.window.step_battle(1);self.assertEqual(self.window.current_id,ids[3])
        self.window.back_to_history();self.assertEqual(self.window.stack.currentIndex(),3)
        self.assertIn(ids[3],self.window.selected_ids())

    def test_navigation_crosses_history_page_boundary(self):
        ids=[]
        for i in range(103):
            b=copy.deepcopy(self.battle);b['capture_time']+=i+1;ids.append(self.archive.save_battle(b,'pages'))
        self.window.browse_battle(ids[1]);self.window.step_battle(1)
        self.assertEqual(self.window.current_id,ids[0]);self.window.back_to_history()
        self.assertEqual(self.window.history_offset,100);self.assertIn(ids[0],self.window.selected_ids())

    def test_replay_capture_diagnostics_and_old_connection_event(self):
        from capture import CaptureJob
        events=[];job=CaptureJob(lambda k,d:events.append((k,d)),20001,load_mappings(),self.archive,'replay');job.source='replay'
        job.engine.message(0x6003,battle_body(),2000000000)
        for k,d in events:self.window.handle_event(k,d)
        self.assertEqual(self.window.team_titles['A'].text(),'记录 A 方')
        self.assertIn('不计本人战绩',self.window.record_info.text())
        replay_id=self.window.current_id
        old=copy.deepcopy(self.battle);old['capture_time']=100;oldid=self.archive.save_battle(old,'old')
        self.window.handle_event('battle',dict(old,archive_id=oldid))
        self.assertEqual(self.window.live_id,replay_id)
        self.window.render_capture_diagnostics({'capture_context':'replay','counts':{'game_packets':10,'framing_discarded_bytes':20}})
        self.assertIn('消息边界未同步',self.window.capture_info.text())

    def test_known_replay_response_is_visible_with_automatic_replay_labels(self):
        from capture import CaptureJob
        from test_replay import replay_body
        events=[];job=CaptureJob(lambda k,d:events.append((k,d)),20001,load_mappings(),self.archive)
        job.source='synthetic replay';job.engine.message(0x8421,replay_body(),2000000000)
        job.engine.finish_capture()
        for k,d in events:self.window.handle_event(k,d)
        self.assertEqual(len(self.window.latest['teams']['A']),4)
        self.assertEqual(self.window.team_titles['A'].text(),'记录 A 方')
        self.assertIn('回放阵容已读取',self.window.record_info.text())
        self.assertIn('结果未确认',self.window.battle_info.text())
        self.assertIn('回放 1',self.window.capture_info.text())
        self.assertNotIn('记录不完整',self.window.record_info.text())
        self.window.show();self.app.processEvents()
        values={w.accessibleName():w.text() for w in self.window.findChildren(QLabel) if w.isVisibleTo(self.window.stack.widget(0))}
        self.assertEqual(values['A方 50200 暴击率'],'51.2%')
        self.assertEqual(values['B方 50300 效果抵抗'],'22.2%')

    def test_home_shows_all_attributes_with_zero_missing_and_over_100_percent(self):
        b=copy.deepcopy(self.battle);b['capture_time']+=100
        b['teams']['A'][0]['percent_attributes_tentative']={'crit':0,'crit_damage':423.8,'effect_hit':120.4}
        b['teams']['B'][0].pop('percent_attributes_tentative',None)
        bid=self.archive.save_battle(b,'synthetic attributes')
        self.window.handle_event('battle',dict(b,archive_id=bid))
        self.window.show()
        def shown():
            self.app.processEvents()
            return {w.accessibleName():w.text() for w in self.window.findChildren(QLabel) if w.isVisibleTo(self.window.stack.widget(0))}
        values=shown()
        for title,value in [('生命','28696'),('攻击','4753'),('防御','1883'),('速度','291.00'),
                            ('暴击率','0%'),('暴击伤害','423.8%'),('效果命中','120.4%'),('效果抵抗','—')]:
            self.assertEqual(values['A方 30153 '+title],value)
        for title in ('暴击率','暴击伤害','效果命中','效果抵抗'):
            self.assertEqual(values['B方 30153 '+title],'—')
        self.window.browse_battle(bid)
        self.assertEqual(shown()['A方 30153 暴击伤害'],'423.8%')
        self.assertEqual(self.archive.get(bid)['original'],b)

    def test_fenjin_confirmed_default_can_still_be_overridden_with_unknown_threshold(self):
        from PySide6.QtWidgets import QSpinBox
        b=copy.deepcopy(self.battle);b['teams']['A'][0]['effects_raw']=[1121,33,35]
        bid=self.archive.save_battle(b,'synthetic matrix');self.window.browse_battle(bid)
        self.window.show();self.app.processEvents()
        def displayed():
            self.app.processEvents()
            return [w.text() for w in self.window.findChildren(QLabel) if w.isVisibleTo(self.window.stack.widget(0))]
        self.assertTrue(any('奋进' in t and '8' in t for t in displayed()))
        self.assertTrue(any('8点效果' in w.toolTip() for w in self.window.findChildren(QLabel) if w.accessibleName()=='矩阵 奋进'))
        self.assertTrue(any('已对照' in w.toolTip() for w in self.window.findChildren(QLabel) if w.accessibleName()=='矩阵 奋进'))
        def save_unknown(d):
            points=d.findChild(QSpinBox);self.assertEqual(points.value(),8)
            points.setValue(0);self.assertEqual(points.text(),'待确认');d.commit()
        self.modal(save_unknown);self.window.edit_mapping('matrix_effects','1121')
        self.assertIsNone(self.archive.mappings(load_mappings())['matrix_effects']['1121']['threshold'])
        self.assertTrue(any('奋进' in t and '?' in t for t in displayed()))
        self.assertTrue(any('档位待确认' in w.toolTip() for w in self.window.findChildren(QLabel) if w.accessibleName()=='矩阵 奋进'))
        self.assertTrue(any('用户映射' in w.toolTip() for w in self.window.findChildren(QLabel) if w.accessibleName()=='矩阵 奋进'))
        self.assertEqual(self.archive.get(bid)['original'],b)

    def test_mapping_add_batch_delete_and_undo_preserve_new_edits_and_raw(self):
        original=copy.deepcopy(self.archive.get(self.bid)['original'])
        self.archive.set_mapping('matrix_effects','1051','戍卫',8)
        self.archive.set_mapping('matrix_effects','3275101','错误候选',6)
        self.window.mapping_changed()
        self.window.map_category.setCurrentText('矩阵战斗效果编号')
        self.window.map_query.setText('用户映射')
        self.assertEqual(self.window.mapping_table.rowCount(),2)
        self.window.mapping_table.selectRow(0)
        entered=[]
        def add_empty(d):
            entered.extend(d.form.itemAt(i, d.form.ItemRole.FieldRole).widget().text() for i in range(2))
        self.modal(add_empty);self.window.new_mapping()
        self.assertEqual(entered,['',''])
        self.window.mapping_table.selectAll();self.window.restore_mapping()
        self.assertEqual(self.archive.custom_mappings('matrix_effects'),{})
        self.assertNotIn('3275101',self.window.mappings['matrix_effects'])
        self.assertEqual(self.window.mappings['matrix_effects']['1051']['name'],'戍卫')
        self.assertTrue(self.window.undo_mapping_btn.isEnabled())
        # Selecting builtins cannot remove them or destroy the last undo batch.
        self.window.map_query.setText('1051');self.window.mapping_table.selectAll();self.window.restore_mapping()
        self.archive.set_mapping('matrix_effects','1051','后来修订',12)
        self.window.undo_mapping_delete()
        custom=self.archive.custom_mappings('matrix_effects')
        self.assertEqual(custom['1051']['name'],'后来修订')
        self.assertEqual(custom['3275101']['name'],'错误候选')
        self.assertFalse(self.window.undo_mapping_btn.isEnabled())
        self.assertEqual(self.archive.get(self.bid)['original'],original)

    def test_component_tab_and_imprint_placeholder_keep_raw_values(self):
        from core import Inventory
        from test_components import component_message
        inventory=Inventory(load_mappings());inventory.update(0x2961,component_message())
        self.window.bag_snapshot=inventory.snapshot(100,[0x2961]);self.window.render_inventory()
        self.assertIn('元件 3 件',self.window.bag_info.text())
        self.window.navigate(2);self.window.inventory_tabs.setCurrentWidget(self.window.component_table)
        self.assertEqual(self.window.component_table.rowCount(),3)
        self.window.component_table.selectRow(1)
        detail=json.loads(self.window.gear_details.toPlainText().split('原始记录：\n',1)[1])
        self.assertEqual(detail['uid'],42);self.assertEqual(detail['field3_raw'],0)
        self.window.gear_query.setText('90003')
        self.assertEqual(self.window.component_table.rowCount(),1)
        self.assertEqual(self.window.component_table.item(0,0).text(),'43')
        b=copy.deepcopy(self.battle);b['teams']['A'][0]['effects_raw'].append(83889586)
        bid=self.archive.save_battle(b,'synthetic imprint');self.window.browse_battle(bid)
        self.window.show();self.app.processEvents()
        self.assertTrue(any('刻影：屠夫' in w.toolTip() for w in self.window.findChildren(QLabel) if w.accessibleName().startswith('矩阵 ')))

    def test_component_projection_search_detail_and_refresh_keeps_original(self):
        raw={'uid':91,'config_id_raw':11048,'field3_raw':3,'field6_raw':1,
             'attributes_raw':[(1240<<16)|(6<<8)|4,(430<<16)|(5<<8)|28]}
        snapshot={'components':[raw], 'component_groups':[{'id_raw':3,'component_uids_raw':[0,0,0,91]}]}
        before=copy.deepcopy(snapshot);self.window.bag_snapshot=snapshot
        self.window.render_inventory();self.window.inventory_tabs.setCurrentWidget(self.window.component_table)
        self.window.gear_query.setText('屠夫');self.assertEqual(self.window.component_table.rowCount(),1)
        self.assertIn('迅影',self.window.component_table.item(0,1).text())
        self.assertEqual(self.window.component_table.item(0,2).text(),'速度 +12.4')
        self.window.component_table.selectRow(0);self.window.render_inventory()
        text=self.window.gear_details.toPlainText()
        self.assertIn('专属加成20%',text);self.assertIn('速度 +14.9',text);self.assertIn('速度 +5.2',text)
        self.assertIn('已锁定',text);self.assertEqual(snapshot,before)
        self.assertEqual(json.loads(text.split('原始记录：\n',1)[1]),raw)
        self.window.gear_query.setText('不存在的元件');self.assertEqual(self.window.component_table.rowCount(),0)

    def test_battle_details_shows_pending_raw_without_claiming_percent_semantics(self):
        unit=copy.deepcopy(self.battle['teams']['B'][0])
        raw=(1<<63)|(123<<8)|198;unit['attributes_raw']=[raw,201]
        def inspect(dialog):
            texts=[w.toPlainText() for w in dialog.findChildren(QPlainTextEdit)]
            pending=next(text for text in texts if '其他属性待对照' in text)
            self.assertIn(str(raw),pending);self.assertIn('#201',pending)
            self.assertNotIn('12.3%',pending)
            original=json.loads(next(text for text in texts if text.startswith('{')))
            self.assertEqual(original['attributes_raw'],[raw,201])
        self.modal(inspect);self.window.details(unit)

    def test_home_and_details_show_both_teams_totals_once_missing_and_zero(self):
        b=copy.deepcopy(self.battle);b['capture_time']+=100
        b['teams']['A'][0]['attributes_raw']=[(121<<8)|171,(1<<63)|(187<<8)|174,
                                            (1<<63)|(73<<8)|41,(116<<8)|58,(88<<8)|179,
                                            (63<<8)|80,(1<<63)|(74<<8)|83]
        b['teams']['B'][0]['attributes_raw']=[171,(1<<63)|(55<<8)|174,83]
        before=copy.deepcopy(b)
        # A local bag must never add its values to transmitted totals or an opponent.
        self.window.bag_snapshot={'components':[{'uid':9,'attributes_raw':[(900<<16)|5]}]}
        bid=self.archive.save_battle(b,'synthetic totals');self.window.browse_battle(bid)
        self.window.show();self.app.processEvents()
        values={w.accessibleName():w for w in self.window.findChildren(QLabel) if w.isVisibleTo(self.window.stack.widget(0))}
        for team,key,value in [('A','PVP增伤','12.1%'),('A','PVP减伤','18.7%'),
                               ('A','额外减伤','7.3%'),('A','无视防御','11.6%'),
                               ('A','结果增伤','6.3%'),('A','结果减伤','7.4%'),
                               ('B','PVP增伤','0%'),('B','PVP减伤','5.5%'),('B','额外减伤','—'),
                               ('B','结果增伤','—'),('B','结果减伤','0%')]:
            self.assertEqual(values[f'{team}方 30153 {key}'].text(),value)
        self.assertIn('对局开场总值',values['A方 30153 PVP增伤'].toolTip())
        # The overview's lower tables must not compress any attribute row.
        self.window.resize(1536,960);self.app.processEvents()
        for name in ('生命','暴击率','PVP增伤','结果增伤'):
            metric=values[f'A方 30153 {name}']
            self.assertGreaterEqual(metric.height(),metric.sizeHint().height())
        def inspect(dialog):
            texts=[w.toPlainText() for w in dialog.findChildren(QPlainTextEdit)]
            totals=next(t for t in texts if '不再次叠加库存' in t)
            self.assertIn('首领增伤：8.8%',totals)
            self.assertIn('PVP减伤：18.7%',totals)
            self.assertIn('伤害结果增伤：6.3%',totals)
            self.assertIn('伤害结果减伤：7.4%',totals)
        self.modal(inspect);self.window.details(self.window.latest['teams']['A'][0])
        self.assertEqual(self.archive.get(bid)['original'],before)
        # Navigating while visible creates children before style polishing.
        # Repeated renders must reserve the styled height, including the frame.
        # Wider glyph spacing reproduces Windows CJK metrics: a wrapping matrix
        # label may prefer two lines in sizeHint(), yet fit on one at its actual
        # layout width. Still reject real clipping at that width.
        base_style=self.window.styleSheet()
        for width,height,spacing in ((1536,960,0),(1050,700,0),(1536,960,7),(1050,700,7),(1536,960,0)):
            self.window.setStyleSheet(base_style+f'\nQLabel#matrixName {{letter-spacing:{spacing}px;}}')
            self.window.resize(width,height);self.window.browse_battle(bid);self.app.processEvents()
            self.app.processEvents()  # Complete nested layout requests after direction changes.
            for metric in self.window.findChildren(QLabel):
                if metric.accessibleName() and metric.isVisibleTo(self.window.stack.widget(0)):
                    required=metric.heightForWidth(metric.width()) if metric.hasHeightForWidth() else metric.sizeHint().height()
                    self.assertGreaterEqual(metric.height(),required,metric.accessibleName())
            for roster in self.window.team_layouts.values():
                cards=[roster.itemAt(i).widget() for i in range(roster.count())]
                for first,second in zip(cards,cards[1:]):
                    self.assertGreaterEqual(second.y(),first.y()+first.height())

    def test_home_shows_added_attributes_component_hints_and_full_potential(self):
        from battle_attributes import EXTRA_ATTRIBUTES
        from battle_widgets import ALL_BATTLE_ATTRIBUTE_KEYS
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QPushButton

        battle = copy.deepcopy(self.battle)
        battle['capture_time'] += 100
        attacker = battle['teams']['A'][0]
        attacker['attributes_raw'] = [
            (100 << 8) | 38, (170 << 8) | 41, (72 << 8) | 44,
            (247 << 8) | 47, (93 << 8) | 91, (147 << 8) | 94,
            (57 << 8) | 188, (1 << 63) | (61 << 8) | 197,
        ]
        battle['teams']['B'][0]['attributes_raw'] = [(100 << 8) | 47, 94]
        for units in battle['teams'].values():
            for hero_id in (32601, 32351, 30051):
                units.append(dict(units[0], hero_id=hero_id))
        bid = self.archive.save_battle(battle, 'synthetic opening stats')
        self.window.browse_battle(bid)
        self.window.show()

        def select_all(dialog):
            boxes = dialog.findChildren(QCheckBox)
            self.assertEqual(len(boxes), 8 + len(EXTRA_ATTRIBUTES))
            self.assertEqual(sum(box.isChecked() for box in boxes), 14)
            next(b for b in dialog.findChildren(QPushButton) if b.text() == '全选').click()
            dialog.commit()

        self.modal(select_all)
        self.window.edit_battle_attributes()
        self.assertEqual(self.archive.settings()['battle_attribute_keys'], list(ALL_BATTLE_ATTRIBUTE_KEYS))
        for width in (1050, 2048, 1050):
            self.window.resize(width, 800)
            QTest.qWait(100)
            a = self.window.team_layouts['A'].itemAt(0).widget()
            b = self.window.team_layouts['B'].itemAt(0).widget()
            badge = a.findChild(QLabel, 'fullPotentialBadge')
            self.assertTrue(badge.isVisible())
            self.assertFalse(badge.pixmap().isNull())
            self.assertIn('10%', badge.toolTip())
            self.assertIsNone(b.findChild(QLabel, 'fullPotentialBadge'))
            self.assertIsNone(b.findChild(QLabel, 'componentHint'))
            hint = a.findChild(QLabel, 'componentHint')
            for candidate in ('铁壁', '追袭／戏命／光佑', '晶刺／不屈', '急涌', '盾护'):
                self.assertIn(candidate, hint.text())
            self.assertGreaterEqual(hint.height(), hint.heightForWidth(hint.width()))
            values = {label.accessibleName(): label for label in a.findChildren(QLabel)}
            for name, percent in [('额外减伤', '17%'), ('普攻减伤', '6.1%'), ('终极增伤', '5.7%'),
                                  ('施加治疗', '7.2%'), ('受到治疗', '24.7%'),
                                  ('施加护盾', '9.3%'), ('受到护盾', '14.7%')]:
                label = values[f'A方 {attacker["hero_id"]} {name}']
                self.assertEqual(label.text(), percent)
                self.assertGreaterEqual(label.width(), label.sizeHint().width())
                self.assertGreaterEqual(label.height(), label.sizeHint().height())
            opponent_values = {label.accessibleName().split(' ', 2)[-1]: label.text()
                               for label in b.findChildren(QLabel) if label.accessibleName().startswith('B方 ')}
            self.assertEqual(opponent_values['受到护盾'], '0%')
            self.assertEqual(opponent_values['施加护盾'], '—')
            for roster in self.window.team_layouts.values():
                self.assertEqual(roster.count(), 4)
                for i in range(roster.count()):
                    card = roster.itemAt(i).widget()
                    self.assertEqual(len(card.cells), len(ALL_BATTLE_ATTRIBUTE_KEYS))
                    for cell in card.cells:
                        metric = cell.layout().itemAt(1).widget()
                        self.assertGreaterEqual(metric.width(), metric.sizeHint().width(), metric.accessibleName())
                        self.assertGreaterEqual(metric.height(), metric.sizeHint().height(), metric.accessibleName())
                    if i:
                        previous = roster.itemAt(i-1).widget()
                        self.assertGreaterEqual(card.y(), previous.y() + previous.height())
            self.assertEqual(self.window.battle_scroll.horizontalScrollBar().maximum(), 0)
        self.assertEqual(self.archive.get(bid)['original']['teams'], battle['teams'])

        def select_one(dialog):
            for box in dialog.findChildren(QCheckBox):
                box.setChecked(box.text() == '受到护盾')
            dialog.commit()

        self.modal(select_one)
        self.window.edit_battle_attributes()
        self.assertEqual(self.archive.settings()['battle_attribute_keys'], ['shield_received_bonus'])
        card = self.window.team_layouts['A'].itemAt(0).widget()
        self.assertEqual(card.attribute_keys, ['shield_received_bonus'])
        self.assertIsNotNone(card.findChild(QLabel, 'fullPotentialBadge'))

        def reset(dialog):
            next(b for b in dialog.findChildren(QPushButton) if b.text() == '恢复默认').click()
            dialog.commit()

        self.modal(reset)
        self.window.edit_battle_attributes()
        self.assertEqual(len(self.window.team_layouts['A'].itemAt(0).widget().cells), 14)

if __name__=='__main__':unittest.main()
