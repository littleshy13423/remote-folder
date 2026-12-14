from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import __main__ as desktop


class WindowsRuntimeTests(unittest.TestCase):
    def test_windows_uses_netfx_even_when_coreclr_is_requested_in_environment(self):
        pythonnet = SimpleNamespace(load=Mock())
        with patch.object(sys, 'platform', 'win32'), patch.dict(sys.modules, {'pythonnet': pythonnet}), patch.dict(os.environ, {'PYTHONNET_RUNTIME': 'coreclr'}):
            desktop.configure_windows_runtime()
            pythonnet.load.assert_called_once_with('netfx')
            self.assertEqual(os.environ['PYTHONNET_RUNTIME'], 'netfx')

    def test_other_platform_does_not_initialize_windows_clr(self):
        pythonnet = SimpleNamespace(load=Mock())
        with patch.object(sys, 'platform', 'darwin'), patch.dict(sys.modules, {'pythonnet': pythonnet}), patch.dict(os.environ, {'PYTHONNET_RUNTIME': 'mono'}):
            desktop.configure_windows_runtime()
            pythonnet.load.assert_not_called()
            self.assertEqual(os.environ['PYTHONNET_RUNTIME'], 'mono')

    def test_main_initializes_netfx_before_using_webview(self):
        calls = []
        pythonnet = SimpleNamespace(load=Mock(side_effect=lambda name: calls.append(name)))

        class Settings(dict):
            def __setitem__(self, key, value):
                self_test.assertEqual(calls, ['netfx'])
                super().__setitem__(key, value)

        self_test = self
        webview = SimpleNamespace(settings=Settings(), create_window=Mock(return_value=None), start=Mock())
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(sys, 'platform', 'win32'), patch.dict(sys.modules, {'pythonnet': pythonnet, 'webview': webview}), patch.dict(os.environ), patch.object(desktop, 'get_home', return_value=Path(directory)), patch.object(desktop.logging, 'basicConfig'), patch.object(desktop, 'sweep_cache'), patch.object(desktop, 'choose_port', return_value=8765), patch.object(desktop, 'start_server', return_value=SimpleNamespace(should_exit=False)), patch.object(desktop, 'wait_until_ready'):
                desktop.main()
        webview.start.assert_called_once_with(gui='edgechromium')

    def test_failed_netfx_initialization_is_reported_without_starting_server(self):
        with patch.object(desktop, 'configure_windows_runtime', side_effect=RuntimeError('CLR unavailable')), patch.object(desktop, 'get_home', return_value=Path(tempfile.gettempdir())), patch.object(desktop.logging, 'basicConfig'), patch.object(desktop, 'show_error') as show_error, patch.object(desktop, 'start_server') as start_server:
            with self.assertRaises(SystemExit) as exit_error:
                desktop.main()
        self.assertEqual(exit_error.exception.code, 1)
        self.assertIn('CLR unavailable', show_error.call_args.args[0])
        start_server.assert_not_called()

    def test_linux_starts_gtk_without_windows_runtime(self):
        pythonnet = SimpleNamespace(load=Mock())
        webview = SimpleNamespace(settings={}, create_window=Mock(return_value=None), start=Mock())
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            with patch.object(sys, 'platform', 'linux'), patch.object(os, 'name', 'posix'), patch.dict(sys.modules, {'pythonnet': pythonnet, 'webview': webview}), patch.dict(os.environ), patch.object(desktop, 'get_home', return_value=home), patch.object(desktop.logging, 'basicConfig'), patch.object(desktop, 'sweep_cache'), patch.object(desktop, 'choose_port', return_value=8765), patch.object(desktop, 'start_server', return_value=SimpleNamespace(should_exit=False)), patch.object(desktop, 'wait_until_ready'):
                desktop.main()
                self.assertEqual(os.environ.get('PYWEBVIEW_GUI'), 'gtk')
        webview.start.assert_called_once_with(gui='gtk')
        pythonnet.load.assert_not_called()

    def test_linux_double_click_falls_back_when_gsettings_is_missing(self):
        from app.desktop import DesktopBridge

        bridge = DesktopBridge()
        with patch.object(sys, 'platform', 'linux'), patch.object(os, 'name', 'posix'), patch('app.desktop.subprocess.run', side_effect=OSError('missing')):
            self.assertEqual(bridge.double_click_time_ms(), 400)

    @patch('app.desktop.downloads.downloads_dir', new=tempfile.gettempdir)
    def test_linux_save_dialog_uses_the_window(self):
        from app.desktop import DesktopBridge

        bridge = DesktopBridge()
        window = Mock()
        window.create_file_dialog.return_value = ('/tmp/notes.zip',)
        bridge._window = window
        webview = SimpleNamespace(FileDialog=SimpleNamespace(SAVE='save'))
        with patch.object(os, 'name', 'posix'), patch.dict(sys.modules, {'webview': webview}), patch('app.desktop.downloads.issue', return_value='tok'):
            chosen = bridge.choose_save_path('notes.zip')
        self.assertEqual(chosen, {'ok': True, 'token': 'tok', 'path': '/tmp/notes.zip'})
        self.assertEqual(window.create_file_dialog.call_args.kwargs['directory'], tempfile.gettempdir())
        self.assertEqual(window.create_file_dialog.call_args.kwargs['save_filename'], 'notes.zip')

    @patch('app.desktop.downloads.downloads_dir', new=tempfile.gettempdir)
    def test_posix_save_dialog_runs_directly_on_worker_thread(self):
        from app.desktop import DesktopBridge

        for platform_name in ('darwin', 'linux'):
            with self.subTest(platform=platform_name):
                bridge = DesktopBridge()
                seen_threads = []

                def fake_dialog(*_args, **_kwargs):
                    seen_threads.append(threading.current_thread())
                    return ('/tmp/report.zip',)

                window = SimpleNamespace(create_file_dialog=fake_dialog)
                bridge._window = window
                webview = SimpleNamespace(FileDialog=SimpleNamespace(SAVE='save'))
                result_box = {}

                def worker():
                    with patch.object(sys, 'platform', platform_name), patch.object(os, 'name', 'posix'), patch.dict(sys.modules, {'webview': webview}), patch('app.desktop.downloads.issue', return_value='tok'):
                        result_box['chosen'] = bridge.choose_save_path('report.zip')

                thread = threading.Thread(target=worker)
                thread.start()
                thread.join(timeout=5)
                self.assertFalse(thread.is_alive())
                self.assertEqual(result_box['chosen'], {'ok': True, 'token': 'tok', 'path': '/tmp/report.zip'})
                self.assertEqual(seen_threads, [thread])
                self.assertIsNot(seen_threads[0], threading.main_thread())

    @patch('app.desktop.downloads.downloads_dir', new=tempfile.gettempdir)
    def test_save_dialog_rejects_overlapping_calls(self):
        from app.desktop import DesktopBridge

        bridge = DesktopBridge()
        entered = threading.Event()
        release = threading.Event()
        calls = 0

        def blocking_dialog(*_args, **_kwargs):
            nonlocal calls
            calls += 1
            entered.set()
            release.wait(timeout=5)
            return ('/tmp/first.zip',)

        bridge._window = SimpleNamespace(create_file_dialog=blocking_dialog)
        webview = SimpleNamespace(FileDialog=SimpleNamespace(SAVE='save'))
        first_result = {}

        def first():
            with patch.object(sys, 'platform', 'darwin'), patch.object(os, 'name', 'posix'), patch.dict(sys.modules, {'webview': webview}), patch('app.desktop.downloads.issue', return_value='tok1'):
                first_result['value'] = bridge.choose_save_path('first.zip')

        thread = threading.Thread(target=first)
        thread.start()
        self.assertTrue(entered.wait(timeout=5))
        with patch.object(sys, 'platform', 'darwin'), patch.object(os, 'name', 'posix'), patch.dict(sys.modules, {'webview': webview}):
            second_result = bridge.choose_save_path('second.zip')
        release.set()
        thread.join(timeout=5)
        self.assertEqual(second_result, {'ok': False, 'cancelled': True})
        self.assertEqual(first_result['value'], {'ok': True, 'token': 'tok1', 'path': '/tmp/first.zip'})
        self.assertEqual(calls, 1)

    def test_posix_open_uses_xdg_open(self):
        from app.shell_open import open_default

        note = Path('note.txt')
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('RF_OPEN_DRY_RUN', None)
            with patch.object(sys, 'platform', 'linux'), patch.object(os, 'name', 'posix'), patch('app.shell_open.subprocess.run', return_value=SimpleNamespace(returncode=0, stderr='', stdout='')) as run:
                open_default(note)
        command = run.call_args.args[0]
        self.assertTrue(str(command[0]).endswith('xdg-open'))
        self.assertEqual(command[1], str(note))

    def test_posix_file_picker_uses_zenity(self):
        from app.pick_file import pick_file

        def which(name):
            return '/usr/bin/zenity' if name == 'zenity' else None

        completed = SimpleNamespace(returncode=0, stdout='/home/a/key\n')
        with patch.object(sys, 'platform', 'linux'), patch.object(os, 'name', 'posix'), patch('app.pick_file.shutil.which', side_effect=which), patch('app.pick_file.subprocess.run', return_value=completed) as run:
            self.assertEqual(pick_file(), '/home/a/key')
        self.assertEqual(run.call_args.args[0][0], 'zenity')

    def test_mac_open_uses_the_open_command(self):
        from app.shell_open import open_default

        note = Path('note.txt')
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('RF_OPEN_DRY_RUN', None)
            with patch.object(sys, 'platform', 'darwin'), patch('app.shell_open.subprocess.run', return_value=SimpleNamespace(returncode=0, stderr='', stdout='')) as run:
                open_default(note)
        self.assertEqual(run.call_args.args[0], ['open', str(note)])

    def test_mac_file_picker_uses_osascript(self):
        from app.pick_file import pick_file

        completed = SimpleNamespace(returncode=0, stdout='/Users/a/key\n')
        with patch.object(sys, 'platform', 'darwin'), patch('app.pick_file.subprocess.run', return_value=completed) as run:
            self.assertEqual(pick_file(), '/Users/a/key')
        self.assertEqual(run.call_args.args[0][0], 'osascript')

    def test_mac_starts_cocoa_without_windows_runtime(self):
        pythonnet = SimpleNamespace(load=Mock())
        webview = SimpleNamespace(settings={}, create_window=Mock(return_value=None), start=Mock())
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            with patch.object(sys, 'platform', 'darwin'), patch.object(os, 'name', 'posix'), patch.dict(sys.modules, {'pythonnet': pythonnet, 'webview': webview}), patch.dict(os.environ), patch.object(desktop, 'get_home', return_value=home), patch.object(desktop.logging, 'basicConfig'), patch.object(desktop, 'sweep_cache'), patch.object(desktop, 'choose_port', return_value=8765), patch.object(desktop, 'start_server', return_value=SimpleNamespace(should_exit=False)), patch.object(desktop, 'wait_until_ready'):
                desktop.main()
                self.assertEqual(os.environ.get('PYWEBVIEW_GUI'), 'cocoa')
        webview.start.assert_called_once_with(gui='cocoa')
        pythonnet.load.assert_not_called()


if __name__ == '__main__':
    unittest.main()
