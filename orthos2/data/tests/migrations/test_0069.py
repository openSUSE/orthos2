from django.test import TransactionTestCase
from django_test_migrations.migrator import Migrator

OLD_MIGRATION = ("data", "0068_reserved_next_server")
NEW_MIGRATION = ("data", "0069_serverconfig_mail_notify_statuschange")
KEY = "mail.notify.statuschange"


class TestDirectMigration0069(TransactionTestCase):
    """
    This test case checks the migration from 0068 to 0069.
    """

    def test_migration_0069_creates_disabled_switch(self) -> None:
        """The status-change mail switch must be created and disabled by default."""
        # Arrange
        migrator = Migrator(database="default")
        old_state = migrator.apply_initial_migration(OLD_MIGRATION)
        ServerConfig = old_state.apps.get_model("data", "ServerConfig")
        ServerConfig.objects.filter(key=KEY).delete()

        # Act
        new_state = migrator.apply_tested_migration(NEW_MIGRATION)

        # Assert
        ServerConfigNew = new_state.apps.get_model("data", "ServerConfig")
        self.assertEqual(ServerConfigNew.objects.get(key=KEY).value, "bool:false")

        # Cleanup
        migrator.reset()

    def test_migration_0069_keeps_existing_value(self) -> None:
        """An already configured switch must not be overwritten."""
        # Arrange
        migrator = Migrator(database="default")
        old_state = migrator.apply_initial_migration(OLD_MIGRATION)
        ServerConfig = old_state.apps.get_model("data", "ServerConfig")
        ServerConfig.objects.update_or_create(key=KEY, defaults={"value": "bool:true"})

        # Act
        new_state = migrator.apply_tested_migration(NEW_MIGRATION)

        # Assert
        ServerConfigNew = new_state.apps.get_model("data", "ServerConfig")
        self.assertEqual(ServerConfigNew.objects.get(key=KEY).value, "bool:true")

        # Cleanup
        migrator.reset()
