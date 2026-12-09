# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs --version` names the release, so a fresh download can say what it is."""

import contextlib
import io
import unittest

from quarter import VERSION
from quarter.proofs import main


class Version(unittest.TestCase):
    def test_version_prints_the_release_and_exits_zero(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--version"])
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue(), f"quarter-proofs {VERSION}\n")

    def test_usage_lists_the_flag(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main([])
        self.assertEqual(code, 2)
        self.assertIn("quarter proofs --version", err.getvalue())


if __name__ == "__main__":
    unittest.main()
