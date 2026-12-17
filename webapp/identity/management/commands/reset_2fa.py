from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from identity.two_factor import reset_devices


class Command(BaseCommand):
    help = (
        "Delete the second-factor devices (authenticator app, backup codes) of "
        "users: they enrol a new device at their next login"
    )

    def add_arguments(self, parser):
        parser.add_argument("usernames", nargs="+")

    def handle(self, *args, usernames, **options):
        User = get_user_model()
        for username in usernames:
            try:
                user = User.objects.get_by_natural_key(username)
            except User.DoesNotExist:
                raise CommandError(f"No user {username!r}")
            count = reset_devices(user)
            self.stdout.write(f"{username}: {count} device(s) deleted")
