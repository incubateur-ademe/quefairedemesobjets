from django.apps import AppConfig


class IdentityConfig(AppConfig):
    """Login, second factor (TOTP) and the OpenID Connect provider that Airflow
    and Metabase log in through."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "identity"
    verbose_name = "Identité"
