"""Tests for the reservation part of the generated message of the day."""

import datetime
import io
from typing import Optional
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from orthos2.data.models import Machine, ServerConfig
from orthos2.taskmanager.tasks.machinetasks import RegenerateMOTD

MODULE = "orthos2.taskmanager.tasks.machinetasks"


class _KeepOpenStringIO(io.StringIO):
    def close(self) -> None:
        """Keep the buffer readable after the task closed the file."""


class RegenerateMOTDReservationTest(TestCase):
    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def setUp(self) -> None:
        ServerConfig.objects.update_or_create(
            key="orthos.debug.motd.write", defaults={"value": "bool:true"}
        )
        self.user = User.objects.create_user("motd", password="x")
        self.machine = Machine.objects.get(pk=2)

    def _motd(
        self,
        until: Optional[datetime.datetime],
        permanently: bool = False,
    ) -> str:
        Machine.objects.filter(pk=self.machine.pk).update(
            reserved_by=self.user,
            reserved_until=until,
            reserved_permanently=permanently,
            reserved_reason="testing",
        )
        motd = _KeepOpenStringIO()
        conn = MagicMock()
        conn.get_file.return_value = motd
        conn.execute_script_remote.return_value = ("", "", 0)
        with (
            patch(f"{MODULE}.SSH", return_value=conn),
            patch.object(
                Machine, "get_support_contact", return_value="support@orthos2.test"
            ),
        ):
            RegenerateMOTD(self.machine.fqdn).execute()
        return motd.getvalue()

    def test_end_time_is_shown_in_local_time(self) -> None:
        # Winter date, so Berlin is CET (UTC+1) and the stored UTC value differs from the local one.
        until = timezone.make_aware(datetime.datetime(2030, 12, 17, 14, 0, 0))
        motd = self._motd(until)
        self.assertIn(f"RESERVED by {self.user} until 2030-12-17 14:00.", motd)
        self.assertNotIn("+00:00", motd)

    def test_permanent_reservation(self) -> None:
        motd = self._motd(None, permanently=True)
        self.assertIn("(infinite)", motd)

    def test_reservation_without_end_does_not_break_the_task(self) -> None:
        motd = self._motd(None)
        self.assertIn("(infinite)", motd)
