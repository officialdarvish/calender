import unittest
from pathlib import Path
from unittest.mock import patch
from masi import ops

class AppRunTests(unittest.TestCase):
    def test_absolute_runuser_with_restricted_path(self):
        with patch.object(ops,"runuser_path",return_value="/usr/sbin/runuser"),patch.object(ops,"run") as run:
            dest=Path("/fixture/release")
            ops.app_run(dest,"manage.py","migrate","--noinput",values={"MASI_DEV":"1"})
            args=run.call_args.args
            self.assertEqual(args[:5],("/usr/sbin/runuser","--preserve-environment","-u",ops.USER,"--"))
            self.assertEqual(args[5],str(dest/".venv/bin/python"))
            self.assertEqual(run.call_args.kwargs["env"]["PATH"],"/usr/bin:/bin")
            self.assertEqual(run.call_args.kwargs["env"]["MASI_DEV"],"1")
    def test_missing_runuser_fails_clearly(self):
        with patch.object(ops.os.path,"isfile",return_value=False):
            with self.assertRaisesRegex(RuntimeError,"util-linux"):
                ops.runuser_path()
