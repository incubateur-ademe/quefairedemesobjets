"""Create or update the OIDC clients (Airflow, Metabase) from the environment.

Idempotent: run at every deployment (bin/post_deploy). A client whose secret is
not set is left as it is, so an environment without it deploys all the same.

For a client NAME (AIRFLOW, METABASE), whose client id is the lowercase name:
- OIDC_CLIENT_<NAME>_SECRET: client secret, required to register the client
- OIDC_CLIENT_<NAME>_REDIRECT_URIS: space-separated
- OIDC_CLIENT_<NAME>_POST_LOGOUT_REDIRECT_URIS: space-separated

Each environment sets its own URIs (infrastructure/environments/_envcommon/
webapp_container.hcl); the local ones below are the default when DEBUG is on.
"""

import decouple
from django.conf import settings
from django.core.management.base import BaseCommand
from oauth2_provider.models import get_application_model

# name: (local redirect URI, local post-logout redirect URI)
CLIENTS = {
    "airflow": (
        "http://localhost:8080/auth/oauth-authorized/django",
        "http://localhost:8080/",
    ),
    "metabase": ("http://localhost:4180/oauth2/callback", "http://localhost:4180/"),
}


def _uris(variable: str, local: str) -> str:
    value = decouple.config(variable, default=local if settings.DEBUG else "")
    return " ".join(value.split())


class Command(BaseCommand):
    help = "Create or update the OIDC clients (Airflow, Metabase) from the environment"

    def handle(self, *args, **options):
        Application = get_application_model()
        for name, (redirect_uri, post_logout_uri) in CLIENTS.items():
            prefix = f"OIDC_CLIENT_{name.upper()}"
            secret = decouple.config(f"{prefix}_SECRET", default="")
            if not secret:
                self.stdout.write(f"{name}: {prefix}_SECRET not set, skipped")
                continue
            _, created = Application.objects.update_or_create(
                client_id=name,
                defaults={
                    "name": name,
                    "client_secret": secret,
                    "hash_client_secret": True,
                    "client_type": Application.CLIENT_CONFIDENTIAL,
                    "authorization_grant_type": Application.GRANT_AUTHORIZATION_CODE,
                    "redirect_uris": _uris(f"{prefix}_REDIRECT_URIS", redirect_uri),
                    "post_logout_redirect_uris": _uris(
                        f"{prefix}_POST_LOGOUT_REDIRECT_URIS", post_logout_uri
                    ),
                    # First-party tools: no consent screen.
                    "skip_authorization": True,
                    "algorithm": Application.RS256_ALGORITHM,
                },
            )
            self.stdout.write(f"{name}: {'created' if created else 'updated'}")
