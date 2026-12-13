import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch
from masi.scheduling import Schedule,TEHRAN,Conflict

class LeadTests(unittest.TestCase):
    def test_midnight_and_24_hours(self):
        with TemporaryDirectory() as d:
            s=Schedule(Path(d)/'db')
            t=datetime(2030,1,2,0,30,tzinfo=TEHRAN)
            s.set_window(t,t+timedelta(hours=2),True)
            before=datetime(2030,1,1,23,59,tzinfo=TEHRAN).astimezone(ZoneInfo('Asia/Shanghai'))
            after=before+timedelta(minutes=1)
            with patch.dict('os.environ',{'MASI_BOOKING_LEAD':'tomorrow'}):
                self.assertEqual(s.state(t,25,now=before),'free')
                self.assertEqual(s.state(t,25,now=after),'lead')
                with self.assertRaises(Conflict): s.reserve('a','1',t,25,now=after)
                pk=s.reserve('a','1',t,25,now=before)
                self.assertEqual(s.reserve('a','1',t,25,now=after),pk)
                with self.assertRaises(Conflict): s.reserve('a','2',t+timedelta(hours=1),25,move_id=pk,now=after)
                self.assertEqual(s.mine('a')[0]['cancelled'],0)
            with patch.dict('os.environ',{'MASI_BOOKING_LEAD':'24h'}):
                self.assertEqual(s.state(t+timedelta(hours=1),25,now=before),'lead')
