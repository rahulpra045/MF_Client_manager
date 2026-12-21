from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"

    def ready(self):
        from . import features
        features.prune_admin()
        # SQLite: let several people use the app at the same time (readers do not block the writer).
        from django.db.backends.signals import connection_created

        def sqlite_pragmas(sender, connection, **kwargs):
            if connection.vendor == "sqlite":
                cur = connection.cursor(); cur.execute("PRAGMA journal_mode=WAL;"); cur.execute("PRAGMA synchronous=NORMAL;"); cur.execute("PRAGMA foreign_keys=ON;")
        connection_created.connect(sqlite_pragmas, dispatch_uid="mfd_sqlite_pragmas")
