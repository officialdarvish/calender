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

    def test_browser_token_rotation_verifies_only_root_authorized_chat_never_sends(self):
        import os
        from types import SimpleNamespace
        from masi import backup_credentials as bc
        private=self.root/bc.PRIVATE_NAME
        bc.publish_key(private,self.root)
        prior={"token":"123456:legacy_synthetic_token_only","chat":123,"fingerprint":"offline","confirmed_at":"fixture"}
        fake="123456:replacement_fixture_token_only"
        journal={"jobs":[],"daily":True}
        with patch.object(bc,"REPORT_ROOT",self.root), patch.object(bc,"ROOT_UID",os.getuid()), \
                patch.object(c,"REPORT_ROOT",self.root), patch.object(w,"credential_key",return_value=private), \
                patch.object(w.o,"private_file",side_effect=lambda p:p), patch.object(w,"save") as save, \
                patch.object(w,"Telegram") as telegram, patch.object(w.o,"app_run") as app:
            def fixture(chat):
                sealed,_=bc.seal(fake,chat)
                app.side_effect=[SimpleNamespace(stdout=json.dumps(sealed)),SimpleNamespace(stdout="")]
            fixture(456)
            self.assertEqual(w.apply_panel_credentials(journal,prior),prior)
            self.assertEqual(journal["credential_result"],"failed")
            telegram.assert_not_called()
            save.assert_not_called()
            fixture(123)
            rotated=w.apply_panel_credentials(journal,prior)
            self.assertEqual(rotated,{**prior,"token":fake})
            telegram.assert_called_once_with(fake,123)
            telegram.return_value.check_private.assert_called_once()
            telegram.return_value.message.assert_not_called()
            telegram.return_value.send.assert_not_called()
            self.assertTrue(journal["daily"])
            self.assertEqual(journal["credential_result"],"saved")
            save.assert_called_once_with(w.settings_path(),rotated)

    def test_initial_cli_enrollment_and_worker_activation_never_send_or_start_daily(self):
        import os
        from contextlib import nullcontext,redirect_stdout
        from io import StringIO
        from types import SimpleNamespace
        from masi import backup_credentials as bc
        public=self.root/"offline-recovery.pub";public.write_text("fixture only")
        report_root=self.root/"report";report_root.mkdir()
        private=self.root/bc.PRIVATE_NAME
        flags=["backup-config","--browser","--chat-id","123","--recipient-key",str(public),"--fingerprint","A"*40]
        with patch.object(w.d,"CONF",self.root), patch.object(c,"REPORT_ROOT",report_root), \
                patch.object(bc,"REPORT_ROOT",report_root), patch.object(bc,"ROOT_UID",os.getuid()), \
                patch.object(w.o,"root"), patch.object(w.o,"lock",side_effect=nullcontext), \
                patch.object(w.o,"load_state",return_value={"phase":"active"}), patch.object(w.o,"private_file",side_effect=lambda p:p), \
                patch.object(w,"verified_recovery_key",return_value=public) as key_check, \
                patch.object(w,"safe_report_root"), patch.object(w,"install_timer") as timer, \
                patch.object(w,"Telegram") as telegram, patch.object(w,"requests") as requests, \
                patch.object(w.o,"app_run") as app, redirect_stdout(StringIO()):
            self.assertEqual(w.o.main(flags),0)
            key_check.assert_called_once()
            timer.assert_called_once()
            telegram.assert_not_called()
            self.assertEqual(w.read_json(w.enrollment_path()),{"chat":123,"fingerprint":"A"*40})
            self.assertTrue(private.is_file())
            self.assertFalse(w.settings_path().exists())
            app.return_value=SimpleNamespace(stdout="null")
            w.tick()
            self.assertFalse(w.settings_path().exists())
            telegram.assert_not_called()
            token="123456:initial_synthetic_fixture_only"
            wrong,_=bc.seal(token,124)
            app.side_effect=[SimpleNamespace(stdout=json.dumps(wrong)),SimpleNamespace(stdout="")]
            w.tick()
            self.assertFalse(w.settings_path().exists())
            telegram.assert_not_called()
            sealed,_=bc.seal(token,123)
            app.side_effect=[SimpleNamespace(stdout=json.dumps(sealed)),SimpleNamespace(stdout="")]
            w.tick()
            self.assertEqual(w.read_json(w.settings_path())["token"],token)
            self.assertFalse(w.enrollment_path().exists())
            telegram.return_value.check_private.assert_called_once()
            telegram.return_value.message.assert_not_called()
            telegram.return_value.send.assert_not_called()
            requests.assert_not_called()
            self.assertFalse(w.persist.call_args.args[0]["daily"])
