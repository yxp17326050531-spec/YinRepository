"""Frozen startup smoke check; always uses a new temporary archive."""
import json
from pathlib import Path
import tempfile
import traceback


def run(report):
    result={'ok':False};window=None;archive=None
    try:
        from PySide6.QtWidgets import QApplication
        from qt_app import MainWindow,VERSION
        from storage import Archive
        from core import load_mappings
        from artwork import catalogue,portrait
        from turn_simulator_dialog import TurnSimulatorDialog
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            try:
                archive=Archive(tmp);window=MainWindow(archive);window.navigate(0);window.show();app.processEvents()
                if not load_mappings().get('heroes'):raise RuntimeError('Hero mapping missing')
                for kind in ('heroes','shells','matrices'):
                    names=catalogue().get(kind,{})
                    if not names:
                        raise RuntimeError('Artwork catalogue missing: '+kind)
                    for name in names:
                        if portrait(kind,name,24).isNull():
                            raise RuntimeError(f'Artwork missing: {kind}/{name}')
                if not window.overview_header.property('decorated') or any(
                        corner.isNull() for corner in window.overview_header.corners):
                    raise RuntimeError('Gold overview header artwork missing')
                if any(button.icon().isNull() for button in window.nav.buttons()):
                    raise RuntimeError('Sidebar icon missing')
                window.theme_picker.setCurrentIndex(window.theme_picker.findData('classic'))
                if window.overview_header.property('decorated') or archive.settings().get('interface_theme') != 'classic':
                    raise RuntimeError('Interface theme switch failed')
                dialog=TurnSimulatorDialog(window, (), None)
                dialog.load_example()
                if window.turn_simulator_button.text() != '行动条分析':
                    raise RuntimeError('Combined action timeline entry is missing')
                quick=dialog.quick
                quick.rows[0][1].setCurrentIndex(quick.rows[0][1].findData('doki'))
                quick.run_button.click()
                if quick.slider.maximum() < 9 or not quick.playback.button.isEnabled():
                    raise RuntimeError('Quick action playback is missing detailed steps')
                dialog.skill.setCurrentIndex(dialog.skill.findData('doki'))
                dialog.play()
                if dialog.frame_slider.maximum() < 9:
                    raise RuntimeError('Doki action timeline missing steps')
                dialog.frame_slider.setValue(1)
                if '第 1 次' not in dialog.frame_label.text() or dialog.timeline.grab().isNull():
                    raise RuntimeError('Action timeline slider failed')
                dialog.close()
                result={'ok':True,'version':VERSION,'check':'Qt startup, isolated archive, artwork, themes and action timeline'}
            finally:
                if window:window.close();app.processEvents()
                if archive:
                    for handler in archive.logger.handlers[:]:handler.close();archive.logger.removeHandler(handler)
        from exe_updater import install_root, record_update_cleanup
        record_update_cleanup(report, install_root(), VERSION)
    except Exception:result={'ok':False,'error':traceback.format_exc()}
    Path(report).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    return 0 if result['ok'] else 1
