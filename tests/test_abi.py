"""Keep native contract checks sensitive to partial logs and false negatives."""
import unittest

from abi.run import RESULTS, validate


class ProbeTests(unittest.TestCase):
    def log(self, mode):
        slots = [f"SLOT method={name} expected=1 changed_bytes={size} guards_ok=1"
                 for name, size in RESULTS]
        return "\n".join([*slots, f"NAMES mode={mode} calls=100", "PROBE failures=0", ""])

    def test_bad_width_guard_or_incomplete_probe_fails(self):
        log = self.log("adopt")
        validate(log, "adopt", 100)
        for old, new in (("changed_bytes=8", "changed_bytes=4"), ("guards_ok=1", "guards_ok=0"),
                         ("PROBE failures=0", ""), ("calls=100", "calls=10")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                validate(log.replace(old, new, 1), "adopt", 100)

    def test_balanced_ownership_rejects_orphan(self):
        log = self.log("balanced_copy") + "Orphan StringName: Image (static: 0, total: 1)\n"
        with self.assertRaises(ValueError):
            validate(log, "balanced_copy", 100)

    def test_negative_control_requires_one_outstanding_reference_per_lookup(self):
        log = self.log("copy_only")
        with self.assertRaises(ValueError):
            validate(log, "copy_only", 100)
        log += "Orphan StringName: Image (static: 0, total: 100)\nStringName: 1 unclaimed string names at exit.\n"
        validate(log, "copy_only", 100)
        with self.assertRaises(ValueError):
            validate(log.replace("total: 100", "total: 1"), "copy_only", 100)
