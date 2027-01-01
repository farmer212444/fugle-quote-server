import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from scripts import annual_backfill as a


class Archive(unittest.TestCase):
    def test_sessions(self):
        d=a.json.loads(a.Path('research/annual_session_candidates.json').read_text())
        months,days=a.calendar(d)
        self.assertEqual((len(months),len(days)),(36,726))
        self.assertEqual([int(x[:4]) for x in a.interleave(days)[:3]],list(a.HISTORY))
        self.assertEqual(len(list(a.sources(months,days))),1602)
        self.assertTrue(a.ETF_SUSPENSION.issubset(days))
        self.assertEqual(sorted(set(days)),days)
        del d['2026-07']
        with self.assertRaises(ValueError):
            a.calendar(d)

    def test_rejection(self):
        for kind in ['price_TWSE','price_TPEX','revenue_TWSE','master_TPEX','insider','events_TWSE']:
            with self.assertRaises(ValueError):
                a.check(kind,'2024-01-04' if kind.startswith('price') else '2024-01',b'{}')

    @patch.object(a.time,'sleep')
    @patch.object(a,'fetch',return_value=b'{"stat":"OK","fields":["\\u9664\\u606f"],"data":[["113/04/08"]]}')
    def test_cache(self,fetch,sleep):
        with TemporaryDirectory() as p,patch.object(a,'ROOT',a.Path(p)):
            items=[('events_TWSE','2024','example',None)]
            for i in range(2):
                self.assertEqual(a.collect(items,1,float('inf'))['events_TWSE']['observed'],1)
            self.assertEqual(fetch.call_count,1)
            next(a.Path(p).rglob('*.gz')).write_bytes(b'bad')
            self.assertEqual(a.collect(items,1,float('inf'))['events_TWSE']['observed'],0)
