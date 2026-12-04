import re
import unittest
from pathlib import Path


class RebuildProgressTests(unittest.TestCase):
    def test_progress_stays_with_its_array(self):
        shell = (Path(__file__).parents[1] / 'raidwatch/raidwatch.sh').read_text(encoding='utf-8')
        function = shell.split('\ndef parse_mdstat_progress(', 1)[1].split('\ndef parse_mdadm_detail(', 1)[0]
        scope = {
            're': re,
            'mdstat': (
                'md2 : active raid1 sda[0] sdb[1]\n'
                '      10000 blocks [2/2] [UU]\n'
                'md1 : active raid1 sdc[0] sdd[1]\n'
                '      10000 blocks [2/1] [U_]\n'
                '      [====>................] recovery = 22.5% finish=1.5min speed=2048K/sec\n'
            ),
        }
        exec('def parse_mdstat_progress(' + function, scope)
        parse = scope['parse_mdstat_progress']
        self.assertEqual(parse('md2'), ('', '', ''))
        self.assertEqual(parse('md1'), ('22.5%', '1.5min', '2048K/sec'))


if __name__ == '__main__':
    unittest.main()
