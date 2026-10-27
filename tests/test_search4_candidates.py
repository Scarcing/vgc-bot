import unittest
from vgc_pipeline.search4 import candidates


class CandidateCoverageTests(unittest.TestCase):
    def test_tiny_probability_defensive_orders_are_still_considered(self):
        msg={'choices':['move 1, move 1','move 2, move 1','switch 3, move 1','move 3, move 1','switch 3, switch 4'],
             'evidence':{'request':{'active':[{'moves':[{'id':'thunderbolt'},{'id':'fakeout'},{'id':'protect'}]}, {'moves':[{'id':'earthquake'}]}]}}}
        selected=candidates(msg,[.9,.099999,.0000003,.0000003,.0000004],4)
        self.assertIn(0,selected)
        self.assertIn(2,selected)
        self.assertIn(3,selected)
        self.assertIn(4,selected)


if __name__=='__main__':unittest.main()
