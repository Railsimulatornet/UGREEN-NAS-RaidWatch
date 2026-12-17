"""Check the RAID report's table structure without accessing disks or sending mail."""

from html import unescape
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "raidwatch" / "raidwatch.sh"

ARRAYS = [
    dict(name="md1", mount="Volume 1 (/volume1)", level="raid5", state_short="DEGRADED",
         active_devs="4", raid_devs="5", defect_devs="1", spare_devs="0",
         rebuild="46.7%", eta="943.4min", speed="183415K/sec",
         members=[dict(bay="2", disk="/dev/sdb", state="active sync", model="Disk & Co", serial="TEST-2"),
                  dict(bay="1", disk="", state="missing", model="Disk", serial="TEST-1")]),
    dict(name="md2", mount="Volume 2 (/volume2)", level="raid1", state_short="OK",
         active_devs="2", raid_devs="2", defect_devs="0", spare_devs="0",
         members=[dict(bay="M.2-1", disk="/dev/nvme0n1", state="active sync", model="SSD", serial="TEST-3")]),
]

OVERVIEW = {
    "de": ["Array", "Volume", "RAID-Level", "Status", "Aktiv/Gesamt", "Defekt", "Reserve", "Fortschritt", "Tempo/ETA"],
    "en": ["Array", "Mount", "RAID level", "State", "Active/Total", "Failed", "Spare", "Progress", "Speed/ETA"],
}
DRIVES = {
    "de": ["Schacht", "Datenträger", "Rolle/Status", "Modell", "Seriennummer"],
    "en": ["Bay", "Disk", "Role/State", "Model", "Serial"],
}


class RaidReportLayoutTests(unittest.TestCase):
    def test_tables_keep_raid_overview_and_volume_members_in_both_languages(self):
        blocks = re.findall(r"<<'PY'\n(.*?)\nPY\n", SCRIPT.read_text(encoding="utf-8"), re.DOTALL)
        renderer = next(block for block in blocks if "def report_table(" in block)
        # Supply parsed RAID data directly so host devices are never inspected.
        probe = "md_infos = [parse_mdadm_detail(a) for a in arrays]"
        self.assertIn(probe, renderer)
        renderer = renderer.replace(probe, 'md_infos = json.loads(os.environ["RAID_TEST_ARRAYS"])', 1)
        renderer = renderer.replace('open("/proc/mdstat",', 'open(tmp_path,', 1)

        with tempfile.TemporaryDirectory() as temporary:
            details = Path(temporary) / "report.txt"
            details.write_text("Test only", encoding="utf-8")
            for language in ("de", "en"):
                with self.subTest(language=language):
                    env = dict(os.environ, RW_LANG=language, KIND="ALARM", NAS="Test NAS", SHOW_DETAILS="1",
                               BAYMAP_FILE="", RAID_TEST_ARRAYS=json.dumps(ARRAYS))
                    result = subprocess.run([sys.executable, "-B", "-", str(details)], input=renderer,
                                            text=True, capture_output=True, check=True, env=env, timeout=15)
                    markup = result.stdout
                    tables = re.findall(r"<table\b[^>]*>(.*?)</table>", markup, re.DOTALL)
                    self.assertEqual(len(tables), 3)
                    headers = [[unescape(cell) for cell in re.findall(r"<th\b[^>]*>(.*?)</th>", table)]
                               for table in tables]
                    self.assertEqual(headers, [OVERVIEW[language], DRIVES[language], DRIVES[language]])
                    self.assertIn("Volume 1 (/volume1)", tables[0])
                    self.assertIn("Volume 2 (/volume2)", tables[0])
                    self.assertIn("46.7%", tables[0])
                    eta = ("Restzeit ca. 15 Std. 43 Min." if language == "de"
                           else "Remaining approx. 15 hr 43 min")
                    self.assertIn(eta, tables[0])
                    self.assertIn("183415K/s", tables[0])
                    self.assertLess(tables[1].index("TEST-1"), tables[1].index("TEST-2"))
                    self.assertIn("Disk &amp; Co", tables[1])
                    self.assertIn("TEST-3", tables[2])
                    self.assertGreater(markup.index("Test only"), markup.rindex("</table>"))


if __name__ == "__main__":
    unittest.main()
