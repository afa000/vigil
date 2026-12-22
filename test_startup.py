import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from startup import NAME, configure


class StartupTests(unittest.TestCase):
    def test_enable_disable_and_conflict_without_touching_registry(self):
        reg = MagicMock(KEY_READ=1, KEY_SET_VALUE=2, REG_SZ=1)
        reg.QueryValueEx.side_effect = FileNotFoundError
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "Sample project"
            self.assertEqual(configure(reg, "status", root), "Disabled")
            with self.assertRaises(ValueError):
                configure(reg, "enable", root)
            reg.SetValueEx.assert_not_called()
            for name in (".venv/Scripts/pythonw.exe", "dashboard_api.py", "dashboard/dist/index.html"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            self.assertEqual(configure(reg, "enable", root), "Enabled")
            command = reg.SetValueEx.call_args.args[-1]
            self.assertEqual(command, f'"{root / ".venv/Scripts/pythonw.exe"}" "{root / "dashboard_api.py"}"')
            reg.QueryValueEx.side_effect = None
            reg.QueryValueEx.return_value = ("other application", 1)
            with self.assertRaises(ValueError):
                configure(reg, "disable", root)
            reg.DeleteValue.assert_not_called()
            reg.QueryValueEx.return_value = (command, 1)
            self.assertEqual(configure(reg, "disable", root), "Disabled")
            reg.DeleteValue.assert_called_once_with(reg.OpenKey.return_value.__enter__.return_value, NAME)
