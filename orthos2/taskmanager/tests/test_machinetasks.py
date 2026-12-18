"""Tests for MachineCheck.status() sourcing IPv4/IPv6/SSH from Prometheus."""

import datetime
import json
from typing import Dict
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from orthos2.data.models import ServerConfig
from orthos2.data.models.machine import Machine
from orthos2.taskmanager.models import SingleTask
from orthos2.taskmanager.tasks.machinetasks import MachineCheck


class MachineCheckStatusTest(TestCase):
    """`Machine.objects.get(pk=2)` (fqdn `testsys.orthos2.test`) has a BMC
    (`testsys-sp.orthos2.test`) and `check_connectivity=ALL` in the shared fixture."""

    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
    ]

    def setUp(self) -> None:
        cache.clear()
        ServerConfig.objects.update_or_create(
            key="domain.validendings", defaults={"value": "orthos2.test"}
        )
        self.machine = Machine.objects.get(pk=2)
        # The fixture's "BareMetal" System doesn't allow BMCs by default, which would make
        # the re-save() at the end of status() reject this already-BMC-attached machine.
        self.machine.system.allowBMC = True
        self.machine.system.save()
        self.task = MachineCheck(fqdn=self.machine.fqdn, scan=MachineCheck.Scan.STATUS)
        self.task.machine = self.machine

    def tearDown(self) -> None:
        cache.clear()

    def test_status_sets_ipv4_and_ipv6_reachable_from_prometheus(self) -> None:
        with patch(
            "orthos2.taskmanager.tasks.machinetasks.Prometheus.get_instance"
        ) as get_instance:
            get_instance.return_value.probe_success_map.side_effect = lambda job: {
                "icmp-arch-ipv4": {self.machine.fqdn: True},
                "icmp-arch-ipv6": {self.machine.fqdn: False},
            }.get(job, {})
            with patch(
                "orthos2.taskmanager.tasks.machinetasks.login_test",
                return_value=True,
            ):
                self.task.status()

        self.machine.refresh_from_db()
        self.assertEqual(self.machine.status_ipv4, Machine.StatusIP.REACHABLE)
        self.assertEqual(self.machine.status_ipv6, Machine.StatusIP.UNREACHABLE)

    def test_status_sets_ssh_from_prometheus_and_still_runs_local_login_test(
        self,
    ) -> None:
        with patch(
            "orthos2.taskmanager.tasks.machinetasks.Prometheus.get_instance"
        ) as get_instance:
            get_instance.return_value.probe_success_map.side_effect = lambda job: {
                "icmp-arch-ipv4": {self.machine.fqdn: True},
                "icmp-arch-ipv6": {self.machine.fqdn: True},
                "ssh-arch": {self.machine.fqdn: True},
            }.get(job, {})
            with patch(
                "orthos2.taskmanager.tasks.machinetasks.login_test",
                return_value=True,
            ) as login_test_mock:
                self.task.status()

        self.machine.refresh_from_db()
        self.assertTrue(self.machine.status_ssh)
        self.assertTrue(self.machine.status_login)
        login_test_mock.assert_called_once_with(self.machine.fqdn)

    def test_status_does_not_attempt_login_when_ssh_unreachable(self) -> None:
        with patch(
            "orthos2.taskmanager.tasks.machinetasks.Prometheus.get_instance"
        ) as get_instance:
            get_instance.return_value.probe_success_map.side_effect = lambda job: {
                "icmp-arch-ipv4": {self.machine.fqdn: True},
                "icmp-arch-ipv6": {self.machine.fqdn: True},
                "ssh-arch": {self.machine.fqdn: False},
            }.get(job, {})
            with patch(
                "orthos2.taskmanager.tasks.machinetasks.login_test"
            ) as login_test_mock:
                self.task.status()

        self.machine.refresh_from_db()
        self.assertFalse(self.machine.status_ssh)
        self.assertFalse(self.machine.status_login)
        login_test_mock.assert_not_called()

    def test_status_sets_bmc_status_from_prometheus(self) -> None:
        bmc = self.machine.bmcs.get(primary=True)
        with patch(
            "orthos2.taskmanager.tasks.machinetasks.Prometheus.get_instance"
        ) as get_instance:
            get_instance.return_value.probe_success_map.side_effect = lambda job: {
                "icmp-arch-ipv4": {
                    self.machine.fqdn: True,
                    bmc.fqdn: True,
                },
                "icmp-arch-ipv6": {},
                "ssh-arch": {},
            }.get(job, {})
            with patch(
                "orthos2.taskmanager.tasks.machinetasks.login_test",
                return_value=False,
            ):
                self.task.status()

        bmc.refresh_from_db()
        self.assertEqual(bmc.status_ipv4, Machine.StatusIP.REACHABLE)
        self.assertEqual(bmc.status_ipv6, Machine.StatusIP.UNREACHABLE)

    def test_status_respects_connectivity_none(self) -> None:
        self.machine.check_connectivity = Machine.Connectivity.NONE
        self.machine.save()

        with patch(
            "orthos2.taskmanager.tasks.machinetasks.Prometheus.get_instance"
        ) as get_instance:
            self.task.status()
            get_instance.return_value.probe_success_map.assert_not_called()

        self.machine.refresh_from_db()
        self.assertEqual(self.machine.status_ipv4, Machine.StatusIP.UNREACHABLE)
        self.assertFalse(self.machine.status_ssh)
        self.assertFalse(self.machine.status_login)

    def test_status_caches_probe_success_map_per_job(self) -> None:
        """A second `MachineCheck.status()` call within the cache TTL must not
        re-query Prometheus for the same job."""
        other_machine = Machine.objects.get(pk=1)
        other_task = MachineCheck(
            fqdn=other_machine.fqdn, scan=MachineCheck.Scan.STATUS
        )
        other_task.machine = other_machine

        with patch(
            "orthos2.taskmanager.tasks.machinetasks.Prometheus.get_instance"
        ) as get_instance:
            # Both machines reachable on ipv4, so the ssh-arch job also gets queried
            # (gated on `status_ping`) - exercising all 3 jobs' caching in one go.
            get_instance.return_value.probe_success_map.side_effect = lambda job: (
                {self.machine.fqdn: True, other_machine.fqdn: True}
                if job == "icmp-arch-ipv4"
                else {}
            )
            with patch("orthos2.taskmanager.tasks.machinetasks.login_test"):
                self.task.status()
                other_task.status()

            # 3 jobs (ipv4/ipv6/ssh) queried once each, not once per machine.
            self.assertEqual(get_instance.return_value.probe_success_map.call_count, 3)


class MachineCheckStatusChangeNotificationTest(TestCase):
    """`MachineCheck.status()` queues a `SendMachineStatusChange` mail when a reserved machine
    goes down or comes up again."""

    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
    ]

    UP_STATUS = {
        "up": True,
        "ipv4": "reachable",
        "ipv6": "unreachable",
        "ssh": True,
        "login": True,
    }
    DOWN_STATUS = {
        "up": False,
        "ipv4": "unreachable",
        "ipv6": "unreachable",
        "ssh": False,
        "login": False,
    }

    def setUp(self) -> None:
        cache.clear()
        ServerConfig.objects.update_or_create(
            key="domain.validendings", defaults={"value": "orthos2.test"}
        )
        ServerConfig.objects.update_or_create(
            key="mail.notify.statuschange", defaults={"value": "bool:true"}
        )
        self.user = User.objects.create_user(
            username="reserver", email="reserver@orthos2.test", password="secret"
        )
        Machine.objects.filter(pk=2).update(
            reserved_by=self.user,
            last_check=timezone.now() - datetime.timedelta(days=1),
            status_ipv4=Machine.StatusIP.REACHABLE,
            status_ipv6=Machine.StatusIP.UNREACHABLE,
            status_ssh=True,
            status_login=True,
        )
        self.machine = Machine.objects.get(pk=2)
        # See MachineCheckStatusTest.setUp().
        self.machine.system.allowBMC = True
        self.machine.system.save()
        self.task = MachineCheck(fqdn=self.machine.fqdn, scan=MachineCheck.Scan.STATUS)
        self.task.machine = self.machine

    def tearDown(self) -> None:
        cache.clear()

    def _run_status(self, reachable: bool) -> None:
        probe_map: Dict[str, Dict[str, bool]] = (
            {
                "icmp-arch-ipv4": {self.machine.fqdn: True},
                "icmp-arch-ipv6": {},
                "ssh-arch": {self.machine.fqdn: True},
            }
            if reachable
            else {}
        )
        with patch(
            "orthos2.taskmanager.tasks.machinetasks.Prometheus.get_instance"
        ) as get_instance:
            get_instance.return_value.probe_success_map.side_effect = (
                lambda job: probe_map.get(job, {})
            )
            with patch(
                "orthos2.taskmanager.tasks.machinetasks.login_test",
                return_value=reachable,
            ):
                self.task.status()

    def _queued_mails(self) -> "list[SingleTask]":
        return list(SingleTask.objects.filter(name="SendMachineStatusChange"))

    def test_going_down_queues_mail(self) -> None:
        # Arrange & Act
        self._run_status(reachable=False)

        # Assert
        queued = self._queued_mails()
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0].module, "orthos2.taskmanager.tasks.notifications")
        args, kwargs = json.loads(queued[0].arguments)
        self.assertEqual(kwargs, {})
        fqdn, old, new, checked_at = args
        self.assertEqual(fqdn, self.machine.fqdn)
        self.assertEqual(old, self.UP_STATUS)
        self.assertEqual(new, self.DOWN_STATUS)
        self.assertIsNotNone(datetime.datetime.fromisoformat(checked_at))

    def test_coming_up_again_queues_mail(self) -> None:
        # Arrange
        self.machine.status_ipv4 = Machine.StatusIP.UNREACHABLE
        self.machine.status_ssh = False
        self.machine.status_login = False

        # Act
        self._run_status(reachable=True)

        # Assert
        queued = self._queued_mails()
        self.assertEqual(len(queued), 1)
        _fqdn, old, new, _checked_at = json.loads(queued[0].arguments)[0]
        self.assertEqual(old, self.DOWN_STATUS)
        self.assertEqual(new, self.UP_STATUS)

    def test_no_mail_without_transition(self) -> None:
        # Arrange & Act
        self._run_status(reachable=True)

        # Assert
        self.assertEqual(self._queued_mails(), [])

    def test_no_mail_for_unreserved_machine(self) -> None:
        # Arrange
        self.machine.reserved_by = None

        # Act
        self._run_status(reachable=False)

        # Assert
        self.assertEqual(self._queued_mails(), [])

    def test_no_mail_for_administrative_machine(self) -> None:
        # Arrange
        self.machine.administrative = True

        # Act
        self._run_status(reachable=False)

        # Assert
        self.assertEqual(self._queued_mails(), [])

    def test_no_mail_for_administrative_system(self) -> None:
        # Arrange
        self.machine.system.administrative = True
        self.machine.system.save()

        # Act
        self._run_status(reachable=False)

        # Assert
        self.assertEqual(self._queued_mails(), [])

    def test_no_mail_when_connectivity_check_is_disabled(self) -> None:
        # Arrange
        self.machine.check_connectivity = Machine.Connectivity.NONE

        # Act
        self._run_status(reachable=False)

        # Assert
        self.assertEqual(self._queued_mails(), [])

    def test_no_mail_when_switch_is_off(self) -> None:
        # Arrange
        ServerConfig.objects.filter(key="mail.notify.statuschange").update(
            value="bool:false"
        )

        # Act
        self._run_status(reachable=False)

        # Assert
        self.assertEqual(self._queued_mails(), [])

    def test_no_mail_on_first_check(self) -> None:
        # Arrange
        self.machine.last_check = Machine._meta.get_field("last_check").get_default()

        # Act
        self._run_status(reachable=False)

        # Assert
        self.assertEqual(self._queued_mails(), [])
