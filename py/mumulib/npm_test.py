# pyright: standard
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mumulib import npm


class TestNpm(unittest.TestCase):
    def test_it_prints_the_package_that_make_dist_copied_in(self):
        # The package that make dist copies in, and that the wheel ships
        package = json.loads((npm.PACKAGE / "package.json").read_text())
        self.assertEqual(package["name"], "mumulib")
        self.assertIn("./vite-plugin-sfc", package["exports"])
        self.assertTrue((npm.PACKAGE / "dist" / "vite" / "sfc.mjs").is_file())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(npm.main(), 0)
        self.assertEqual(out.getvalue(), f"{npm.PACKAGE}\n")

    def test_without_it_it_says_how_to_make_it(self):
        with tempfile.TemporaryDirectory() as empty:
            err = io.StringIO()
            with (
                mock.patch.object(npm, "PACKAGE", Path(empty)),
                contextlib.redirect_stderr(err),
            ):
                self.assertEqual(npm.main(), 1)
        self.assertIn("make dist", err.getvalue())


if __name__ == "__main__":
    unittest.main()
