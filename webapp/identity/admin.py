from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin

from identity.two_factor import reset_devices

User = get_user_model()


@admin.action(description="Réinitialiser la double authentification")
def reset_two_factor(modeladmin, request, queryset):
    count = sum(reset_devices(user) for user in queryset)
    modeladmin.message_user(
        request,
        f"{count} appareil(s) supprimé(s) : ces comptes enrôleront une nouvelle "
        "application à leur prochaine connexion.",
        messages.SUCCESS,
    )


admin.site.unregister(User)


@admin.register(User)
class TwoFactorUserAdmin(UserAdmin):
    actions = [*UserAdmin.actions, reset_two_factor]
