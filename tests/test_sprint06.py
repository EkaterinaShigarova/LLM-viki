import unittest

from scripts.audit_sprint06 import exact_kendall, geo, recalculate
from scripts.verify_sprint06 import verify


class Sprint06Tests(unittest.TestCase):
    def test_independent_inversion_distribution(self):
        self.assertEqual(exact_kendall([4, 3, 2, 1]), (-1, 2/24))
        self.assertEqual(exact_kendall([1, 3, 2]), (1/3, 1))
        with self.assertRaises(ValueError):
            exact_kendall([1, 1])

    def test_bearing_and_incorrect_DMS(self):
        distance, bearing = geo(((51, 30, 16), (104, 14, 40)), ((51, 31, 14), (104, 15, 6)))
        self.assertAlmostEqual(distance, 1.86, places=2)
        self.assertTrue(0 < bearing < 90)
        with self.assertRaises(ValueError):
            geo(((51, 30, 91), (104, 14, 78)), ((51, 31, 14), (104, 15, 6)))

    def test_sprint_audit(self):
        self.assertEqual(verify()["cases"], {"UNRESOLVED": 5, "PARTIALLY_RESOLVED": 3})
        calculations = recalculate()
        self.assertEqual(len(calculations), len({(v["case_id"], v["metric"], v["formula"])
                                                 for v in calculations}))
