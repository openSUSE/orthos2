from django.apps import AppConfig


class DataConfig(AppConfig):
    name = "orthos2.data"

    def ready(self) -> None:
        """
        Connect the signal receivers of the data app in every process.
        """
        from orthos2.data import signals  # noqa: F401
