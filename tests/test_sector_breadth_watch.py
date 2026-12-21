import unittest
from scripts.sector_breadth_watch import scan, quotes

class SectorBreadthTest(unittest.TestCase):
    def setUp(self):
        self.keys=[('TWSE',str(i)) for i in range(6)]
        self.series=[dict.fromkeys(self.keys,100) for _ in range(6)]
        for k in self.keys[:3]:
            self.series[-1][k]=110
        self.series[-1][self.keys[3]]=102
        self.series[0][self.keys[4]]=70
        self.series[2][self.keys[5]]=None

    def test_laggard_and_pending_quality(self):
        k=self.keys[3]
        r=scan({'theme':set(self.keys)},self.series,{k:'MISSING_NORMALIZED_EIGHT_QUARTERS'})
        g=r['groups'][0]
        self.assertTrue(g['active'])
        self.assertEqual(g['strong_count'],3)
        self.assertEqual([x['code'] for x in g['laggards']],[k[1]])
        self.assertEqual(g['laggards'][0]['valuation_status'],'MISSING_NORMALIZED_EIGHT_QUARTERS')

    def test_breadth_requires_three_and_coverage(self):
        self.series[-1][self.keys[0]]=100
        self.assertFalse(scan({'theme':set(self.keys)},self.series)['groups'][0]['active'])
        self.series[-1][self.keys[0]]=110
        self.series[-1][self.keys[4]]=None
        self.series[-1][self.keys[5]]=None
        self.assertFalse(scan({'theme':set(self.keys)},self.series)['groups'][0]['active'])

    def test_duplicate_and_wrong_date(self):
        row={'market':'TWSE','code':'1234','close':1,'date':'2026-12-21'}
        for rows,date in [([row,row],'2026-12-21'),([row],'2026-12-20')]:
            with self.assertRaises(ValueError):
                quotes(rows,date)

    def test_no_future_data(self):
        with self.assertRaises(ValueError):
            scan({'theme':set(self.keys)},self.series+[{}])
    
    def test_defensive_proxy(self):
        for k in self.keys:
            self.series[-1][k]=96
        self.series[-1][self.keys[0]]=104
        r=scan({'theme':set(self.keys)},self.series)
        self.assertTrue(r['market_median_is_not_index_return'])
        self.assertEqual([x['code'] for x in r['defensive_watch']],[self.keys[0][1]])

if __name__=='__main__':
    unittest.main()
