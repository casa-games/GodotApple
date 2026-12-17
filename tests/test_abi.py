"""Keep native contract checks sensitive to partial logs and false negatives."""
import unittest

from abi.run import RESULTS, validate, validate_interface


class InterfaceTests(unittest.TestCase):
    names = ("classdb_construct_object", "classdb_register_extension_class2",
             "string_new_with_utf8_chars_and_len", "classdb_construct_object3")

    def setUp(self):
        self.entries = [{"name": name, "deprecated": {}} for name in self.names[:-1]]
        self.entries.append({"name": self.names[-1]})
        self.normal = "\n".join(f"INTERFACE {name} 1" for name in self.names)
        errors = [f"ERROR: Attempt to get non-existent interface function: '{name}'." for name in self.names[:2]]
        self.strict = "\n".join([*errors, *(f"INTERFACE {name} {int(i >= 2)}" for i, name in enumerate(self.names))])

    def test_only_disabled_deprecated_entries_can_be_absent(self):
        self.assertEqual(0, validate_interface(self.normal, self.entries, strict=False))
        self.assertEqual(2, validate_interface(self.strict, self.entries, strict=True))
        for log, strict in ((self.normal, True), (self.strict, False)):
            with self.assertRaises(ValueError):
                validate_interface(log, self.entries, strict)

    def test_missing_control_duplicate_lookup_and_unrelated_error_fail(self):
        for entries in ([], self.entries[1:], self.entries * 2):
            with self.assertRaises(ValueError):
                validate_interface(self.strict, entries, strict=True)
        for log in (self.strict.split("\n", 1)[1], self.strict + "\nERROR: engine error",
                    self.strict + "\nINTERFACE classdb_construct_object3 1",
                    self.strict.replace("classdb_construct_object3 1", "classdb_construct_object3 0")):
            with self.assertRaises(ValueError):
                validate_interface(log, self.entries, strict=True)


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
