"""Create or update the OIDC clients (Airflow, Metabase) from the environment.

Idempotent: run at every deployment (bin/post_deploy). A client whose secret is
not set is left as it is, so an environment without it deploys all the same.

For a client NAME (AIRFLOW, METABASE):
- OIDC_CLIENT_<NAME>_SECRET: client secret, required to register the client
- OIDC_CLIENT_<NAME>_ID: client id, the lowercase name by default
- OIDC_CLIENT_<NAME>_REDIRECT_URIS: space-separated, defaults below
- OIDC_CLIENT_<NAME>_POST_LOGOUT_REDIRECT_URIS: space-separated, defaults below

The default URIs on http (localhost) are only kept when DEBUG is on.
"""

from dataclasses import dataclass

import decouple
from django.conf import settings
from django.core.management.base import BaseCommand
from oauth2_provider.models import get_application_model


@dataclass(frozen=True)
class Client:
    name: str
    redirect_uris: list[str]
    post_logout_redirect_uris: list[str]


CLIENTS = [
    Client(
        name="airflow",
        redirect_uris=[
            "http://localhost:8080/auth/oauth-authorized/django",
            "https://airflow.preprod.quefairedemesobjets.ademe.fr/auth/oauth-authorized/django",
            "https://airflow.quefairedemesobjets.ademe.fr/auth/oauth-authorized/django",
        ],
        post_logout_redirect_uris=[
            "http://localhost:8080/",
            "https://airflow.preprod.quefairedemesobjets.ademe.fr/",
            "https://airflow.quefairedemesobjets.ademe.fr/",
        ],
    ),
    Client(
        name="metabase",
        redirect_uris=[
            "http://localhost:4180/oauth2/callback",
            "https://metabase.quefairedemesobjets.ademe.fr/oauth2/callback",
        ],
        post_logout_redirect_uris=[
            "http://localhost:4180/",
            "https://metabase.quefairedemesobjets.ademe.fr/",
        ],
    ),
]


def _uris(variable: str, default: list[str]) -> str:
    if (value := decouple.config(variable, default=None)) is not None:
        return " ".join(value.split())
    return " ".join(
        uri for uri in default if settings.DEBUG or uri.startswith("https://")
    )


class Command(BaseCommand):
    help = "Create or update the OIDC clients (Airflow, Metabase) from the environment"

    def handle(self, *args, **options):
        Application = get_application_model()
        for client in CLIENTS:
            prefix = f"OIDC_CLIENT_{client.name.upper()}"
            secret = decouple.config(f"{prefix}_SECRET", default="")
            if not secret:
                self.stdout.write(f"{client.name}: {prefix}_SECRET not set, skipped")
                continue
            client_id = decouple.config(f"{prefix}_ID", default=client.name)
            _, created = Application.objects.update_or_create(
                client_id=client_id,
                defaults={
                    "name": client.name,
                    "client_secret": secret,
                    "hash_client_secret": True,
                    "client_type": Application.CLIENT_CONFIDENTIAL,
                    "authorization_grant_type": Application.GRANT_AUTHORIZATION_CODE,
                    "redirect_uris": _uris(
                        f"{prefix}_REDIRECT_URIS", client.redirect_uris
                    ),
                    "post_logout_redirect_uris": _uris(
                        f"{prefix}_POST_LOGOUT_REDIRECT_URIS",
                        client.post_logout_redirect_uris,
                    ),
                    # First-party tools: no consent screen.
                    "skip_authorization": True,
                    "algorithm": Application.RS256_ALGORITHM,
                },
            )
            self.stdout.write(
                f"{client.name}: {'created' if created else 'updated'} ({client_id})"
            )
