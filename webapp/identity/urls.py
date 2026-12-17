from django.urls import path

from identity.views import BackupCodesView, LoginView, LogoutView, SetupView, VerifyView

app_name = "identity"

urlpatterns = [
    path("login/", LoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("2fa/", VerifyView.as_view(), name="verify"),
    path("2fa/setup/", SetupView.as_view(), name="setup"),
    path("2fa/backup-codes/", BackupCodesView.as_view(), name="backup_codes"),
]
