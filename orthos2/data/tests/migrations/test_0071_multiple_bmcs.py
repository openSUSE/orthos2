from django.test import TransactionTestCase
from django_test_migrations.migrator import Migrator


class TestDirectMigration0071(TransactionTestCase):
    """
    This test case checks the migration from 0070 to 0071.
    """

    def test_migration_0071_marks_existing_bmcs_primary(self) -> None:
        """
        Test that the BMC every machine had so far becomes its primary BMC.

        Afterwards a machine can get a second, non-primary BMC.
        """
        # Arrange
        migrator = Migrator(database="default")
        old_state = migrator.apply_initial_migration(
            ("data", "0070_machine_virtualization_role")
        )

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
        enclosure = Enclosure.objects.create(name="machine-0071")
        system = System.objects.create(name="BareMetal-0071", allowBMC=True)
        fence_agent = RemotePowerType.objects.create(name="ipmi_0071", device="bmc")
        machines = [
            Machine.objects.create(
                fqdn=f"machine{idx}.orthos2.test",
                fqdn_domain=domain,
                enclosure=enclosure,
                architecture=architecture,
                system=system,
            )
            for idx in range(2)
        ]
        bmcs = [
            BMC.objects.create(
                fqdn=f"machine{idx}-sp.orthos2.test",
                mac=f"AA:BB:CC:DD:EE:0{idx}",
                machine=machine,
                fence_agent=fence_agent,
            )
            for idx, machine in enumerate(machines)
        ]

        # Act
        new_state = migrator.apply_tested_migration(("data", "0071_multiple_bmcs"))

        # Assert
        BMCNew = new_state.apps.get_model("data", "BMC")
        for bmc in bmcs:
            self.assertTrue(BMCNew.objects.get(pk=bmc.pk).primary)
        second = BMCNew.objects.create(
            fqdn="machine0-sp2.orthos2.test",
            mac="AA:BB:CC:DD:EE:10",
            machine_id=machines[0].pk,
            fence_agent_id=fence_agent.pk,
        )
        self.assertFalse(second.primary)
        self.assertEqual(BMCNew.objects.filter(machine_id=machines[0].pk).count(), 2)

        # Cleanup
        migrator.reset()
