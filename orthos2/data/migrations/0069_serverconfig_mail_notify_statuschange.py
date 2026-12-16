from django.apps.registry import Apps
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

KEY = "mail.notify.statuschange"


def create_statuschange_switch(
    app_registry: Apps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    ServerConfig = app_registry.get_model("data", "ServerConfig")
    db_alias = schema_editor.connection.alias
    ServerConfig.objects.using(db_alias).get_or_create(
        key=KEY, defaults={"value": "bool:false"}
    )


def remove_statuschange_switch(
    app_registry: Apps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    ServerConfig = app_registry.get_model("data", "ServerConfig")
    db_alias = schema_editor.connection.alias
    ServerConfig.objects.using(db_alias).filter(key=KEY).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("data", "0068_reserved_next_server"),
    ]

    operations = [
        migrations.RunPython(create_statuschange_switch, remove_statuschange_switch),
    ]
