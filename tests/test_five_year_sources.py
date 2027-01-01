import json
import tempfile
import unittest
from pathlib import Path
from scripts.five_year_sources import inventory, dependencies
from urllib.parse import urlparse, parse_qs


def example(url):
    d = parse_qs(urlparse(url).query)["date"][0]
    return json.dumps(dict(stat="OK",title="0050 測試",fields=[
        "日期","成交股數","成交金額","開盤價","最高價","最低價","收盤價"],
        data=[[str(int(d[:4])-1911)+"/"+d[4:6]+"/04","100","200","2","3","1","2"]])).encode()


class Inventory(unittest.TestCase):
    def test_recheck_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = inventory(root, root/"out", example,0)
            self.assertEqual(dependencies(2024),["2023-Q3","2022-Q4","2022-Q3"])
            self.assertEqual(len(data["years"]),3)
            self.assertEqual(data["years"]["2026"]["observed_sessions"],12)
            self.assertFalse(data["calendar_verified"])
            self.assertFalse(data["total_return_verified"])
            ref = json.loads((root/"out/2024-01.json").read_text())
            (root/"out"/ref["archive_path"]).write_bytes(b"bad")
            again = inventory(root,root/"out",lambda url:self.fail(url),0)
            self.assertIn("2024-01",again["years"]["2024"]["benchmark_gaps"])

    def test_no_result_imputed_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            data=inventory(root,root/"out",lambda url:b"{}",0)
            self.assertTrue(all(len(y["benchmark_gaps"])==12 for y in data["years"].values()))
