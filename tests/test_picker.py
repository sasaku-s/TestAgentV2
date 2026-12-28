"""模拟系统目录对话框。真实 Tk 仅创建隐藏窗口，不需要手工点选。"""

import subprocess
import sys
import unittest
from unittest.mock import patch
from workspace.picker import FolderPicker


class PickerTest(unittest.TestCase):
    def test_reuse_and_cancel(self):
        picker = FolderPicker()
        self.addCleanup(picker.close)
        script = """
from tkinter import filedialog
from workspace.picker import serve
answers = iter(['', 'D:/测试 目录'])
filedialog.askdirectory = lambda **kw: next(answers)
serve()
"""
        spawn = subprocess.Popen

        def mock_window(args, **kwargs):
            return spawn([sys.executable, "-B", "-X", "utf8", "-c", script], **kwargs)

        with patch(
            "workspace.picker.subprocess.Popen", side_effect=mock_window
        ) as factory:
            proc = picker.prepare()
            self.assertEqual(picker.pick(), "")
            self.assertEqual(picker.pick(), "D:/测试 目录")
            self.assertIs(proc, picker.prepare())
            factory.assert_called_once()
        picker.close()
        self.assertIsNotNone(proc.poll())

    def test_reject_duplicate_window(self):
        picker = FolderPicker()
        with picker._busy, self.assertRaises(ValueError):
            picker.pick()
