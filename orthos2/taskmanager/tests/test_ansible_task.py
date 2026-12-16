import datetime as datetime_module
import json
import logging
import os
from datetime import datetime
from typing import Any, List, Tuple
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from orthos2.data.models import AnsibleScanResult, Domain, Machine, ServerConfig
from orthos2.taskmanager.models import SingleTask
from orthos2.taskmanager.tasks.ansible import Ansible

WHICH = "orthos2.taskmanager.tasks.ansible.shutil.which"
EXECUTE = "orthos2.taskmanager.tasks.ansible.execute"


@override_settings(DEBUG=False)
class AnsibleTaskTest(TestCase):
    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def setUp(self) -> None:
        """Set up ServerConfig and Domain for tests."""
        # Re-enable logging in case other tests disabled it
        logging.disable(logging.NOTSET)

        ServerConfig.objects.update_or_create(
            key="domain.validendings", defaults={"value": "orthos2.test"}
        )
        domain = Domain.objects.get(name="orthos2.test")
        domain.save()

        which_patcher = mock.patch(WHICH, return_value="/opt/bin/ansible-playbook")
        which_patcher.start()
        self.addCleanup(which_patcher.stop)

    def test_ansible_task_initialization(self) -> None:
        """Should initialize task with machine list."""
        # Arrange
        machines = ["machine1.test", "machine2.test"]

        # Act
        task = Ansible(machines)

        # Assert
        assert task.machines == machines

    @mock.patch(EXECUTE)
    def test_execute_calls_ansible_playbook(
        self, mocked_execute: mock.MagicMock
    ) -> None:
        """Should execute ansible-playbook with correct command."""
        # Arrange
        mocked_execute.return_value = ("", "", 0)

        task = Ansible(["testsys.orthos2.test"])

        # Act
        task.execute()

        # Assert
        mocked_execute.assert_called_once()
        command = mocked_execute.call_args[0][0]
        assert "/opt/bin/ansible-playbook " in command
        assert "-i /usr/lib/orthos2/ansible/orthos_dynamic.yml" in command
        assert "/usr/lib/orthos2/ansible/site.yml" in command

    @mock.patch("orthos2.taskmanager.tasks.ansible.timezone.now")
    @mock.patch("orthos2.taskmanager.tasks.ansible.execute")
    def test_execute_logs_missing_machines(
        self, mocked_execute: mock.MagicMock, mocked_now: mock.MagicMock
    ) -> None:
        """Should log warning for machines without scan results."""
        # Arrange
        # Use a far-future timestamp to avoid conflicts with other test data
        scan_start = datetime(
            2099, 12, 31, 23, 59, 59, tzinfo=datetime_module.timezone.utc
        )
        mocked_now.return_value = scan_start
        mocked_execute.return_value = ("", "", 0)

        # Create task with 3 machines
        machines = [
            "testsys.orthos2.test",
            "cobbler.orthos2.test",
            "missing.orthos2.test",
        ]

        # Create scan results for only 2 machines (with the far-future timestamp)
        machine1 = Machine.objects.get(fqdn="testsys.orthos2.test")
        machine2 = Machine.objects.get(fqdn="cobbler.orthos2.test")

        AnsibleScanResult.objects.create(
            machine=machine1,
            facts_raw={},
            ansible_version="2.9.27",
            run_date=scan_start,
        )
        AnsibleScanResult.objects.create(
            machine=machine2,
            facts_raw={},
            ansible_version="2.9.27",
            run_date=scan_start,
        )

        # Act
        # Execute - should log warning about missing.orthos2.test
        with self.assertLogs("tasks", level="WARN") as cm:
            task = Ansible(machines)
            task.execute()

        # Assert
        # Check warning was logged
        log_output = " ".join(cm.output)
        assert (
            "No scan results found in database for machines: missing.orthos2.test"
            in log_output
        )

    @mock.patch("orthos2.taskmanager.tasks.ansible.execute")
    def test_execute_raises_on_ansible_failure(
        self, mocked_execute: mock.MagicMock
    ) -> None:
        """Should raise RuntimeError when ansible-playbook fails."""
        # Arrange
        mocked_execute.return_value = ("", "Ansible error occurred", 1)

        task = Ansible(["testsys.orthos2.test"])

        # Act & Assert
        with self.assertRaises(RuntimeError) as context:
            task.execute()

        assert "Ansible playbook failed" in str(context.exception)
        assert "Ansible error occurred" in str(context.exception)

    @mock.patch(EXECUTE)
    def test_missing_ansible_playbook_message(
        self, mocked_execute: mock.MagicMock
    ) -> None:
        """Should fail early without a subprocess when the binary is missing."""
        with mock.patch(WHICH, return_value=None):
            with self.assertRaises(RuntimeError) as context:
                Ansible(["testsys.orthos2.test"]).execute()

        assert "ansible-playbook is not installed (not found in PATH)" in str(
            context.exception
        )
        mocked_execute.assert_not_called()

    @mock.patch(EXECUTE)
    def test_rc4_is_warning_with_hosts(self, mocked_execute: mock.MagicMock) -> None:
        """Partial results (rc 2, 4, 6) are warnings and keep the scan result."""
        for returncode in (2, 4, 6):
            with self.subTest(returncode=returncode):
                mocked_execute.return_value = ("", "host x unreachable", returncode)
                machines = ["b.orthos2.test", "a.orthos2.test"]

                with self.assertLogs("tasks", level="WARNING") as cm:
                    result = Ansible(machines).execute()

                assert len(cm.output) == 1
                log_output = " ".join(cm.output)
                assert str(returncode) in log_output
                assert "host x unreachable" in log_output
                assert "a.orthos2.test, b.orthos2.test" in log_output
                assert result["returncode"] == returncode
                assert result["missing"] == ["a.orthos2.test", "b.orthos2.test"]
                assert result["scanned"] == []

    @mock.patch(EXECUTE)
    def test_other_returncodes_still_fail(self, mocked_execute: mock.MagicMock) -> None:
        """Every return code other than 0, 2, 4, 6 raises."""
        for returncode in (1, 5, 99, 250):
            with self.subTest(returncode=returncode):
                mocked_execute.return_value = ("", "boom", returncode)

                with self.assertRaises(RuntimeError) as context:
                    Ansible(["testsys.orthos2.test"]).execute()

                assert str(returncode) in str(context.exception)
                assert "boom" in str(context.exception)

    @mock.patch(EXECUTE)
    def test_returncode_127_reports_command_not_found(
        self, mocked_execute: mock.MagicMock
    ) -> None:
        """Return code 127 from the shell is reported as command not found."""
        mocked_execute.return_value = ("", "sh: not found", 127)

        with self.assertRaises(RuntimeError) as context:
            Ansible(["testsys.orthos2.test"]).execute()

        assert "command not found" in str(context.exception)

    @mock.patch(EXECUTE)
    def test_env_per_subprocess_not_os_environ(
        self, mocked_execute: mock.MagicMock
    ) -> None:
        """The task hash is passed per subprocess, os.environ stays untouched."""
        seen: List[bool] = []

        def fake_execute(*args: Any, **kwargs: Any) -> Tuple[str, str, int]:
            seen.append("ORTHOS_SCAN_TASK_HASH" in os.environ)
            return ("", "", 0)

        mocked_execute.side_effect = fake_execute
        task = Ansible(["testsys.orthos2.test"])

        task.execute()

        assert seen == [False]
        assert "ORTHOS_SCAN_TASK_HASH" not in os.environ
        env = mocked_execute.call_args.kwargs["env"]
        assert list(env) == ["ORTHOS_SCAN_TASK_HASH"]
        expected_hash = SingleTask(
            name="Ansible",
            module="orthos2.taskmanager.tasks.ansible",
            arguments=json.dumps([[["testsys.orthos2.test"]], {}]),
        ).generate_hash()
        assert env["ORTHOS_SCAN_TASK_HASH"] == expected_hash

    @mock.patch(EXECUTE)
    def test_empty_machine_list_skips(self, mocked_execute: mock.MagicMock) -> None:
        """An empty machine list does not start ansible-playbook."""
        result = Ansible([]).execute()

        mocked_execute.assert_not_called()
        assert result == {"scanned": [], "missing": [], "returncode": None}

    @mock.patch(EXECUTE)
    def test_results_of_other_machines_are_ignored(
        self, mocked_execute: mock.MagicMock
    ) -> None:
        """Results written by parallel tasks for other machines do not count."""
        mocked_execute.return_value = ("", "", 0)
        other = Machine.objects.get(fqdn="cobbler.orthos2.test")
        AnsibleScanResult.objects.create(
            machine=other,
            facts_raw={},
            ansible_version="2.9.27",
            run_date=timezone.now() + datetime_module.timedelta(days=1),
        )

        result = Ansible(["testsys.orthos2.test"]).execute()

        assert result["scanned"] == []
        assert result["missing"] == ["testsys.orthos2.test"]
