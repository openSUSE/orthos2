from django.test import TransactionTestCase
from django_test_migrations.migrator import Migrator

OLD_MIGRATION = ("data", "0069_serverconfig_mail_notify_statuschange")
NEW_MIGRATION = ("data", "0070_machine_virtualization_role")


class TestDirectMigration0070(TransactionTestCase):
    """
    This test case checks the migration from 0069 to 0070.
    """

    def test_migration_0070_existing_machines_get_none(self) -> None:
        """A machine that existed before the migration must get the role none."""
        # Arrange
        migrator = Migrator(database="default")
        old_state = migrator.apply_initial_migration(OLD_MIGRATION)
        Machine = old_state.apps.get_model("data", "Machine")
        Domain = old_state.apps.get_model("data", "Domain")
        Enclosure = old_state.apps.get_model("data", "Enclosure")
        System = old_state.apps.get_model("data", "System")
        Architecture = old_state.apps.get_model("data", "Architecture")
        domain = Domain.objects.create(
            name="orthos2.test",
            ip_v4="192.0.2.0",
            ip_v6="2001:db8::0",
            dynamic_range_v4_start="192.0.2.200",
            dynamic_range_v4_end="192.0.2.250",
            dynamic_range_v6_start="2001:db8::200",
            dynamic_range_v6_end="2001:db8::250",
        )
        Machine.objects.create(
            fqdn="old.orthos2.test",
            architecture=Architecture.objects.get(name="x86_64"),
            enclosure=Enclosure.objects.create(name="old"),
            system=System.objects.create(name="Bare Metal"),
            fqdn_domain=domain,
        )

        # Act
        new_state = migrator.apply_tested_migration(NEW_MIGRATION)

        # Assert
        MachineNew = new_state.apps.get_model("data", "Machine")
        machine = MachineNew.objects.get(fqdn="old.orthos2.test")
        self.assertEqual(machine.virtualization_role, "none")

        # Cleanup
        migrator.reset()
