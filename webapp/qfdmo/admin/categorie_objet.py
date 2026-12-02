from django.contrib.gis import admin
from django.http.request import HttpRequest
from djangoql.admin import DjangoQLSearchMixin
from import_export import admin as import_export_admin
from import_export import fields, resources, widgets

from core.admin import CodeLibelleModelMixin
from qfdmo.models import CategorieObjet, SousCategorieObjet


class SousCategorieInline(admin.TabularInline):
    model = SousCategorieObjet
    extra = 0

    def has_add_permission(self, request: HttpRequest, obj=None) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj=None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj=None) -> bool:
        return False


class CategorieAdmin(CodeLibelleModelMixin, admin.ModelAdmin):
    inlines = [SousCategorieInline]


class SousCategorieResource(resources.ModelResource):
    delete = fields.Field(widget=widgets.BooleanWidget())

    class Meta:
        model = SousCategorieObjet
        fields = (
            "libelle",
            "code",
            "categorie__libelle",
            "categorie__code",
            "delete",
        )


class SousCategorieAdmin(
    DjangoQLSearchMixin,
    CodeLibelleModelMixin,
    import_export_admin.ExportMixin,
    admin.ModelAdmin,
):
    djangoql_completion_enabled_by_default = False
    list_display = CodeLibelleModelMixin.list_display + (
        "categorie",
        "reemploi_possible",
    )
    resource_classes = [SousCategorieResource]
    search_fields = CodeLibelleModelMixin.search_fields + [
        "categorie__libelle",
        "categorie__code",
    ]


admin.site.register(CategorieObjet, CategorieAdmin)
admin.site.register(SousCategorieObjet, SousCategorieAdmin)
