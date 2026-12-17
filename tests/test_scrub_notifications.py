"""Synthetic MD snapshots and bilingual mail previews, without NAS or SMTP access."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_notification_retry import function


FUNCTIONS = (
    "is_en", "msg", "localize_kind", "hash_text", "load_state", "save_state",
    "check_mdraid", "build_report_text", "scrub_volume_label", "send_scrub_mail", "scrub_notifications", "main_once",
)


class ScrubbingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.calls = self.root / "mail"
        self.mdstat = self.root / "mdstat"
        self.sysfs = self.root / "sys"
        (self.sysfs / "md0/md").mkdir(parents=True)
        self.script = "\n".join(function(name) for name in FUNCTIONS).replace(
            "/proc/mdstat", str(self.mdstat),
        ).replace("/sys/block/", str(self.sysfs) + "/")
        self.script += r'''
log() { :; }
date() {
  if [[ "$*" == '+%s' ]]; then
    printf '%s\n' "$TEST_NOW"
  else
    command date "$@"
  fi
}
lsblk() {
  if [[ "$TEST_VOLUME" == 1 ]]; then
    printf '/volume2\n/volume2\n/volume7\n/volume8/other-mount\n'
  fi
}
mdadm() {
  printf ' State : %s\n Failed Devices : %s\n' "$MD_DETAIL" "$FAILED"
}
send_mail() {
  printf '%s\n%s\n%s\n==MAIL==\n' "$1" "$2" "$3" >>"$CALLS"
  [[ "$FAIL_MAIL" != 1 ]]
}
make_html_report() { printf '<p>RAID alarm</p>'; }
main_once
'''
        self.script = "set -euo pipefail\n" + self.script

    def snapshot(self, *, sync="idle", full=True, readable=True):
        if not readable:
            self.mdstat.unlink(missing_ok=True)
            return
        (self.sysfs / "md0/md/sync_action").write_text(sync + "\n")
        members = "[2/2] [UU]" if full else "[2/1] [U_]"
        progress = "" if sync == "idle" else f"      [=>...] {sync} = 20.0% finish=4min\n"
        self.mdstat.write_text(f"md0 : active raid5 a_a[0] b_b[1]\n   1000 blocks {members}\n{progress}\n")

    def poll(self, language="de", failure=False, degraded=False, expected=0, mail_format="html", now=10000, mapped=True):
        env = dict(os.environ, REPORT_LANG=language, NAS_NAME="Test & NAS", SUBJECT_PREFIX="[RAID]",
                   STATE_FILE=str(self.root / "raidwatch_state.env"),
                   SCRUB_FILE=str(self.root / "scrubs"), SCRIPT_ID="raidwatch.sh v1.2.2",
                   TEST_MAIL="0", CHECK_MDRAID="1", CHECK_BTRFS="0", CHECK_ZFS="0",
                   FORCE_SEND="0", ALERT_ON_CHANGE="0", ALERT_COOLDOWN_SECONDS="3600",
                   MAIL_FORMAT=mail_format, LOG_NO_CHANGE_RUNS="0", CALLS=str(self.calls),
                   TEST_NOW=str(now), TZ="UTC", TEST_VOLUME="1" if mapped else "0",
                   FAIL_MAIL="1" if failure else "0",
                   MD_DETAIL="clean, degraded" if degraded else "clean", FAILED="1" if degraded else "0")
        result = subprocess.run(["bash", "-c", self.script], text=True, capture_output=True, env=env, timeout=15)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def emails(self):
        if not self.calls.exists():
            return []
        return self.calls.read_text(encoding="utf-8").split("==MAIL==\n")[:-1]

    def lifecycle(self, language, start, end, duration, end_time):
        self.snapshot()
        self.poll(language)
        self.snapshot(sync="check")
        (self.sysfs / "md0/md/mismatch_cnt").write_text("16\n")
        self.poll(language)
        self.poll(language)
        self.snapshot(readable=False)
        self.poll(language)
        self.snapshot()
        self.poll(language, now=10420)
        self.poll(language, now=10500)
        start_mail, end_mail = self.emails()
        self.assertIn(start, start_mail)
        self.assertIn(end, end_mail)
        self.assertIn("Test &amp; NAS", start_mail)
        self.assertIn("Volume 2, Volume 7 (md0)", start_mail)
        self.assertNotIn("Volume 8", start_mail)
        self.assertIn(end_time, end_mail)
        self.assertIn("16", end_mail)
        self.assertIn(duration, end_mail)
        self.assertIn("raidwatch.sh v1.2.2", end_mail)

    def test_german_lifecycle(self):
        self.lifecycle("de", "Datenorganisation gestartet", "Datenorganisation beendet",
                       "Laufzeit ca. 7 Min.", "Ende erkannt am 01.01.1970 um 02:53 Uhr")

    def test_english_lifecycle(self):
        self.lifecycle("en", "Data scrubbing started", "Data scrubbing ended",
                       "Duration approx. 7 min", "End detected on 01 Jan 1970 at 02:53")

    def test_real_fault_during_scrubbing(self):
        self.snapshot(sync="check", full=False)
        self.poll(degraded=True)
        alarm, start = self.emails()
        self.assertIn("[ALARM]", alarm)
        self.assertIn("Datenorganisation gestartet", start)

    def test_resync_and_existing_faults_still_alert(self):
        self.snapshot(sync="resync")
        self.poll()
        (alarm,) = self.emails()
        self.assertIn("[ALARM]", alarm)

    def test_reads_proc_progress_when_sysfs_is_missing(self):
        self.snapshot(sync="check")
        (self.sysfs / "md0/md/sync_action").unlink()
        self.poll()
        (start,) = self.emails()
        self.assertIn("Datenorganisation gestartet", start)

    def test_retries_start_and_end_only_until_delivered(self):
        self.snapshot(sync="check")
        self.poll(failure=True, expected=1, mail_format="text")
        self.poll(mail_format="text")
        self.snapshot()
        self.poll(failure=True, expected=1, mail_format="text", now=10300)
        self.poll(mail_format="text", now=10600)
        self.poll(mail_format="text", now=10900)
        mails = self.emails()
        self.assertEqual(len(mails), 4)
        self.assertIn("Datenorganisation gestartet", mails[0])
        self.assertIn("Datenorganisation gestartet", mails[1])
        self.assertIn("Datenorganisation beendet", mails[2])
        self.assertIn("Datenorganisation beendet", mails[3])
        self.assertNotIn("<p>", "".join(mails))
        self.assertIn("Laufzeit ca. 5 Min.", mails[2])
        self.assertIn("Laufzeit ca. 5 Min.", mails[3])
        self.assertIn("Ende erkannt am 01.01.1970 um 02:51 Uhr", mails[3])

    def test_long_scrub_and_unmapped_volume(self):
        self.snapshot(sync="check")
        self.poll(mapped=False)
        self.snapshot()
        self.poll(mapped=False, now=10000 + 137 * 60)
        start, end = self.emails()
        self.assertIn("Betroffen: md0", start)
        self.assertIn("Laufzeit ca. 2 Std. 17 Min.", end)

    def test_existing_scrub_state_has_no_invented_duration(self):
        (self.root / "scrubs").write_text("md0")
        self.snapshot(sync="check")
        self.poll()
        self.snapshot()
        self.poll()
        (end,) = self.emails()
        self.assertIn("Datenorganisation beendet", end)
        self.assertNotIn("Laufzeit", end)


if __name__ == "__main__":
    unittest.main()
