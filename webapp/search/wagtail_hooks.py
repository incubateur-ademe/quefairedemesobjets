import django_filters
from django.conf import settings
from wagtail.admin.filters import WagtailFilterSet
from wagtail.admin.panels import FieldPanel, HelpPanel
from wagtail.snippets.models import register_snippet
from wagtail.snippets.views.snippets import (
    IndexView,
    SnippetViewSet,
    SnippetViewSetGroup,
)

from qfdmd.models import ProduitPageSearchTerm, SearchTag, TaggedSearchTag
from search.constants import SEARCH_TAG_HELP_TEXT
from search.models import SearchTerm


class KindFilter(django_filters.ChoiceFilter):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault(
            "choices",
            [
                ("search_tag", "Synonyme de recherche"),
                ("produit_page", "Page produit"),
            ],
        )
        kwargs.setdefault("label", "Type")
        kwargs.setdefault("empty_label", "Tous les types")
        super().__init__(*args, **kwargs)

    def filter(self, qs, value):

        if value == "search_tag":
            return qs.filter(searchtag__isnull=False)
        if value == "produit_page":
            return qs.filter(produitpagesearchterm__isnull=False)
        return qs


class SearchTermFilterSet(WagtailFilterSet):
    kind = KindFilter()
    disabled = django_filters.BooleanFilter(
        label="Désactivé",
        field_name="disabled",
        widget=django_filters.widgets.BooleanWidget(),
    )

    class Meta:
        model = SearchTerm
        fields = []


class SearchTermViewSet(SnippetViewSet):
    model = SearchTerm
    icon = "search"
    menu_label = "Termes de recherche"
    menu_name = "search-terms"
    list_display = ["__str__", "kind", "redirect_destination", "search_variants"]
    search_backend_name = settings.MODELSEARCH_BACKENDS["default"]["BACKEND"]
    filterset_class = SearchTermFilterSet
    panels = [
        FieldPanel("search_variants"),
        FieldPanel("disabled"),
    ]


class SearchTagStatusFilter(django_filters.ChoiceFilter):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault(
            "choices",
            [
                ("orphan", "Sans page (anomalie)"),
                ("linked", "Rattachés à une page"),
            ],
        )
        kwargs.setdefault("label", "Statut")
        kwargs.setdefault("empty_label", "Tous")
        super().__init__(*args, **kwargs)

    def filter(self, qs, value):
        linked_tag_ids = TaggedSearchTag.objects.values_list("tag_id", flat=True)
        if value == "orphan":
            return qs.exclude(searchterm_ptr_id__in=linked_tag_ids)
        if value == "linked":
            return qs.filter(searchterm_ptr_id__in=linked_tag_ids)
        return qs


class SearchTagFilterSet(WagtailFilterSet):
    status = SearchTagStatusFilter()

    class Meta:
        model = SearchTag
        fields = []


class SearchTagViewSet(SnippetViewSet):
    model = SearchTag
    icon = "tag"
    menu_label = "Synonymes de recherche"
    menu_name = "search-tags"
    list_display = ["name"]
    search_backend_name = settings.MODELSEARCH_BACKENDS["default"]["BACKEND"]
    filterset_class = SearchTagFilterSet
    panels = [
        HelpPanel(content=SEARCH_TAG_HELP_TEXT),
        FieldPanel("name"),
        FieldPanel("disabled"),
        FieldPanel("search_variants"),
    ]


class NonLiveProduitPageSearchTermIndexView(IndexView):
    def get_base_queryset(self):
        return ProduitPageSearchTerm.objects.filter(produit_page__live=False)


class NonLiveProduitPageSearchTermViewSet(SnippetViewSet):
    model = ProduitPageSearchTerm
    icon = "warning"
    menu_label = "Termes liés à des pages non publiées"
    menu_name = "search-non-live-pages"
    list_display = ["searchable_title", "produit_page"]
    index_view_class = NonLiveProduitPageSearchTermIndexView


class RechercheViewSetGroup(SnippetViewSetGroup):
    items = (
        SearchTermViewSet,
        SearchTagViewSet,
        NonLiveProduitPageSearchTermViewSet,
    )
    menu_icon = "search"
    menu_label = "Moteur de recherche"
    menu_name = "recherche"
    menu_order = 260


register_snippet(RechercheViewSetGroup)
