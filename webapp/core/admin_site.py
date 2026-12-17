from django.contrib.admin import AdminSite
from django.contrib.admin.apps import AdminConfig
from django.urls import reverse


class QfdmoAdminSite(AdminSite):
    """Default admin site, with extra entries pointing to screens that live
    outside Django admin (e.g. the suggestions review screen)."""

    def login(self, request, extra_context=None):
        # One login, followed by the second factor, for every back-office.
        # Imported here: this module is loaded with the app registry.
        from identity.views import login_redirect

        if "next" not in request.GET:
            request.GET = request.GET.copy()
            request.GET["next"] = reverse("admin:index", current_app=self.name)
        return login_redirect(request)

    def get_app_list(self, request, app_label=None):
        app_list = super().get_app_list(request, app_label)
        if app_label is None and request.user.is_superuser:
            app_list.append(self._revue_app(request))
        return app_list

    def _revue_app(self, request):
        revue_url = reverse("revue:index")
        return {
            "name": "Revue",
            "app_label": "revue",
            "app_url": revue_url,
            "has_module_perms": True,
            "models": [
                {
                    "name": "Revue des suggestions",
                    "object_name": "RevueSuggestions",
                    "perms": {"view": True},
                    "admin_url": revue_url,
                    "add_url": None,
                    "view_only": True,
                }
            ],
        }


class QfdmoAdminConfig(AdminConfig):
    default_site = "core.admin_site.QfdmoAdminSite"
