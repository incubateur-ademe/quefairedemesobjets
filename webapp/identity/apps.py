from django.apps import AppConfig


class IdentityConfig(AppConfig):
    """The OpenID Connect provider that Airflow and Metabase log in through.

    Login and second factor are the Wagtail (sites-conformes) ones."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "identity"
    verbose_name = "Identité"
