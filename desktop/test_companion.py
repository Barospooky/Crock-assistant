import datetime as dt
import unittest
from companion import make_sample

class SampleTests(unittest.TestCase):
    def test_only_allowed_fields(self):
        start=dt.datetime(2026,12,4,tzinfo=dt.timezone.utc)
        sample=make_sample('editor.exe',False,start,start+dt.timedelta(seconds=15))
        self.assertEqual(set(sample),{'id','appName','idle','startedAt','endedAt'})
        self.assertTrue(sample['startedAt'].endswith('Z'))

    def test_sleep_and_clock_changes_are_discarded(self):
        start=dt.datetime.now(dt.timezone.utc)
        self.assertIsNone(make_sample('editor',False,start,start+dt.timedelta(hours=1)))
        self.assertIsNone(make_sample('editor',False,start,start-dt.timedelta(seconds=1)))

if __name__=='__main__':unittest.main()
