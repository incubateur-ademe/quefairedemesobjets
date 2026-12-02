from django.contrib import admin
from import_export import resources
from import_export.admin import ImportExportModelAdmin

from qfdmd.models import Lien


class LienResource(resources.ModelResource):
    class Meta:
        model = Lien


@admin.register(Lien)
class LienAdmin(ImportExportModelAdmin, admin.ModelAdmin):
    resource_class = LienResource
    list_display = ("titre_du_lien", "url", "description")
    search_fields = ["titre_du_lien__unaccent", "url", "description__unaccent"]
