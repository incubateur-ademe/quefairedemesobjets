from django.contrib.auth.models import Permission
from django.urls import path, reverse
from sites_conformes.dashboard.wagtail_hooks import UserbarPageAPILinkItem
from wagtail import hooks
from wagtail.admin.action_menu import ActionMenuItem
from wagtail.log_actions import LogFormatter

from qfdmd.models import ProduitPage
from qfdmd.views import ProduitsViewSetGroup, generate_consignes


@hooks.register("construct_wagtail_userbar", order=1)
def remove_page_api_link_item(request, items, page):
    """Drop the userbar link of sites-conformes to the Wagtail API.

    We do not serve that API: reversing its URL fails every page an editor
    opens while logged in.
    """
    items[:] = [item for item in items if not isinstance(item, UserbarPageAPILinkItem)]


@hooks.register("register_permissions")
def register_permissions():
    return Permission.objects.filter(codename__in=["can_see_beta_search"])


@hooks.register("register_admin_urls")
def register_admin_urls():
    return [
        path(
            "consignes/generer/<str:id>/",
            generate_consignes,
            name="generate_consignes",
        ),
    ]


@hooks.register("register_admin_viewset")
def register_produitpage_viewset():
    return ProduitsViewSetGroup()


class GenerateConsignesMenuItem(ActionMenuItem):
    """Convert the first row of cards into a consignes grid, in a draft
    revision."""

    name = "generate-consignes"
    label = "Convertir les cartes en grille de consignes"
    icon_name = "list-ul"

    def get_url(self, context):
        return reverse("generate_consignes", args=[context["page"].id])

    def is_shown(self, context):
        page = context.get("page")
        return bool(page) and page.specific_class is ProduitPage


@hooks.register("register_page_action_menu_item")
def register_generate_consignes_menu_item():
    return GenerateConsignesMenuItem(order=48)


@hooks.register("register_log_actions")
def register_log_actions(actions):
    @actions.register_action("qfdmd.migrate_produit")
    class MigrateProduitAction(LogFormatter):
        label = "Migration produit legacy"
        message = "Produit legacy migré automatiquement vers une ProduitPage"

    @actions.register_action("qfdmd.revert_migration")
    class RevertMigrationAction(LogFormatter):
        label = "Annulation migration"
        message = "Migration automatique annulée"

    @actions.register_action("qfdmd.generate_consignes")
    class GenerateConsignesAction(LogFormatter):
        label = "Génération des consignes"
        message = "Consignes générées depuis le contenu, en brouillon"

    @actions.register_action("qfdmd.finalize_migration")
    class FinalizeMigrationAction(LogFormatter):
        label = "Finalisation migration"
        message = "Migration finalisée : page déplacée dans /categories"

    @actions.register_action("qfdmd.sync_produit")
    class SyncProduitAction(LogFormatter):
        label = "Synchronisation contenu legacy"
        message = "Contenu synchronisé depuis le produit legacy"
