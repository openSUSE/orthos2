from django.db import IntegrityError, transaction
from django.test import TransactionTestCase
from django_test_migrations.migrator import Migrator


class TestDirectMigration0072(TransactionTestCase):
    """
    This test case checks the migration from 0071 to 0072.
    """

    def test_migration_0072_keeps_machine_owner_and_adds_owner_constraint(self) -> None:
        """
        Test that existing BMCs keep their machine and have no enclosure.

        The new constraints reject BMCs without exactly one owner.
        """
        # Arrange
        migrator = Migrator(database="default")
        old_state = migrator.apply_initial_migration(("data", "0071_multiple_bmcs"))

        Domain = old_state.apps.get_model("data", "Domain")
        Architecture = old_state.apps.get_model("data", "Architecture")
        System = old_state.apps.get_model("data", "System")
        Machine = old_state.apps.get_model("data", "Machine")
        RemotePowerType = old_state.apps.get_model("data", "RemotePowerType")
        BMC = old_state.apps.get_model("data", "BMC")
        Enclosure = old_state.apps.get_model("data", "Enclosure")

        domain = Domain.objects.create(
            name="orthos2.test",
            ip_v4="192.168.1.0",
            ip_v6="2001:db8::",
            dynamic_range_v4_start="192.168.1.200",
            dynamic_range_v4_end="192.168.1.250",
            dynamic_range_v6_start="2001:db8::200",
            dynamic_range_v6_end="2001:db8::250",
        )
        architecture, _ = Architecture.objects.get_or_create(name="x86_64")
        enclosure = Enclosure.objects.create(name="machine-0072")
        system = System.objects.create(name="BareMetal-0072", allowBMC=True)
        fence_agent = RemotePowerType.objects.create(name="ipmi_0072", device="bmc")
        machine = Machine.objects.create(
            fqdn="machine0.orthos2.test",
            fqdn_domain=domain,
            enclosure=enclosure,
            architecture=architecture,
            system=system,
        )
        bmc = BMC.objects.create(
            fqdn="machine0-sp.orthos2.test",
            mac="AA:BB:CC:DD:EE:00",
            machine=machine,
            fence_agent=fence_agent,
            primary=True,
        )

        # Act
        new_state = migrator.apply_tested_migration(
            ("data", "0072_bmc_enclosure_owner")
        )

        # Assert
        BMCNew = new_state.apps.get_model("data", "BMC")
        EnclosureNew = new_state.apps.get_model("data", "Enclosure")
        migrated = BMCNew.objects.get(pk=bmc.pk)
        self.assertEqual(migrated.machine_id, machine.pk)
        self.assertIsNone(migrated.enclosure_id)
        enclosure_bmc = BMCNew.objects.create(
            fqdn="frame-fsp.orthos2.test",
            mac="AA:BB:CC:DD:EE:01",
            enclosure=EnclosureNew.objects.get(pk=enclosure.pk),
            fence_agent_id=fence_agent.pk,
            primary=True,
        )
        self.assertIsNone(enclosure_bmc.machine_id)
        with self.assertRaises(IntegrityError), transaction.atomic():
            BMCNew.objects.create(
                fqdn="ownerless.orthos2.test",
                mac="AA:BB:CC:DD:EE:02",
                fence_agent_id=fence_agent.pk,
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            BMCNew.objects.create(
                fqdn="second-primary.orthos2.test",
                mac="AA:BB:CC:DD:EE:03",
                enclosure_id=enclosure.pk,
                fence_agent_id=fence_agent.pk,
                primary=True,
            )

        # Cleanup
        migrator.reset()
