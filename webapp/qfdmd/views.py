import logging
from typing import Any, override
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import django_filters
from django.contrib import messages
from django.db import (
    OperationalError,
    connection,
)
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.decorators import method_decorator
from django.utils.html import format_html, format_html_join
from django.views.decorators.cache import cache_control
from django.views.decorators.vary import vary_on_headers
from django.views.generic import ListView, TemplateView
from modelsearch.query import Fuzzy
from wagtail.admin.filters import WagtailFilterSet
from wagtail.admin.views.pages.listing import IndexView
from wagtail.admin.viewsets.base import ViewSetGroup
from wagtail.admin.viewsets.pages import PageListingViewSet
from wagtail.models import Page
from wagtail.views import serve as wagtail_serve

from core.constants import SEARCH_TERM_ID_QUERY_PARAM
from core.http_cache import CACHE_ONE_HOUR
from core.views import static_file_content_from
from qfdmd.consignes_migration import apply_plan, plan_conversion
from qfdmd.models import (
    HomePage,
    ProduitPage,
)
from qfdmd.utils import page_for_legacy_slug
from search.models import SearchTerm
from search.ranking import DisplayThresholds, ranked_by_similarity
from search.score_breakdown import compute_breakdown

logger = logging.getLogger(__name__)


# Wagtail admin viewsets


class TypeProduitFilter(django_filters.ChoiceFilter):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault(
            "choices",
            [
                ("famille", "Familles"),
                ("produit", "Produits"),
            ],
        )
        kwargs.setdefault("label", "Type")
        kwargs.setdefault("empty_label", "Tous")
        super().__init__(*args, **kwargs)

    def filter(self, qs, value):
        if value == "famille":
            return qs.filter(est_famille=True)
        if value == "produit":
            return qs.filter(est_famille=False)
        return qs


class ConsignesFilter(django_filters.ChoiceFilter):
    """Fiches with or without a « Grille de consignes ».

    For the editors to find the fiches the migration left aside: it only
    converts what it can read, and leaves a draft or nothing otherwise (see
    `qfdmd.consignes_migration`). Reads the published body, not the drafts.
    """

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("choices", [("avec", "Avec"), ("sans", "Sans")])
        kwargs.setdefault("label", "Grille de consignes")
        kwargs.setdefault("empty_label", "Toutes")
        super().__init__(*args, **kwargs)

    def filter(self, qs, value):
        # JSONB containment: one block of the body has this type.
        has_grid = Q(body__contains=[{"type": "consignes"}])
        if value == "avec":
            return qs.filter(has_grid)
        if value == "sans":
            return qs.exclude(has_grid)
        return qs


class ProduitPageFilterSet(WagtailFilterSet):
    type_produit = TypeProduitFilter()
    consignes = ConsignesFilter()

    class Meta:
        model = ProduitPage
        fields = []


class ConsignesFilterSet(WagtailFilterSet):
    consignes = ConsignesFilter()

    class Meta:
        model = ProduitPage
        fields = []


class FamilleEtProduitsIndexView(IndexView):
    page_title = "Familles et produits"


class FamilleEtProduitsViewSet(PageListingViewSet):
    model = ProduitPage
    icon = "doc-full-inverse"
    menu_label = "Familles et produits"
    menu_name = "famille-et-produits"
    name = "famille-et-produits"
    index_view_class = FamilleEtProduitsIndexView
    filterset_class = ProduitPageFilterSet


class ProduitsIndexView(IndexView):
    page_title = "Produits"

    def get_base_queryset(self):
        return super().get_base_queryset().filter(est_famille=False)


class ProduitsViewSet(PageListingViewSet):
    model = ProduitPage
    icon = "doc-full-inverse"
    menu_label = "Produits"
    menu_name = "produits"
    name = "produits"
    index_view_class = ProduitsIndexView
    filterset_class = ConsignesFilterSet


class FamillesIndexView(IndexView):
    page_title = "Familles"

    def get_base_queryset(self):
        return super().get_base_queryset().filter(est_famille=True)


class FamillesViewSet(PageListingViewSet):
    model = ProduitPage
    icon = "doc-full-inverse"
    menu_label = "Familles"
    menu_name = "familles"
    name = "familles"
    index_view_class = FamillesIndexView
    filterset_class = ConsignesFilterSet


class ProduitsViewSetGroup(ViewSetGroup):
    items = (
        FamilleEtProduitsViewSet,
        ProduitsViewSet,
        FamillesViewSet,
    )
    menu_icon = "doc-full-inverse"
    menu_label = "Produits"
    menu_name = "produits"
    menu_order = 250


# Frontend views


@CACHE_ONE_HOUR
def get_assistant_script(request):
    return static_file_content_from("embed/assistant.js")


SEARCH_VIEW_TEMPLATE_NAME = "ui/components/search/view.html"


class AutocompleteHomeSearchView(ListView):
    """View for autocomplete search results on homepage.

    Searches using SearchTerm.objects.searchable().search().
    """

    template_name = "ui/components/search/autocomplete_results.html"

    # This limit comes from a UI/UX decision to display only
    # seven results.
    NUMBER_OF_ITEMS_DISPLAYED = 7

    # The backend orders candidates by score, ranking.py re-orders them by raw
    # similarity.
    CANDIDATE_POOL_SIZE = 50

    SEARCH_TIMEOUT_MS = 3000

    @override
    def get_queryset(self):
        query = self.request.GET.get("q", "")
        if not query:
            return []
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SET LOCAL statement_timeout = %s", [self.SEARCH_TIMEOUT_MS]
                )
            candidates = list(
                SearchTerm.objects.searchable().search(Fuzzy(query, unaccent=True))[
                    : self.CANDIDATE_POOL_SIZE
                ]
            )
        except OperationalError:
            safe_query = query.replace("\r", "").replace("\n", "")
            logger.warning("Autocomplete search timed out for query: %r", safe_query)
            return []
        return ranked_by_similarity(
            candidates,
            DisplayThresholds.from_settings(),
            limit=self.NUMBER_OF_ITEMS_DISPLAYED,
        )

    @override
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["turbo_frame_id"] = self.request.GET.get("turbo_frame_id")
        results = context["object_list"]
        context["results"] = results
        if getattr(self.request, "beta", False) and results:
            query = self.request.GET.get("q", "")
            context["score_breakdown"] = compute_breakdown(
                query, [r.pk for r in results]
            )
            context["display_thresholds"] = DisplayThresholds.from_settings()
        return context


def get_homepage():
    if homepage := HomePage.objects.first():
        return homepage
    return Page.objects.filter(depth=2).first()


@method_decorator(cache_control(max_age=60 * 15), name="dispatch")
@method_decorator(
    vary_on_headers("logged-in", "iframe", "sec-fetch-dest"), name="dispatch"
)
class HomeView(TemplateView):
    template_name = "ui/pages/home.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)

        context.update(page=get_homepage())

        return context


def dechet_detail(request: HttpRequest, slug: str) -> HttpResponse:
    """Route /dechet/<slug>/: serve the Wagtail page living at this address,
    else redirect a legacy slug to the page that replaced its fiche."""
    try:
        return wagtail_serve(request, request.path)
    except Http404:
        page = page_for_legacy_slug(slug)
        if page is None or page.url == request.path:
            raise
        url = page.url
        if search_term_id := request.GET.get(SEARCH_TERM_ID_QUERY_PARAM):
            parsed = urlparse(url)
            params = [
                *parse_qsl(parsed.query),
                (SEARCH_TERM_ID_QUERY_PARAM, search_term_id),
            ]
            url = urlunparse(parsed._replace(query=urlencode(params)))
        return redirect(url)


def generate_consignes(request: HttpRequest, id: str) -> HttpResponse:
    """Fill the "Grille de consignes" block of a ProduitPage from its first
    row of cards, by the rules of the spec.

    GET shows a confirmation page. POST converts and saves a draft revision,
    then redirects to the editor for review.
    """
    page = get_object_or_404(Page, pk=id).specific
    if not isinstance(page, ProduitPage):
        messages.error(
            request, "Cette action n'est disponible que pour les pages Produit."
        )
        return redirect("wagtailadmin_pages:edit", id)

    if request.method == "POST":
        plan = plan_conversion(page)
        count = apply_plan(page, plan, user=request.user)
        details = [f"{u.titre} : {u.reason}" for u in plan.unresolved] + plan.notes
        detail = format_html_join("", "<br/>{}", ((d,) for d in details))

        if not count:
            messages.warning(
                request,
                format_html(
                    "Aucune carte de la première rangée n'a pu être convertie.{}",
                    detail,
                ),
            )
            return redirect("wagtailadmin_pages:edit", id)

        messages.success(
            request,
            format_html(
                "{} consigne(s) générée(s) dans un brouillon : relisez-les"
                " avant de publier.{}",
                count,
                detail,
            ),
        )
        return redirect("wagtailadmin_pages:edit", id)

    return render(
        request,
        "admin/qfdmd/confirm_generate_consignes.html",
        {"page": page, "already": bool(page.consignes)},
    )
