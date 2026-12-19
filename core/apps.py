from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = 'core'

    def ready(self):
        from . import activity  # noqa: F401  (connects the activity-log signals)
