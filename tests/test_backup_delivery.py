import json,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from masi import backup as b,backup_worker as w,backup_control as c
from masi.backup_telegram import Telegram,TransportError

class DeliveryTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.patch=patch.object(w.d,"BACKUPS",self.root);self.patch.start();self.addCleanup(self.patch.stop)
        self.persist=patch.object(w,"persist");self.persist.start();self.addCleanup(self.persist.stop)
        directory=self.root/"fixture.parts";directory.mkdir()
        (directory/"part-0000.bin").write_bytes(b"encrypted fixture")
        (directory/"parts.json").write_text("{}")
        self.job={"id":"fixture","archive":"fixture.gpg","state":"queued","parts":[{"name":p.name,"sha256":b.digest(p),"bytes":p.stat().st_size,"state":"pending","attempts":0,"verify_attempts":0,"retry_at":0} for p in [directory/"part-0000.bin",directory/"parts.json"]]}
        self.j={"jobs":[self.job]}
        self.api=Mock()
        self.api.send.return_value="fixture-file-id"
    def test_sent_part_retries_only_download_and_completion_requires_manifest(self):
        w.deliver(self.j,self.job,self.api)
        self.assertEqual(self.job["parts"][0]["state"],"sent")
        self.api.verify.side_effect=TransportError("download_failed",True)
        w.deliver(self.j,self.job,self.api)
        self.assertEqual(self.job["parts"][0]["state"],"sent")
        self.job["parts"][0]["retry_at"]=0;self.api.verify.side_effect=None
        w.deliver(self.j,self.job,self.api)
        self.assertEqual(self.api.send.call_count,1)
        self.assertNotEqual(self.job["state"],"remote_verified")
        w.deliver(self.j,self.job,self.api);w.deliver(self.j,self.job,self.api)
        self.assertEqual(self.job["state"],"remote_verified")
        self.assertEqual(self.api.send.call_count,2)
    def test_ambiguous_upload_is_not_resent(self):
        self.api.send.side_effect=TransportError("timeout",False,True)
        w.deliver(self.j,self.job,self.api)
        self.assertEqual(self.job["state"],"needs_review")
        self.assertIsNone(w.active_job(self.j))
        self.assertEqual(self.api.send.call_count,1)
        self.assertTrue((self.root/"fixture.parts"/"part-0000.bin").is_file())
    def test_offline_preflight_retries_are_bounded(self):
        self.api.check_private.side_effect=TransportError("offline",True)
        for _ in range(3):
            self.job["parts"][0]["retry_at"]=0
            w.deliver(self.j,self.job,self.api)
        self.assertEqual(self.job["state"],"remote_failed")
        self.assertEqual(self.api.send.call_count,0)
        self.assertEqual(self.api.check_private.call_count,3)
    def test_interrupted_inflight_never_retries(self):
        self.job["parts"][0]["state"]="inflight"
        w.deliver(self.j,self.job,self.api)
        self.assertEqual(self.job["state"],"needs_review")
        self.api.send.assert_not_called()
    def test_private_chat_and_queue(self):
        api=Telegram("123456:synthetic_fixture_token_only",123)
        with patch.object(api,"call",return_value={"id":123,"type":"group"}):
            with self.assertRaises(TransportError):api.check_private()
        with patch.object(api,"call",return_value={"id":123,"type":"private"}):
            api.check_private()
        self.assertTrue(c.submit(self.root,"manual"))
        self.assertFalse(c.submit(self.root,"manual"))
        rows=c.pending(self.root)
        self.assertEqual(len(rows),1)
        c.ack(self.root,rows[0]["id"])
        self.assertEqual(c.pending(self.root),[])
        with self.assertRaises(ValueError):c.submit(self.root,"../../etc/passwd")
