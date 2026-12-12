"""Offline safety checks; every cloud/SSH action is stubbed or forbidden."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch


MODULE_PATH = Path(__file__).with_name("run_guidance_evaluation.py")
SPEC = importlib.util.spec_from_file_location("guidance_evaluation_runner", MODULE_PATH)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class RunnerSafetyTests(unittest.TestCase):
    def test_default_plan_is_offline_and_requires_explicit_execution_flag(self):
        with patch.object(runner.subprocess, "run", side_effect=AssertionError("No subprocess in offline plan")), patch.object(runner, "Runner", side_effect=AssertionError("No execution in offline plan")):
            for arguments in ([], ["--plan"]):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(runner.main(arguments), 0)
                plan = json.loads(output.getvalue())
                self.assertFalse(plan["execution_requested"])
                self.assertEqual(plan["package_files"], list(runner.PACKAGE_FILES))

    def test_package_contains_only_allowlisted_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            app_root = Path(temporary)
            for name in runner.PACKAGE_FILES:
                path = app_root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"synthetic_only": True, "cases": [{}] * 8}) if name.endswith("evaluation_cases.json") else "# synthetic test source\n")
            (app_root / ".env").write_text("DO_NOT_PACKAGE=synthetic-secret\n")
            database = app_root / "data/runtime/cloud.db"
            database.parent.mkdir(parents=True)
            database.write_bytes(b"DO_NOT_PACKAGE_USER_DATABASE")
            payload, manifest = runner.build_package(app_root)
            with tarfile.open(fileobj=io.BytesIO(payload)) as archive:
                self.assertEqual(archive.getnames(), list(runner.PACKAGE_FILES))
            self.assertNotIn(b"synthetic-secret", payload)
            self.assertNotIn(b"DO_NOT_PACKAGE_USER_DATABASE", payload)
            self.assertEqual(len(manifest), 6)
            (app_root / "app/settings.py").unlink()
            (app_root / "app/settings.py").symlink_to(app_root / ".env")
            with self.assertRaises(runner.EvaluationRunError):
                runner.build_package(app_root)

    def test_instance_and_disk_scope_refuse_replacement_resources(self):
        recorded = {"BlockDeviceMappings": [{"Ebs": {"VolumeId": "vol-test-original"}}], "SecurityGroups": [{"GroupId": "sg-test-original"}]}
        current = {
            "InstanceId": runner.INSTANCE_ID, "InstanceType": runner.INSTANCE_TYPE,
            "Tags": [{"Key": "Project", "Value": "CloudFinal"}],
            "MetadataOptions": {"HttpTokens": "required"}, **recorded,
        }
        self.assertEqual(runner.validate_instance(current, recorded), "vol-test-original")
        for changed in (
            {**current, "InstanceType": "larger-instance"},
            {**current, "BlockDeviceMappings": [{"Ebs": {"VolumeId": "vol-replacement"}}]},
            {**current, "IamInstanceProfile": {"Arn": "test-role"}},
        ):
            with self.assertRaises(runner.EvaluationRunError):
                runner.validate_instance(changed, recorded)
        volume = {"Size": 60, "VolumeType": "gp3", "Encrypted": True, "Attachments": [{"InstanceId": runner.INSTANCE_ID}]}
        runner.validate_volume(volume)
        for changed in ({**volume, "Encrypted": False}, {**volume, "Size": 120}, {**volume, "Attachments": []}):
            with self.assertRaises(runner.EvaluationRunError):
                runner.validate_volume(changed)

    def test_ingress_accepts_only_operator_ssh32(self):
        rule = {"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": [{"CidrIp": "203.0.113.4/32"}]}
        runner.validate_ingress([{"IpPermissions": [rule]}])
        for changed in (
            {**rule, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]},
            {**rule, "FromPort": 8000, "ToPort": 8000},
            {**rule, "Ipv6Ranges": [{"CidrIpv6": "::/0"}]},
        ):
            with self.assertRaises(runner.EvaluationRunError):
                runner.validate_ingress([{"IpPermissions": [changed]}])

    def test_uncertain_start_failure_still_stops_and_verifies(self):
        class UncertainStart(runner.Runner):
            def prepare(self):
                pass

            def aws(self, *arguments, **kwargs):
                self.asserted_start = arguments[:2] == ("ec2", "start-instances")
                raise runner.EvaluationRunError("AWS operation timed out")

            def stop_and_verify(self):
                self.cleanup_called = True
                self.stop_verified = True
                self.journal["stop_verified"] = True

        with tempfile.TemporaryDirectory() as temporary, contextlib.redirect_stdout(io.StringIO()):
            subject = UncertainStart(Path(temporary))
            self.assertEqual(subject.run(), 2)
            self.assertTrue(subject.asserted_start)
            self.assertTrue(subject.cleanup_called)
            self.assertTrue(subject.stop_verified)

    def test_interruption_during_work_still_stops(self):
        class Interrupted(runner.Runner):
            def prepare(self):
                pass

            def start_and_connect(self):
                self.cleanup_required = True

            def verify_and_start_cached_model(self):
                raise KeyboardInterrupt

            def stop_and_verify(self):
                self.stop_verified = True
                self.journal["stop_verified"] = True

        with tempfile.TemporaryDirectory() as temporary, contextlib.redirect_stdout(io.StringIO()):
            subject = Interrupted(Path(temporary))
            self.assertEqual(subject.run(), 130)
            self.assertTrue(subject.stop_verified)

    def test_already_running_host_is_never_started_or_stopped(self):
        class ExistingWork(runner.Runner):
            def aws(self, *arguments, **kwargs):
                if arguments[:2] == ("sts", "get-caller-identity"):
                    return {"Account": "test-account", "Arn": "test-arn"}
                if arguments[:2] == ("ec2", "describe-instances"):
                    return {"Reservations": [{"Instances": [{"State": {"Name": "running"}}]}]}
                raise AssertionError("No mutation is allowed for an already-running host")

            def stop_and_verify(self):
                raise AssertionError("Existing user work must not be stopped")

        with tempfile.TemporaryDirectory() as temporary, contextlib.redirect_stdout(io.StringIO()):
            root = Path(temporary)
            (root / ".local/trial").mkdir(parents=True)
            (root / ".local/trial/connection.json").write_text(json.dumps({"InstanceId": runner.INSTANCE_ID, "PublicIpAddress": "203.0.113.4"}))
            (root / ".local/preflight").mkdir()
            (root / ".local/preflight/account.json").write_text(json.dumps({"identity": {"account": "test-account", "arn": "test-arn", "matches_expected_identity": True}}))
            ssh_dir = root / ".local/ssh"
            ssh_dir.mkdir()
            key = ssh_dir / "cloud-final-session1"
            key.write_text("synthetic test key, never used")
            key.chmod(0o600)
            (ssh_dir / "known_hosts").write_text("synthetic trusted key, never used")
            with patch.object(runner.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"synthetic key match", b"")):
                subject = ExistingWork(root)
                self.assertEqual(subject.run(), 2)
            self.assertFalse(subject.cleanup_required)

    def test_accuracy_failure_report_is_retrieved_unchanged(self):
        raw = b'{"execution_backend":"real_private_service","model":"test-model","declared_model_revision":"test-revision","status":"completed","all_cases_passed":false}\n'

        class FailedAccuracy(runner.Runner):
            def checked_ssh(self, *args, **kwargs):
                return b""

            def ssh(self, command, **kwargs):
                return subprocess.CompletedProcess([], 0, raw, b"") if " cat " in command else subprocess.CompletedProcess([], 1, b"CLI reported failed checks", b"")

        with tempfile.TemporaryDirectory() as temporary:
            subject = FailedAccuracy(Path(temporary))
            subject.pins = {"model": "test-model", "model_revision": "test-revision", "image_digest": "test-image"}
            subject.package = b"synthetic archive fixture"
            self.assertEqual(subject.upload_and_evaluate(), 1)
            self.assertEqual((subject.directory / "result.json").read_bytes(), raw)
            self.assertFalse(subject.journal["evaluation_all_cases_passed"])
            self.assertEqual(subject.journal["evaluation_cli_exit_code"], 1)

    def test_failed_stop_verification_never_reports_clean_shutdown(self):
        class UnverifiedStop(runner.Runner):
            def prepare(self):
                pass

            def start_and_connect(self):
                self.cleanup_required = True
                raise runner.EvaluationRunError("Synthetic start failure")

            def stop_and_verify(self):
                raise runner.EvaluationRunError("Synthetic AWS outage")

        with tempfile.TemporaryDirectory() as temporary, contextlib.redirect_stdout(io.StringIO()):
            subject = UnverifiedStop(Path(temporary))
            self.assertEqual(subject.run(), 3)
            self.assertFalse(subject.stop_verified)
            self.assertEqual(subject.journal["status"], "stop_unverified")


if __name__ == "__main__":
    unittest.main()
