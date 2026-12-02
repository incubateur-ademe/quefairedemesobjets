import csv
import logging
import re
from pathlib import Path
from typing import NamedTuple, override

from bs4 import BeautifulSoup
from django.conf import settings
from django.contrib.gis.db import models
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db.models.functions import Now
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.template.loader import render_to_string
from django.urls.base import reverse
from django.utils.functional import cached_property
from django_extensions.db.fields import AutoSlugField
from modelcluster.contrib.taggit import ClusterTaggableManager
from modelcluster.fields import ParentalManyToManyField
from modelsearch import index
from qfdmd.blocks import STREAMFIELD_COMMON_BLOCKS, DecorativeImageBlock
from qfdmd.utils import see_more_button
from qfdmo.models.utils import NomAsNaturalKeyManager, NomAsNaturalKeyModel
from search.constants import SEARCH_TAG_HELP_TEXT
from search.models import SearchTerm

from sites_conformes.core.abstract import SitesFacilesBasePage
from sites_conformes.core.blocks.badges_tags import badge_level_choices
from sites_conformes.core.models import AbstractContentPage
from taggit.models import ItemBase, TagBase, TaggedItemBase
from wagtail.admin.forms import WagtailAdminPageForm
from wagtail.admin.panels import (
    FieldPanel,
    FieldRowPanel,
    HelpPanel,
    InlinePanel,
    MultiFieldPanel,
    ObjectList,
    PageChooserPanel,
    TabbedInterface,
)
from wagtail.api import APIField
from wagtail.contrib.settings.models import BaseGenericSetting, register_setting
from wagtail.fields import RichTextField, StreamField
from wagtail.images.blocks import ImageBlock
from wagtail.models import Page, ParentalKey
from wagtail.snippets.models import register_snippet

from . import forms as qfdmd_forms

logger = logging.getLogger(__name__)

# Slug of the ProduitIndexPage hosting the pages automatically migrated from
# legacy Produit records. Mirrors the historic /dechet/<slug>/ URLs so
# migrated pages keep their public URL, served by Wagtail.
LEGACY_PRODUIT_INDEX_SLUG = "dechet"
# Index page hosting the hand-made produit pages; finalized migrations move there.
CATEGORIES_INDEX_SLUG = "categories"

# TODO_FINDEMIGRATION : à supprimer une fois que tous les qfdmd.Produit
# ont été migré vers des qfdmd.ProduitPage
# Fields copied verbatim from the legacy Produit model onto ProduitPage
# (prefixed with legacy_) by the migrate_produits_legacy command.
PRODUIT_LEGACY_COPIED_FIELDS = (
    "nom",
    "code",
    "qu_est_ce_que_j_en_fais",
    "qu_est_ce_que_j_en_fais_bon_etat",
    "qu_est_ce_que_j_en_fais_mauvais_etat",
    "comment_les_eviter",
    "que_va_t_il_devenir",
    "nom_eco_organisme",
    "filieres_rep",
    "slug",
    "infotri",
    "modifie_le",
)


class PartitionedBody(NamedTuple):
    """A ProduitPage body split around the first ``carte`` or
    ``break`` block (whichever comes first in the stream).

    ``always_visible`` holds the blocks up to the split point (excluding the
    split block itself when it is a ``break``, or including it when it is a
    ``carte``). These are shown in every context, including the
    iframe. ``hidden_in_iframe`` holds the blocks after the split point, which
    are only rendered on the standalone page.
    """

    always_visible: list
    hidden_in_iframe: list


# Legacy rich-text fields sometimes embed a raw <script> or <iframe> (e.g.
# the impactco2.fr widget). RichTextBlock strips those on save, so they must
# be split out into their own "html" StreamField block (sites_conformes'
# RawHTMLBlock) instead.
_EMBED_TAG_RE = re.compile(
    r"<(script|iframe)\b[^>]*>.*?</\1>", flags=re.IGNORECASE | re.DOTALL
)


def _split_off_embeds(html: str) -> tuple[str, list[str]]:
    """Return ``(html_without_embeds, [extracted_embed_html, ...])``."""
    embeds = [match.group(0) for match in _EMBED_TAG_RE.finditer(html)]
    cleaned = _EMBED_TAG_RE.sub("", html)
    return cleaned, embeds


def _repaired_html(html: str) -> str:
    """Balance tags in legacy HTML before it becomes a RichTextBlock value.

    Some legacy fields contain unbalanced markup (e.g. a stray ``</b>``
    with no matching opening tag), which crashes Wagtail's contentstate
    converter (``AssertionError: Unmatched tags``) as soon as the page is
    opened in the editor. BeautifulSoup re-serializes the HTML, dropping
    unmatched tags instead of erroring.
    """
    soup = BeautifulSoup(html, "html.parser")
    _internalize_links(soup)
    return str(soup)


# Les contenus legacy ne pointent que vers ces deux hôtes.
OWN_HOSTS = {"quefairedemesobjets.ademe.fr", "quefairedemesdechets.ademe.fr"}


def _internalize_links(soup: BeautifulSoup) -> None:
    """Turn absolute links to our own site into internal ones, in place.

    A link whose path matches a live Wagtail page becomes a Wagtail page
    link (``<a linktype="page" id="…">``), editable as such in the CMS.
    Otherwise the link becomes relative so it stays on the current host
    (preview, prod…). Either way the ``target="_blank"`` set on legacy
    links is dropped: internal links open in the same tab.
    """
    from urllib.parse import urlparse

    from wagtail.models import Page, Site

    own_links = [
        (link, parsed)
        for link in soup.find_all("a", href=True)
        if (parsed := urlparse(link["href"])).hostname in OWN_HOSTS
    ]
    if not own_links:
        return

    site = Site.objects.filter(is_default_site=True).select_related("root_page").first()
    root_url_path = site.root_page.url_path if site else None

    for link, parsed in own_links:
        path = parsed.path or "/"
        if not path.endswith("/"):
            path += "/"
        link.attrs.pop("target", None)
        link.attrs.pop("rel", None)
        page = (
            Page.objects.live()
            .filter(url_path=root_url_path + path.lstrip("/"))
            .first()
            if root_url_path
            else None
        )
        if page:
            del link["href"]
            link["linktype"] = "page"
            link["id"] = str(page.pk)
        else:
            link["href"] = path + (f"?{parsed.query}" if parsed.query else "")


_BLOCK_TAGS = {
    "p",
    "div",
    "ul",
    "ol",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "table",
    "blockquote",
}


def _wrapped_in_paragraph(html: str) -> str:
    """Wrap bare top-level text/inline HTML in a <p> tag.

    Legacy fields are plain text with <br> line breaks, not RichText, so
    they have no enclosing <p>. The DSFR card template's
    ``richtext_p_add_class`` filter only adds its layout class to existing
    <p> tags (``soup.find_all("p")``): with no <p> at all, the card's
    description renders as unwrapped text, breaking the CSS layout that
    positions title/description/badge (visible live, since live rendering
    outputs the stored HTML as-is — unlike the editor preview, whose
    Draftail/contentstate round-trip always wraps top-level text in <p>).
    Content that already starts with a block element is left untouched.
    """
    soup = BeautifulSoup(html, "html.parser")
    if any(getattr(child, "name", None) in _BLOCK_TAGS for child in soup.contents):
        return str(soup)

    wrapped = BeautifulSoup("", "html.parser")
    p_tag = wrapped.new_tag("p")
    for child in list(soup.contents):
        p_tag.append(child)
    wrapped.append(p_tag)
    return str(wrapped)


def _decapitalized(nom: str) -> str:
    """Lowercase the first letter, except when the first word holds another
    capital (acronym or CamelCase brand): "Bougie" → "bougie", "DVD" → "DVD"."""
    first_word = nom.split(" ", 1)[0]
    if any(c.isupper() for c in first_word[1:]):
        return nom
    return nom[:1].lower() + nom[1:]


def _build_consignes_avec_etat(bon_etat: str, mauvais_etat: str) -> dict:
    """Build a streamfield value for the consignes avec état.

    Returns a ``{"type": "item_grid", "value": ...}`` dict with two
    vertical cards: "Bon état" (Donner ou revendre) then "Mauvais état"
    (Déposer), each with a badge and the corresponding content.
    """
    return {
        "type": "item_grid",
        "value": {
            "column_width": "6",
            "items": [
                {
                    "type": "card",
                    "value": {
                        "title": "Donner ou revendre",
                        "heading_tag": "h3",
                        "description": _wrapped_in_paragraph(_repaired_html(bon_etat)),
                        "top_detail_badges_tags": [
                            {
                                "type": "badges",
                                "value": [
                                    {
                                        "type": "badge",
                                        "value": {
                                            "text": "Bon état",
                                            "color": "blue-cumulus",
                                            "hide_icon": False,
                                        },
                                    }
                                ],
                            }
                        ],
                    },
                },
                {
                    "type": "card",
                    "value": {
                        "title": "Déposer",
                        "heading_tag": "h3",
                        "description": _wrapped_in_paragraph(
                            _repaired_html(mauvais_etat)
                        ),
                        "top_detail_badges_tags": [
                            {
                                "type": "badges",
                                "value": [
                                    {
                                        "type": "badge",
                                        "value": {
                                            "text": "Mauvais état",
                                            "color": "purple-glycine",
                                            "hide_icon": False,
                                        },
                                    }
                                ],
                            }
                        ],
                    },
                },
            ],
        },
    }


class GenreNombreModel(models.Model):
    class Genre(models.TextChoices):
        MASCULIN = "m", "Masculin"
        FEMININ = "f", "Féminin"

    class Nombre(models.IntegerChoices):
        SINGULIER = 1, "singulier"
        PLURIEL = 2, "pluriel"

    genre = models.CharField("Genre", blank=True, choices=Genre.choices)
    nombre = models.IntegerField(
        "Nombre", null=True, blank=True, choices=Nombre.choices
    )

    @cached_property
    def pronom(self) -> str:
        if self.nombre == self.Nombre.PLURIEL:
            return "mes"
        if self.genre == self.Genre.FEMININ:
            return "ma"
        return "mon"

    class Meta:
        abstract = True


class CompiledFieldMixin(Page):
    @cached_property
    def famille(self):
        from qfdmd.models import ProduitPage

        """
        Returns the parent ProduitPage if it exists.
        A 'famille' is a ProduitPage that is parent to the current ProduitPage.
        """

        if (
            parent := ProduitPage.objects.filter(est_famille=True)
            .ancestor_of(self)
            .first()
        ):
            return parent

    @cached_property
    def compiled_body(self):
        return self._get_inherited_field("body")

    @cached_property
    def compiled_infotri(self):
        return self._get_inherited_field("infotri")

    @cached_property
    def compiled_titre_phrase(self):
        return self._get_inherited_field("titre_phrase")

    def _get_inherited_field(
        self: Page, field_name: str, disable_inheritance_field=None
    ):
        # TODOWAGTAIL : add unit test
        """
        Retrieve the value of a field from the current page or fall back to its parent.

        This helper is designed for cases where a Produit page
        may not define a certain field and should instead inherit it
        from its parent page.

        An optional "kill switch" field can be used to disable fallback
        and force inheritance even if the field exists on the current page.
        """
        if not hasattr(self, field_name) and getattr(
            self, disable_inheritance_field, True
        ):
            return getattr(self.get_parent().specific, field_name)
        return getattr(self, field_name)

    def __str__(self):
        if str := getattr(self, "titre_phrase", None):
            return str
        return super().__str__()

    class Meta:
        abstract = True


class TitleFields(models.Model):
    titre_phrase = models.CharField(
        "Titre utilisé dans les phrases",
        help_text="Ce titre sera utilisé dans les contenus réutilisables, "
        "pour l'affichage du synonyme de recherche",
        blank=True,
    )

    class Meta:
        abstract = True


# TODO: delete later. Kept only so migrate_legacy_produit_index_page can move
# the existing page onto the new ProduitIndexPage. Remove this model, its
# template and the management command once the migration has run in all envs.
class LegacyProduitIndexPage(CompiledFieldMixin, Page):
    template = "ui/pages/produit_index_page.html"
    subpage_types = ["qfdmd.produitpage"]
    body = StreamField(
        STREAMFIELD_COMMON_BLOCKS,
        verbose_name="Corps de texte",
        blank=True,
    )

    content_panels = Page.content_panels + [FieldPanel("body")]

    class Meta:
        verbose_name = "Index des familles & produits (legacy)"


class ProduitIndexPage(SitesFacilesBasePage):
    template = "sites_conformes_core/content_page.html"
    subpage_types = ["qfdmd.produitpage"]
    body = StreamField(
        STREAMFIELD_COMMON_BLOCKS,
        verbose_name="Corps de texte",
        blank=True,
    )

    class Meta:
        verbose_name = "Index des familles & produits"


class ContentPage(AbstractContentPage):
    """Replaces the content page of sites-conformes (``SF_CONTENTPAGE_MODEL``).

    Same page, with our own blocks (carte, consignes, liens…) in the body.
    """

    body = StreamField(
        STREAMFIELD_COMMON_BLOCKS,
        blank=True,
        collapsed=True,
    )
    tags = ClusterTaggableManager(through="TagContentPage", blank=True)

    content_panels = AbstractContentPage.content_panels + [FieldPanel("tags")]
    api_fields = AbstractContentPage.api_fields + [APIField("tags")]

    class Meta:
        verbose_name = "Page de contenu"


class TagContentPage(TaggedItemBase):
    content_object = ParentalKey(ContentPage, related_name="contentpage_tags")


class HomePage(ContentPage):
    template = "ui/pages/home.html"
    max_count = 1
    parent_page_types = ["wagtailcore.Page"]

    hero_subtitle = RichTextField(
        "Sous-titre",
        blank=True,
    )
    hero_search_label = models.CharField(
        "Label du champ de recherche",
        max_length=255,
        blank=True,
    )
    icons = StreamField(
        [("image", ImageBlock())],
        verbose_name="Icônes de la page d'accueil",
        blank=True,
    )

    header_panels = [
        MultiFieldPanel(
            [
                FieldPanel("hero_subtitle"),
                FieldPanel("hero_search_label"),
            ],
            heading="Bandeau hero",
        ),
        FieldPanel("icons"),
    ]
    edit_handler = TabbedInterface(
        [
            ObjectList(ContentPage.content_panels, heading="Contenu"),
            ObjectList(header_panels, heading="Entête"),
            ObjectList(ContentPage.promote_panels, heading="Promotion (SEO)"),
            ObjectList(ContentPage.settings_panels, heading="Paramètres"),
        ],
    )

    @override
    def serve(self, request, *args, **kwargs):
        from qfdmd.views import HomeView

        return HomeView.as_view()(request, *args, **kwargs)

    class Meta:
        verbose_name = "Page d'accueil"


class ProduitPageTag(TaggedItemBase):
    content_object = ParentalKey(
        "qfdmd.ProduitPage",
        on_delete=models.CASCADE,
        related_name="%(class)ss_tagged_items",
    )


class SearchTag(SearchTerm, TagBase):
    """
    A custom tag model for search functionality.
    Inherits from SearchTerm for unified search across different content types.
    """

    # TODO_FINDEMIGRATION : à supprimer une fois que tous les qfdmd.Produit
    # ont été migré vers des qfdmd.ProduitPage
    legacy_existing_synonyme = models.ForeignKey(
        "qfdmd.Synonyme",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="search_tag_reference",
        verbose_name="Synonyme legacy associé",
        help_text="Référence vers le synonyme legacy dont ce tag est issu.",
    )

    def get_title(self):
        return self.name

    search_fields = SearchTerm.search_fields + [
        index.AutocompleteField("name"),
    ]

    class Meta:
        verbose_name = "Synonyme de recherche"
        verbose_name_plural = "Synonymes de recherche"

    def clean(self):
        super().clean()
        qs = SearchTag.objects.filter(name__iexact=self.name)
        if self.pk:
            qs = qs.exclude(pk=self.pk)
        if qs.exists():
            raise ValidationError(
                {
                    "name": f"Un synonyme de recherche avec le nom « {self.name} » "
                    "existe déjà."
                }
            )

    def __str__(self):
        return f"{self.name}"

    search_result_template = "ui/components/search/search_result_searchtag.html"

    @property
    def page(self):
        """Returns the parent page (ProduitPage) if available."""
        try:
            if self.tagged_produit_page:
                return self.tagged_produit_page.content_object
        except TaggedSearchTag.DoesNotExist:
            pass
        return None


class TaggedSearchTag(ItemBase):
    """Through model for SearchTag on ProduitPage."""

    tag = models.OneToOneField(
        SearchTag,
        on_delete=models.CASCADE,
        related_name="tagged_produit_page",
    )
    content_object = ParentalKey(
        "qfdmd.ProduitPage",
        on_delete=models.CASCADE,
        related_name="search_tags_items",
    )

    class Meta:
        verbose_name = "Synonyme de recherche"
        verbose_name_plural = "Synonymes de recherche"


class ProduitPageSearchTerm(SearchTerm):
    """Intermediate model to allow text searchable fields to be searched
    using current trigram implementation in django modelsearch.
    This could be removed if the implementation support searching accross
    index.RelatedFields.
    For now, these are kept in sync when saving ProduitPage."""

    search_result_template = "ui/components/search/search_result_produitpage.html"

    produit_page = models.OneToOneField(
        "qfdmd.ProduitPage",
        on_delete=models.CASCADE,
        related_name="produit_page_search_term",
    )
    searchable_title = models.CharField()

    def get_title(self):
        return self.searchable_title

    def __str__(self) -> str:
        if self.produit_page_id:
            return self.searchable_title or f"ProduitPage #{self.produit_page_id}"
        return self.searchable_title or f"SearchTerm {self.pk}"

    search_fields = SearchTerm.search_fields


def find_duplicate_search_tag_names(tag_names, page_id=None):
    """Return tag names that would create a case-insensitive duplicate.

    A duplicate is any submitted name that matches (case-insensitively) an
    existing SearchTag that is NOT the exact same object being submitted
    (i.e. same name with different casing, or a tag already on another page).

    Args:
        tag_names: iterable of tag name strings to check
        page_id: pk of the page being edited
    """
    duplicates = []
    for name in tag_names:
        qs = SearchTag.objects.filter(name__iexact=name).exclude(name=name)
        if page_id:
            # Also flag tags with the exact same name on a different page
            qs_other_page = SearchTag.objects.filter(
                name=name,
                tagged_produit_page__isnull=False,
            ).exclude(tagged_produit_page__content_object_id=page_id)
            if qs.exists() or qs_other_page.exists():
                duplicates.append(name)
        elif qs.exists():
            duplicates.append(name)
    return duplicates


# TODO_FINDEMIGRATION : à supprimer une fois que tous les qfdmd.Produit
# ont été migré vers des qfdmd.ProduitPage
class LegacyProduitObjectList(ObjectList):
    """Tab only shown on pages automatically migrated from a legacy Produit."""

    class BoundPanel(ObjectList.BoundPanel):
        def is_shown(self):
            return (
                bool(
                    self.instance
                    and getattr(
                        self.instance,
                        "automatically_migrated_from_legacy_produit",
                        False,
                    )
                )
                and super().is_shown()
            )


class ProduitPageForm(WagtailAdminPageForm):
    def clean(self):
        cleaned_data = super().clean()
        submitted_tags = cleaned_data.get("search_tags") or []
        # ClusterTaggableManager gives a list of SearchTag instances or tag name strings
        tag_names = [
            t.name if isinstance(t, SearchTag) else str(t) for t in submitted_tags
        ]

        for name in find_duplicate_search_tag_names(tag_names, self.instance.pk):
            self.add_error(
                "search_tags",
                f"Un synonyme de recherche avec le nom « {name} » existe déjà.",
            )
        return cleaned_data


class ProduitPage(
    CompiledFieldMixin,
    Page,
    GenreNombreModel,
    TitleFields,
):
    exclude_fields_in_copy = [
        "legacy_synonymes_to_exclude",
        "legacy_produit",
        "legacy_synonymes",
        "produit_page_search_term",
        "search_tags_items",
    ]

    def get_template(self, request, *args, **kwargs):
        if self.est_famille:
            return "ui/pages/family_page.html"
        return "ui/pages/produit_page.html"

    base_form_class = ProduitPageForm

    subpage_types = ["qfdmd.produitpage"]
    parent_page_types = [
        "qfdmd.produitindexpage",
        "qfdmd.produitpage",
    ]

    # Taxonomie
    tags = ClusterTaggableManager(through=ProduitPageTag, blank=True, related_name="+")
    search_tags = ClusterTaggableManager(
        through="qfdmd.TaggedSearchTag",
        blank=True,
        related_name="+",
        verbose_name="Synonyme de recherche",
    )
    sous_categorie_objet = ParentalManyToManyField(
        "qfdmo.SousCategorieObjet",
        related_name="produit_pages",
        blank=True,
    )

    # Config
    migree_depuis_synonymes_legacy = models.BooleanField(
        "Migration des synonymes effectuée",
        default=False,
    )
    usage_unique = models.BooleanField(
        "À usage unique",
        default=False,
    )

    est_famille = models.BooleanField(
        "Est une famille",
        default=False,
        help_text="Si cochée, cette page sera affichée avec le template famille "
        "(fond vert) et pourra contenir des sous-produits.",
    )

    ab_test_carte_default_view = models.BooleanField(
        "A/B test mode carte/liste par défaut",
        default=False,
        help_text="Activer le test A/B qui sert le mode liste par défaut sur "
        "mobile à 50% des sessions (flag PostHog "
        "<code>produit-carte-default-view-mobile</code>). À activer uniquement "
        "sur les fiches sélectionnées pour l'expérience.",
    )
    infotri = StreamField([("image", DecorativeImageBlock())], blank=True)
    body = StreamField(
        STREAMFIELD_COMMON_BLOCKS,
        verbose_name="Corps de texte",
        blank=True,
    )

    @property
    def consignes(self) -> list:
        """Every consigne of the page in reading order, across the grids.

        The one place the assistant and the open data export read: a page
        may hold several grids, with any content between them. Each
        item is a bound list child: `.id` is the identifier the open data
        publishes, `.value` the fields of the consigne.
        """
        return [
            consigne
            for block in self.body
            if block.block_type == "consignes"
            for consigne in block.value["consignes"].bound_blocks
        ]

    @cached_property
    def _partitioned_body(self) -> PartitionedBody:
        """Split the body around the first ``carte`` or ``break``
        block.

        ``carte`` is content and is included in the visible
        partition. ``break`` is a pure marker and is excluded from both
        partitions. When neither block is present, the whole body is always
        visible.
        """
        # inspired by https://stackoverflow.com/a/55368810
        split_block_names = frozenset({"carte", "break"})

        # Find the first block in stream order that acts as a split point.
        breakpoint_block = None
        for item in self.body:
            if item.block_type in split_block_names:
                breakpoint_block = item
                break

        if breakpoint_block is None:
            return PartitionedBody(always_visible=list(self.body), hidden_in_iframe=[])

        is_break_marker = breakpoint_block.block_type == "break"
        always_visible, hidden_in_iframe = [], []
        switch = True
        for item in self.body:
            out = always_visible if switch else hidden_in_iframe
            if item.id == breakpoint_block.id:
                switch = False
                if is_break_marker:
                    # The break block is a pure marker, don't render it.
                    continue

            out.append(item)

        return PartitionedBody(
            always_visible=always_visible, hidden_in_iframe=hidden_in_iframe
        )

    def get_context(self, request, *args, **kwargs):
        ctx = super().get_context(request, *args, **kwargs)
        ctx.update(footer_primary_button=see_more_button(self.get_full_url(request)))

        return ctx

    @property
    def body_always_visible(self) -> list:
        return self._partitioned_body.always_visible

    @property
    def body_to_hide_in_iframe(self) -> list:
        return self._partitioned_body.hidden_in_iframe

    commentaire = RichTextField(blank=True)

    # TODO_FINDEMIGRATION : à supprimer une fois que tous les qfdmd.Produit
    # ont été migré vers des qfdmd.ProduitPage
    # Legacy Produit data, filled by the migrate_produits_legacy command.
    # Raw copy (read-only in the admin) of the qfdmd.Produit fields, kept
    # as a reference while editors rework the content.
    automatically_migrated_from_legacy_produit = models.BooleanField(
        "Produit legacy migré automatiquement",
        default=False,
        help_text="Si cochée, cette page a été créée automatiquement à partir "
        "d'une fiche produit Django (ancien système) par la commande "
        "migrate_produits_legacy.",
    )
    legacy_nom = models.CharField("Libellé (legacy)", blank=True)
    legacy_code = models.CharField("Code (legacy)", blank=True)
    legacy_qu_est_ce_que_j_en_fais = models.TextField(
        "Qu'est-ce que j'en fais ? - ANCIEN CHAMP (legacy)",
        blank=True,
    )
    legacy_qu_est_ce_que_j_en_fais_bon_etat = models.TextField(
        "Qu'est-ce que j'en fais ? - Bon état (legacy)",
        blank=True,
    )
    legacy_qu_est_ce_que_j_en_fais_mauvais_etat = models.TextField(
        "Qu'est-ce que j'en fais ? - Mauvais état (legacy)",
        blank=True,
    )
    legacy_comment_les_eviter = models.TextField(
        "Comment consommer responsable ? (legacy)",
        blank=True,
    )
    legacy_que_va_t_il_devenir = models.TextField(
        "Que va-t-il devenir ? (legacy)",
        blank=True,
    )
    legacy_nom_eco_organisme = models.CharField(
        "Nom de l'éco-organisme (legacy)",
        blank=True,
    )
    legacy_filieres_rep = models.CharField(
        "Filière(s) REP concernée(s) (legacy)",
        blank=True,
    )
    legacy_slug = models.CharField("Slug (legacy)", blank=True)
    legacy_infotri = StreamField(
        [("image", ImageBlock())],
        verbose_name="Infotri (legacy)",
        blank=True,
    )
    legacy_modifie_le = models.DateTimeField(
        "Dernière modification du produit legacy",
        null=True,
        blank=True,
    )

    content_panels = Page.content_panels + [
        FieldPanel("infotri"),
        FieldPanel("body"),
    ]

    migration_panels = [
        MultiFieldPanel(
            [
                HelpPanel(
                    "<strong>Migration Django → Wagtail</strong><br/>"
                    "Cette page Wagtail remplace une ou plusieurs fiches "
                    "produit Django (ancien système).<br/><br/>"
                    "<strong>Redirection automatique :</strong> Sélectionnez "
                    "les fiches produit Django qui doivent rediriger vers "
                    "cette page Wagtail. Les utilisateurs qui visitent "
                    "l'ancienne URL seront automatiquement redirigés (HTTP 301) "
                    "vers cette nouvelle page."
                ),
                InlinePanel(
                    "legacy_produit",
                    heading="Fiches produit Django à rediriger ici",
                ),
            ],
            heading="Redirection des produits Django",
        ),
        MultiFieldPanel(
            [
                HelpPanel(
                    "<strong>Redirection directe de synonymes</strong><br/>"
                    "Ajoutez ici des synonymes Django qui doivent rediriger "
                    "directement vers cette page Wagtail.<br/><br/>"
                    "<strong>Différence avec les produits :</strong> "
                    "Contrairement aux produits qui redirigent tous leurs "
                    "synonymes, ici vous pouvez sélectionner des synonymes "
                    "individuellement pour les rediriger vers cette page."
                    "<br/><br/>"
                    "<strong>⚠️ Priorité des redirections :</strong> "
                    "Les redirections de synonymes ont la priorité la plus "
                    "élevée. Si un synonyme est listé ici ET que son produit "
                    "est redirigé ailleurs, c'est la redirection du synonyme "
                    "qui sera utilisée. Si vous souhaitez qu'un synonyme ne "
                    "soit pas redirigé du tout, utilisez la section "
                    "'Exceptions aux redirections' ci-dessous."
                ),
                InlinePanel(
                    "legacy_synonymes",
                    heading="Synonymes Django à rediriger ici",
                ),
            ],
            heading="Redirection des synonymes Django",
        ),
        MultiFieldPanel(
            [
                HelpPanel(
                    "<strong>Exceptions aux redirections</strong><br/>"
                    "Par défaut, tous les synonymes d'un produit Django "
                    "sont redirigés avec le produit.<br/><br/>"
                    "<strong>Pour exclure certains synonymes :</strong> "
                    "Si un synonyme doit pointer vers une autre page Wagtail "
                    "(ou ne pas être redirigé), ajoutez-le ici. "
                    "Ces synonymes ne seront pas affectés par la redirection "
                    "configurée ci-dessus."
                ),
                InlinePanel(
                    "legacy_synonymes_to_exclude",
                    heading="Synonymes à ne PAS rediriger",
                ),
            ],
            heading="Exceptions aux redirections",
        ),
        FieldPanel("commentaire"),
        FieldPanel("migree_depuis_synonymes_legacy"),
    ]

    config_panels = [
        MultiFieldPanel(
            [
                FieldPanel("titre_phrase"),
                FieldRowPanel(
                    [FieldPanel("genre"), FieldPanel("nombre")],
                    heading="Genre et nombre",
                ),
            ],
            heading="Dynamisation des contenus",
        ),
        MultiFieldPanel(
            [
                FieldPanel("est_famille"),
                FieldPanel("usage_unique"),
                FieldPanel("tags"),
                FieldPanel("sous_categorie_objet"),
            ],
            heading="Taxonomie",
        ),
        MultiFieldPanel(
            [
                FieldPanel("ab_test_carte_default_view"),
            ],
            heading="Tests A/B",
        ),
    ]

    search_panels = [
        MultiFieldPanel(
            [
                HelpPanel(content=SEARCH_TAG_HELP_TEXT),
                FieldPanel("search_tags"),
            ],
            heading="Recherche",
        ),
    ]

    # TODO_FINDEMIGRATION : à supprimer une fois que tous les qfdmd.Produit
    # ont été migré vers des qfdmd.ProduitPage
    legacy_produit_panels = [
        MultiFieldPanel(
            [
                HelpPanel(
                    "<strong>Produit legacy migré automatiquement</strong><br/>"
                    "Cette page a été créée automatiquement à partir d'une "
                    "fiche produit Django (ancien système). Les champs "
                    "ci-dessous sont une copie en lecture seule des données "
                    "legacy, à utiliser comme référence pour la reprise "
                    "éditoriale du contenu."
                ),
                FieldPanel("automatically_migrated_from_legacy_produit"),
                *[
                    FieldPanel(f"legacy_{field}", read_only=True)
                    for field in PRODUIT_LEGACY_COPIED_FIELDS
                ],
            ],
            heading="Champs du produit legacy",
        ),
    ]

    edit_handler = TabbedInterface(
        [
            ObjectList(content_panels, heading="Contenu"),
            ObjectList(config_panels, heading="Configuration"),
            ObjectList(search_panels, heading="Recherche"),
            ObjectList(migration_panels, heading="Migration"),
            LegacyProduitObjectList(legacy_produit_panels, heading="Produit legacy"),
            ObjectList(Page.promote_panels, heading="Promotion (SEO)"),
            ObjectList(Page.settings_panels, heading="Paramètres"),
        ],
    )

    # TODO_FINDEMIGRATION : à supprimer une fois que tous les qfdmd.Produit
    # ont été migré vers des qfdmd.ProduitPage
    @property
    def related_legacy_produit_display(self) -> str:
        """Return the name of the legacy Produit this page was migrated from.

        Used in Wagtail admin list_display to show cross-link information.
        """
        return self.legacy_imported_produits.values_list("nom", flat=True).first() or ""

    related_legacy_produit_display.fget.short_description = "Produit legacy"

    # TODO_FINDEMIGRATION : à supprimer une fois que tous les qfdmd.Produit
    # ont été migré vers des qfdmd.ProduitPage
    @property
    def linked_legacy_produit(self) -> "Produit | None":
        """Return the legacy Produit this page was migrated from, if any."""
        return self.legacy_imported_produits.first()

    # TODO_FINDEMIGRATION : à supprimer une fois que tous les qfdmd.Produit
    # ont été migré vers des qfdmd.ProduitPage
    @cached_property
    def _main_synonyme(self):
        """Return the main synonyme (matching nom with its produit) for
        the linked legacy produit."""
        produit = self.linked_legacy_produit
        if produit is None:
            return None
        return produit.synonymes.filter(nom=produit.nom).first()

    # TODO_FINDEMIGRATION : à supprimer une fois que tous les qfdmd.Produit
    # ont été migré vers des qfdmd.ProduitPage
    def sync_from_legacy_produit(self) -> list[str]:
        """Rebuild ``body`` and ``infotri`` from the linked legacy Produit.

        Content is resolved from the main synonyme (whose ``nom`` matches
        the product's ``nom``) so that ``bon_etat`` / ``mauvais_etat``
        properties follow the same fallback chain as the legacy rendering
        (synonyme fields → produit fields → parsed HTML).

        Builds the body according to the migration spec:
        - Avec état: item_grid with two vertical cards (Bon / Mauvais état)
        - Sans état: simple paragraph
        - Below break: devenir, consommer responsable, en savoir plus, date

        Returns a list of messages describing what was synchronised.
        """
        from datetime import date

        from qfdmd.legacy_migration import log_without_raising
        from qfdmo.models import CarteConfig

        msgs = []
        produit = self.linked_legacy_produit
        if produit is None:
            return ["Aucun produit legacy lié."]

        synonyme = self._main_synonyme

        bon_etat = synonyme.bon_etat if synonyme else produit.bon_etat
        mauvais_etat = synonyme.mauvais_etat if synonyme else produit.mauvais_etat
        body = []

        if bon_etat and mauvais_etat:
            body.append(_build_consignes_avec_etat(bon_etat, mauvais_etat))
            msgs.append("Consignes avec état (grille 2 cartes verticales).")
        elif produit.qu_est_ce_que_j_en_fais:
            body.append(
                {
                    "type": "paragraph",
                    "value": _repaired_html(produit.qu_est_ce_que_j_en_fais),
                }
            )
            msgs.append("Consignes sans état (texte riche).")
        else:
            msgs.append("Aucune consigne trouvée.")

        all_sous_categories = produit.sous_categories.all()
        # Waste ("à usage unique") when no sous-catégorie allows reuse.
        self.usage_unique = (
            all_sous_categories.exists()
            and not all_sous_categories.filter(reemploi_possible=True).exists()
        )
        if self.usage_unique:
            msgs.append("Produit à usage unique (aucune sous-catégorie réemployable).")

        carte_slug = (
            "ass-deposer-uniquement" if self.usage_unique else "tous-les-gestes"
        )
        if all_sous_categories.exists():
            carte = CarteConfig.objects.filter(slug=carte_slug).first()
            if carte:
                body.append({"type": "paragraph", "value": "<h2>Où l'apporter ?</h2>"})
                body.append({"type": "carte", "value": {"carte_config": carte.pk}})
                msgs.append(f"Carte sur mesure ajoutée ({carte_slug}).")

        body.append({"type": "break", "value": ""})

        after_break = 0
        embed_count = 0
        for title, field in [
            ("Que va-t-il devenir ?", produit.que_va_t_il_devenir),
            (
                "Comment consommer responsable ?",
                produit.comment_les_eviter,
            ),
        ]:
            if field:
                cleaned_field, embeds = _split_off_embeds(field)
                cleaned_field = _repaired_html(cleaned_field)
                body.append(
                    {
                        "type": "paragraph",
                        "value": f"<h2>{title}</h2>{cleaned_field}",
                    }
                )
                for embed in embeds:
                    body.append({"type": "html", "value": embed})
                embed_count += len(embeds)
                after_break += 1
        if after_break:
            msgs.append(f"{after_break} section(s) après la césure iframe.")
        if embed_count:
            msgs.append(
                f"{embed_count} bloc(s) HTML (script/iframe) extrait(s) en bloc dédié."
            )

        liens_qs = produit.liens.order_by("produitlien__poids")
        if liens_qs.exists():
            body.append({"type": "paragraph", "value": "<h2>En savoir plus</h2>"})
            body.append({"type": "liens", "value": [lien.pk for lien in liens_qs]})
            msgs.append(f"{liens_qs.count()} lien(s) « en savoir plus » ajouté(s).")

        body.append(
            {
                "type": "separator",
                "value": {"top_margin": 3, "bottom_margin": 3},
            }
        )
        body.append(
            {
                "type": "paragraph",
                "value": f"<p>Dernière mise à jour : "
                f"{date.today().strftime('%d/%m/%Y')}</p>",
            }
        )
        msgs.append("Date de mise à jour ajoutée.")

        self.body = body

        if produit.infotri and produit.infotri.raw_data:
            self.infotri = produit.infotri.raw_data
            msgs.append("Images infotri copiées.")

        self.seo_title = f"Que faire de mon {produit.nom}"
        msgs.append("Balise title initialisée.")

        # Used mid-sentence ("Que faire de mon xxx"): drop the leading capital,
        # unless the first word looks like an acronym (DVD, PC portable…).
        self.titre_phrase = _decapitalized(produit.nom)
        msgs.append("Titre utilisé dans les phrases initialisé.")

        if synonyme and synonyme.meta_description:
            self.search_description = synonyme.meta_description
            msgs.append("Meta description copiée depuis le synonyme principal.")

        self.save()

        produit_sous_categories = list(produit.sous_categories.all())
        if produit_sous_categories:
            self.sous_categorie_objet.set(produit_sous_categories)
            msgs.append(
                f"{len(produit_sous_categories)} sous-catégorie(s) objet copiée(s)."
            )

        if not self.genre or not self.nombre:
            GENRE_NOMBRE_CSV = Path(settings.BASE_DIR / "qfdmd" / "genre_nombre.csv")
            with open(GENRE_NOMBRE_CSV, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    if not row["nom"] == self.title:
                        continue
                    else:
                        mapping = {
                            "genre": {
                                "masculin": GenreNombreModel.Genre.MASCULIN,
                                "féminin": GenreNombreModel.Genre.FEMININ,
                            },
                            "nombre": {
                                "singulier": GenreNombreModel.Nombre.SINGULIER,
                                "pluriel": GenreNombreModel.Nombre.PLURIEL,
                            },
                        }
                        self.genre = mapping["genre"][row["genre"]]
                        self.nombre = mapping["nombre"][row["nombre"]]
                        msgs.append("Les genre et nombre ont été trouvés et définis")
                        break

        # Wagtail's editor and live rendering read the latest revision, so a
        # plain save() leaves the synced content invisible.
        self.save_revision().publish()

        log_without_raising(produit, "qfdmd.sync_produit", data={"page_id": self.pk})

        return msgs

    search_fields = Page.search_fields + [
        index.SearchField("title", boost=10),
    ]

    def clean(self):
        super().clean()

        # Validate legacy_synonyme inline items
        for synonyme_item in self.legacy_synonymes.all():
            try:
                synonyme = synonyme_item.synonyme
            except Synonyme.DoesNotExist:
                # The related synonyme was deleted, skip validation
                continue

            if synonyme:
                # Check if the synonyme's produit is already redirected
                try:
                    produit_page = synonyme.produit.next_wagtail_page
                    if produit_page.page != self:
                        logger.warning(
                            f"Synonyme '{synonyme.nom}' has a direct "
                            f"redirection to page '{self.title}' but its "
                            f"produit '{synonyme.produit.nom}' is "
                            f"redirected to '{produit_page.page.title}'. "
                            "The synonyme redirection will take priority."
                        )
                except Exception:
                    # If produit has no redirection or any other error, that's fine
                    pass

                # Check if this synonyme is marked as excluded somewhere else
                try:
                    exclusion = (
                        LegacyIntermediateProduitPageSynonymeExclusion.objects.get(
                            synonyme=synonyme
                        )
                    )
                    if exclusion.page != self:
                        raise ValidationError(
                            f"Conflit : le synonyme '{synonyme.nom}' "
                            "est marqué comme exclu de la redirection vers la page "
                            f"'{exclusion.page.title}'. "
                            "Vous ne pouvez pas créer une redirection directe "
                            "tant que cette exclusion existe. "
                            "Veuillez d'abord supprimer l'exclusion."
                        )
                except LegacyIntermediateProduitPageSynonymeExclusion.DoesNotExist:
                    # No exclusion exists, that's fine
                    pass

    def save(self, *args, **kwargs):
        # Not enforced at the database level (a page can be created without
        # it), but search indexing needs a value.
        if not self.titre_phrase:
            self.titre_phrase = self.title

        super().save(*args, **kwargs)
        # TODO: test that a produitpage update properly updates
        # its related ProduitPageSearchTerm entry
        ProduitPageSearchTerm.objects.update_or_create(
            produit_page=self,
            defaults={"searchable_title": self.titre_phrase or self.title},
        )

    class Meta:
        verbose_name = "Produit"


# LEGACY MODELS
# ==============
class LegacyIntermediateProduitPage(models.Model):
    page = ParentalKey(
        "wagtailcore.page",
        on_delete=models.CASCADE,
        related_name="legacy_produit",
    )
    produit = models.OneToOneField(
        "qfdmd.produit",
        on_delete=models.CASCADE,
        related_name="next_wagtail_page",
    )

    panels = [FieldPanel("produit")]

    class Meta:
        verbose_name = "Fiche produit"
        verbose_name_plural = "Fiches produit"


class LegacyIntermediateProduitPageSynonymeExclusion(models.Model):
    page = ParentalKey(
        "wagtailcore.page",
        on_delete=models.CASCADE,
        related_name="legacy_synonymes_to_exclude",
    )
    synonyme = models.OneToOneField(
        "qfdmd.synonyme",
        on_delete=models.CASCADE,
        related_name="should_not_redirect_to",
    )

    panels = [FieldPanel("synonyme")]

    def clean(self):
        super().clean()

        if self.synonyme:
            # Check if this synonyme has a direct redirection elsewhere
            try:
                direct_redirection = self.synonyme.next_wagtail_page
                raise ValidationError(
                    f"Conflit : ce synonyme a déjà une redirection directe "
                    f"vers la page '{direct_redirection.page.title}'. "
                    f"Vous ne pouvez pas l'exclure ici. "
                    f"Veuillez d'abord supprimer la redirection directe "
                    f"du synonyme."
                )
            except Synonyme.next_wagtail_page.RelatedObjectDoesNotExist:
                # No direct redirection exists, that's fine
                pass

    class Meta:
        verbose_name = "Fiche synonyme"
        verbose_name_plural = "Fiches synonyme"


class LegacyIntermediateSynonymePage(models.Model):
    page = ParentalKey(
        "wagtailcore.page",
        on_delete=models.CASCADE,
        related_name="legacy_synonymes",
    )
    synonyme = models.OneToOneField(
        "qfdmd.synonyme",
        on_delete=models.CASCADE,
        related_name="next_wagtail_page",
    )

    panels = [FieldPanel("synonyme")]

    def clean(self):
        super().clean()

        if self.synonyme:
            existing = (
                LegacyIntermediateSynonymePage.objects.filter(synonyme=self.synonyme)
                .exclude(pk=self.pk)
                .first()
            )
            if existing:
                raise ValidationError(
                    f"Conflit : le synonyme « {self.synonyme.nom} » "
                    "a déjà une redirection directe vers la page "
                    f"« {existing.page.title} ». "
                    "Vous ne pouvez pas créer une redirection directe "
                    "vers cette page."
                )

            existing_exclusion = (
                LegacyIntermediateProduitPageSynonymeExclusion.objects.filter(
                    synonyme=self.synonyme
                )
                .exclude(page_id=self.page_id)
                .first()
            )
            if existing_exclusion:
                raise ValidationError(
                    f"Conflit : le synonyme « {self.synonyme.nom} » "
                    "est marqué comme exclu de la redirection vers la "
                    f"page « {existing_exclusion.page.title} ». "
                    "Vous ne pouvez pas créer une redirection directe "
                    "tant que cette exclusion existe. "
                    "Veuillez d'abord supprimer l'exclusion."
                )

    class Meta:
        verbose_name = "Fiche synonyme"
        verbose_name_plural = "Fiches synonyme"


class AbstractBaseProduit(NomAsNaturalKeyModel):
    modifie_le = models.DateTimeField(auto_now=True, db_default=Now())
    # Le nom des champs conserve ici délibérément l'ancienne nomenclature,
    # car le travail sur le nommage n'a pas encore été effectué.
    # TODO : renommer ces champs lorsque le métier + technique seront tombés
    # d'accord sur un nom pour ces champs
    qu_est_ce_que_j_en_fais_mauvais_etat = models.TextField(
        blank=True,
        help_text="Qu'est-ce que j'en fais ? - Mauvais état",
    )
    # TODO : idem ci-dessus
    qu_est_ce_que_j_en_fais_bon_etat = models.TextField(
        blank=True,
        help_text="Qu'est-ce que j'en fais ? - Bon état",
    )
    comment_les_eviter = models.TextField(
        blank=True,
        help_text="Comment consommer responsable ?",
    )
    que_va_t_il_devenir = models.TextField(
        blank=True,
        help_text="Que va-t-il devenir ?",
    )

    class Meta:
        abstract = True
        ordering = ("id",)


# TODO_FINDEMIGRATION : à supprimer une fois que tous les qfdmd.Produit
# ont été migré vers des qfdmd.ProduitPage
class ProduitQuerySet(models.QuerySet):
    def to_migrate(self):
        """Produits legacy pas encore migrés vers une ProduitPage.

        Exclut à la fois les produits migrés automatiquement
        (legacy_imported_as_produit_page), ceux redirigés manuellement vers
        une page Wagtail (next_wagtail_page) et ceux dont tous les synonymes
        sont déjà migrés : il ne reste rien à migrer.
        """
        return self.filter(
            legacy_imported_as_produit_page__isnull=True,
            next_wagtail_page__isnull=True,
        ).with_synonymes_to_migrate()

    def with_synonymes_to_migrate(self):
        """Produits having at least one synonyme not migrated yet.

        A synonyme still needs migration when it has not been imported as
        a SearchTag, neither manually (imported_as_search_tag) nor
        automatically (legacy_imported_as_search_tag).
        """
        return self.filter(
            synonymes__imported_as_search_tag__isnull=True,
            synonymes__legacy_imported_as_search_tag__isnull=True,
        ).distinct()


@register_snippet
class Produit(index.Indexed, AbstractBaseProduit):
    objects = NomAsNaturalKeyManager.from_queryset(ProduitQuerySet)()

    # TODO_FINDEMIGRATION : à supprimer une fois que tous les qfdmd.Produit
    # ont été migré vers des qfdmd.ProduitPage
    legacy_imported_as_produit_page = models.ForeignKey(
        "qfdmd.ProduitPage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="legacy_imported_produits",
        verbose_name="Migré automatiquement vers la page",
        help_text="Si renseigné, ce produit a été migré automatiquement vers "
        "cette ProduitPage par la commande migrate_produits_legacy.",
    )

    @cached_property
    def bon_etat(self) -> str:
        if self.qu_est_ce_que_j_en_fais_bon_etat:
            return self.qu_est_ce_que_j_en_fais_bon_etat
        try:
            return self.get_etats_descriptions()[1]
        except KeyError, TypeError:
            return ""

    @cached_property
    def mauvais_etat(self) -> str:
        if self.qu_est_ce_que_j_en_fais_mauvais_etat:
            return self.qu_est_ce_que_j_en_fais_mauvais_etat
        try:
            return self.get_etats_descriptions()[0]
        except KeyError, TypeError:
            return ""

    id = models.AutoField(
        primary_key=True,
        help_text="A l'origine : Correspond à l'identifiant ID défini dans les données "
        "<i>Que Faire</i>. Maintenant : Identifiant auto-généré.",
    )

    nom = models.CharField(
        unique=True,
        verbose_name="Libellé",
    )
    synonymes_existants = models.TextField(
        blank=True,
        help_text="Ce champ est obsolète,"
        " il n'est actuellement pas mis à jour automatiquement.",
    )
    code = models.CharField(blank=True, help_text="Code")
    bdd = models.CharField(blank=True, help_text="Bdd")
    qu_est_ce_que_j_en_fais = models.TextField(
        blank=True,
        help_text="Qu'est-ce que j'en fais ? - ANCIEN CHAMP.",
    )
    nom_eco_organisme = models.CharField(blank=True, help_text="Nom de l’éco-organisme")
    filieres_rep = models.CharField(blank=True, help_text="Filière(s) REP concernée(s)")
    slug = models.CharField(blank=True, help_text="Slug - ne pas modifier")
    infotri = StreamField([("image", DecorativeImageBlock())], blank=True)

    panels = [FieldPanel("infotri")]

    def __str__(self):
        return f"{self.pk} - {self.nom}"

    # TODO_FINDEMIGRATION : à supprimer une fois que tous les qfdmd.Produit
    # ont été migré vers des qfdmd.ProduitPage
    def synonymes_to_migrate(self) -> models.QuerySet:
        """Synonymes de ce produit pas encore importés comme SearchTag."""
        return self.synonymes.filter(
            imported_as_search_tag__isnull=True,
            legacy_imported_as_search_tag__isnull=True,
        )

    def nb_synonymes_to_migrate(self) -> int:
        return self.synonymes_to_migrate().count()

    nb_synonymes_to_migrate.short_description = "Synonymes à migrer"

    search_fields = [
        index.AutocompleteField("nom"),
        index.RelatedFields("synonymes", [index.SearchField("nom")]),
        index.SearchField("id"),
    ]

    @cached_property
    def first_sous_categorie(self):
        return self.sous_categories.first()

    def get_etats_descriptions(self) -> tuple[str, str] | None:
        # TODO: rename this method
        # Une fois que les fiches déchet auront toutes
        # la notion de bon etat / mauvais état stockée en
        # base de donnée au bon endroit, cette méthode deviendra caduque.
        text = self.qu_est_ce_que_j_en_fais
        if "En bon état" not in text and "En mauvais état" not in text:
            return None

        _, _, mauvais_etat_and_rest = text.partition("<b>En bon état</b>")
        mauvais_etat, _, bon_etat = mauvais_etat_and_rest.partition(
            "<b>En mauvais état</b>",
        )

        return (bon_etat, mauvais_etat)

    @cached_property
    def en_savoir_plus(self):
        produit_liens = (
            ProduitLien.objects.filter(produit=self)
            .select_related("lien")
            .order_by("poids")
        )

        if not produit_liens:
            return None

        return render_to_string(
            "ui/components/produit/_en_savoir_plus.html",
            {"liens": [produit_lien.lien for produit_lien in produit_liens]},
        )

    @cached_property
    def content_display(self) -> list[dict[str, str]]:
        return [
            item
            for item in [
                {
                    "id": "Que va-t-il devenir ?",
                    "title": "Que va-t-il devenir ?",
                    "content": self.que_va_t_il_devenir,
                },
                {
                    "id": "Comment consommer responsable ?",
                    "title": "Comment consommer responsable ?",
                    "content": self.comment_les_eviter,
                },
                {
                    "id": "En savoir plus",
                    "title": "En savoir plus",
                    "content": self.en_savoir_plus,
                },
            ]
            if item["content"]
        ]


@register_snippet
class Lien(models.Model):
    titre_du_lien = models.CharField(blank=True, unique=True, help_text="Titre du lien")
    url = models.URLField(blank=True, help_text="URL", max_length=300)
    description = models.TextField(blank=True, help_text="Description")
    produits = models.ManyToManyField(
        Produit,
        through="qfdmd.ProduitLien",
        related_name="liens",
        help_text="Produits associés",
    )

    def __str__(self):
        return self.titre_du_lien

    class Meta:
        ordering = ("titre_du_lien",)


@register_snippet
class LieuDeDepot(models.Model):
    """Where a déchet goes: bac de tri, conteneur à verre, déchèterie…

    Shown as a badge on a consigne of a déchet page, exported as
    `lieu_de_depot` in the consignes open data.
    """

    code = models.SlugField(
        unique=True,
        help_text="Identifiant stable, exporté en open data (ex. bac_de_tri)",
    )
    libelle = models.CharField(max_length=100)
    couleur = models.CharField(
        "Couleur du badge",
        max_length=40,
        choices=badge_level_choices,
        default="grey",
    )

    class Meta:
        ordering = ("libelle",)
        verbose_name = "Lieu de dépôt"
        verbose_name_plural = "Lieux de dépôt"

    def __str__(self):
        return self.libelle


class ProduitLien(models.Model):
    produit = models.ForeignKey(Produit, on_delete=models.CASCADE)
    lien = models.ForeignKey(Lien, on_delete=models.CASCADE)
    poids = models.IntegerField(
        default=0,
        help_text=(
            "Ce champ détermine la position d'un élément dans la liste affichée.<br>"
            "Les éléments avec un poids plus élevé apparaissent plus bas dans "
            "la liste.<br>"
            "Les éléments avec un poids plus faible apparaissent plus haut."
        ),
    )

    class Meta:
        ordering = ("poids",)
        unique_together = ("produit", "lien")  # Prevent duplicate relations


class Synonyme(SearchTerm, AbstractBaseProduit):
    slug = AutoSlugField(populate_from=["nom"], max_length=255)
    nom = models.CharField(blank=True, unique=True, help_text="Nom du produit")
    produit = models.ForeignKey(
        Produit,
        related_name="synonymes",
        on_delete=models.CASCADE,
    )
    imported_as_search_tag = models.ForeignKey(
        "qfdmd.SearchTag",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="imported_synonymes",
        verbose_name="Importé comme SearchTag",
        help_text="Si renseigné, ce synonyme a été importé comme SearchTag "
        "et ne devrait plus apparaître dans les résultats de recherche.",
    )
    legacy_imported_as_search_tag = models.ForeignKey(
        "qfdmd.SearchTag",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="legacy_imported_synonymes",
        verbose_name="Importé automatiquement comme SearchTag",
        help_text="Si renseigné, ce synonyme a été importé comme SearchTag "
        "par la migration automatique (migrate_produits_legacy) et ne devrait "
        "plus apparaître dans les résultats de recherche. Les synonymes "
        "migrés manuellement utilisent imported_as_search_tag.",
    )
    picto = models.FileField(
        upload_to="pictos",
        blank=True,
        null=True,
        help_text="Ce pictogramme est affiché en page d'accueil "
        "s'il est renseigné et si la case ci-dessous est cochée.",
    )
    pin_on_homepage = models.BooleanField(
        "Épingler en page d'accueil",
        default=False,
        help_text="Si un pictogramme est renseigné pour ce synonyme, "
        "celui-ci s'affichera en page d'accueil. À noter : seuls les "
        "30 premiers synonymes avec la case cochée s'afficheront.",
    )
    meta_description = models.TextField(
        "Description lue et affichée par les moteurs de recherche.",
        blank=True,
    )

    @property
    def url(self) -> str:
        return self.get_absolute_url()

    @cached_property
    def wagtail_page(self) -> Page | None:
        """The Wagtail page that replaces this synonyme's legacy fiche, if any:
        its own redirection first, then its produit's, then the page its
        produit was migrated to."""
        try:
            return self.next_wagtail_page.page
        except Synonyme.next_wagtail_page.RelatedObjectDoesNotExist:
            pass

        excluded = getattr(self, "should_not_redirect_to", None)
        excluded_page_id = excluded.page_id if excluded else None
        try:
            page = self.produit.next_wagtail_page.page
            if page.pk != excluded_page_id:
                return page
        except Produit.next_wagtail_page.RelatedObjectDoesNotExist:
            pass

        # TODO_FINDEMIGRATION : à supprimer une fois que tous les qfdmd.Produit
        # ont été migré vers des qfdmd.ProduitPage
        page = self.produit.legacy_imported_as_produit_page
        if page is not None and page.live and page.pk != excluded_page_id:
            return page
        return None

    @cached_property
    def bon_etat(self) -> str:
        if self.qu_est_ce_que_j_en_fais_bon_etat:
            return self.qu_est_ce_que_j_en_fais_bon_etat
        if self.produit.qu_est_ce_que_j_en_fais_bon_etat:
            return self.produit.qu_est_ce_que_j_en_fais_bon_etat

        try:
            return self.produit.get_etats_descriptions()[1]
        except KeyError, TypeError:
            return ""

    @cached_property
    def mauvais_etat(self) -> str:
        if self.qu_est_ce_que_j_en_fais_mauvais_etat:
            return self.qu_est_ce_que_j_en_fais_mauvais_etat
        if self.produit.qu_est_ce_que_j_en_fais_mauvais_etat:
            return self.produit.qu_est_ce_que_j_en_fais_mauvais_etat

        try:
            return self.produit.get_etats_descriptions()[0]
        except KeyError, TypeError:
            return ""

    def get_absolute_url(self) -> str:
        return reverse("qfdmd:synonyme-detail", args=[self.slug])

    def __str__(self) -> str:
        return self.nom

    def get_title(self):
        return self.nom

    search_fields = SearchTerm.search_fields + [
        index.AutocompleteField("nom"),
    ]

    search_result_template = "ui/components/search/search_result_synonyme.html"


@register_setting
class SearchSettings(BaseGenericSetting):
    home_search_placeholder = models.CharField(
        "Placeholder du champ de recherche (page d'accueil)",
        max_length=255,
        default=qfdmd_forms.DEFAULT_HOME_SEARCH_PLACEHOLDER,
        help_text="Texte affiché dans le champ de recherche de la page "
        "d'accueil avant que l'utilisateur ne commence à taper.",
    )
    header_search_placeholder = models.CharField(
        "Placeholder du champ de recherche (header)",
        max_length=255,
        default=qfdmd_forms.DEFAULT_HEADER_SEARCH_PLACEHOLDER,
        help_text="Texte affiché dans le champ de recherche du header "
        "avant que l'utilisateur ne commence à taper.",
    )

    panels = [
        FieldPanel("home_search_placeholder"),
        FieldPanel("header_search_placeholder"),
    ]

    class Meta:
        verbose_name = "Paramètres de recherche"


SEARCH_SETTINGS_CACHE_KEY = "search_settings_placeholders"


@receiver(post_save, sender=SearchSettings)
@receiver(post_delete, sender=SearchSettings)
def clear_search_settings_cache(**kwargs):
    cache.delete(SEARCH_SETTINGS_CACHE_KEY)


def _a11y_label(verbose_name, default, help_text=""):
    return models.CharField(
        verbose_name, max_length=255, default=default, help_text=help_text
    )


@register_setting(icon="glasses")
class AccessibilitySettings(BaseGenericSetting):
    """Every label read by assistive technologies only (aria-label, title,
    visually hidden text), so that none is hardcoded in templates."""

    # Toutes les pages
    skiplink_content_label = _a11y_label("Lien d'évitement vers le contenu", "Contenu")
    breadcrumb_label = _a11y_label("Fil d'Ariane", "vous êtes ici :")
    new_window_mention = _a11y_label(
        "Mention des liens ouverts dans une nouvelle fenêtre",
        "nouvelle fenêtre",
        "Ajoutée au titre des liens : « <texte du lien> - <mention> ».",
    )
    modal_close_label = _a11y_label(
        "Bouton de fermeture des fenêtres modales", "Fermer la fenêtre modale"
    )
    loading_label = _a11y_label("Chargement en cours", "Chargement...")
    copy_label = _a11y_label("Bouton de copie d'un code", "Copier")
    search_submit_label = _a11y_label("Bouton de recherche", "Rechercher")
    search_widget_label = _a11y_label(
        "Étiquette du champ de recherche de déchet", "Entrez un déchet :"
    )

    # En-tête
    header_search_label = _a11y_label(
        "Étiquette du champ de recherche",
        qfdmd_forms.DEFAULT_HEADER_SEARCH_PLACEHOLDER,
        "Lue par les lecteurs d'écran et affichée en infobulle.",
    )
    home_link_label = _a11y_label(
        "Lien vers l'accueil",
        "Accueil",
        "Suivi du nom du site : « Accueil - <nom du site> ».",
    )
    home_link_operators = _a11y_label(
        "Textes des logos du lien vers l'accueil",
        "ADEME - République française",
        "Texte visible des logos, ajouté au nom du lien : "
        "« Accueil - <nom du site> - <textes des logos> ».",
    )

    # Pied de page
    footer_nav_label = _a11y_label("Navigation du pied de page", "Pour aller plus loin")

    # Page d'accueil
    home_search_label = _a11y_label(
        "Étiquette du champ de recherche",
        qfdmd_forms.DEFAULT_SEARCH_LABEL,
        "Lue par les lecteurs d'écran et affichée en infobulle.",
    )

    # Fiche produit
    produit_state_tabs_label = _a11y_label(
        "Onglets bon état / mauvais état",
        "État du produit",
        "Suivi du nom du produit.",
    )

    # Contenu des pages
    footnote_label = _a11y_label(
        "Appel de note", "Note de bas de page", "Suivi du numéro de la note."
    )
    footnote_back_label = _a11y_label(
        "Retour depuis une note", "retour au texte", "Précédé du numéro de la note."
    )
    footnotes_list_label = _a11y_label(
        "Liste des notes de bas de page", "Notes de bas de page"
    )
    rating_label_singular = _a11y_label(
        "Note en étoiles (singulier)", "étoile", "Lu après le nombre : « 1 étoile »."
    )
    rating_label_plural = _a11y_label(
        "Note en étoiles (pluriel)", "étoiles", "Lu après le nombre : « 3 étoiles »."
    )

    # Carte
    view_mode_nav_label = _a11y_label(
        "Navigation entre les modes d'affichage", "Mode d'affichage"
    )
    view_mode_legend = _a11y_label(
        "Légende du choix carte ou liste",
        "Affichage des résultats",
        "Lue par les lecteurs d'écran, non affichée.",
    )
    digital_legend = _a11y_label(
        "Légende du choix en ligne ou à proximité",
        "Type de solution",
        "Lue par les lecteurs d'écran, non affichée.",
    )
    direction_legend = _a11y_label(
        "Légende du choix de l'objet",
        "Votre besoin",
        "Lue par les lecteurs d'écran, non affichée.",
    )
    actions_legend = _a11y_label(
        "Légende du groupe des actions",
        "Actions possibles",
        "Lue par les lecteurs d'écran, non affichée.",
    )
    labels_legend = _a11y_label(
        "Légende du groupe des labels",
        "Labels et certifications",
        "Lue par les lecteurs d'écran, non affichée.",
    )
    map_region_label = _a11y_label("Zone de la carte", "Carte des solutions")
    list_region_label = _a11y_label("Zone de la liste", "Liste des solutions")
    assistant_map_region_label = _a11y_label(
        "Zone de la carte d'une fiche produit", "Carte des lieux proposant ce geste"
    )
    map_title = _a11y_label("Nom de la carte", "Carte")
    map_zoom_in = _a11y_label("Bouton zoomer", "Zoomer")
    map_zoom_out = _a11y_label("Bouton dézoomer", "Dézoomer")
    map_attribution_toggle = _a11y_label("Bouton des crédits", "Crédits de la carte")
    map_feedback = _a11y_label(
        "Lien de signalement", "Signaler un problème sur la carte"
    )
    map_popup_close = _a11y_label("Fermeture d'une infobulle", "Fermer la fenêtre")
    list_table_caption = _a11y_label(
        "Titre du tableau du mode liste",
        "Liste des lieux et solutions correspondant à votre recherche",
        "Lu par les lecteurs d'écran, non affiché.",
    )
    list_table_fiche_header = _a11y_label(
        "En-tête de la colonne des fiches du mode liste",
        "Fiche",
        "Lu par les lecteurs d'écran, non affiché.",
    )
    list_empty_message = _a11y_label(
        "Message du mode liste sans résultat",
        "Nous n'avons pas trouvé de lieux pour votre recherche. "
        "Essayez avec une autre adresse ou avec d'autres filtres "
        "pour obtenir des résultats.",
        "Lu par les lecteurs d'écran, non affiché : texte de l'illustration.",
    )
    pagination_current_label = _a11y_label(
        "Page courante de la pagination",
        "Page {page} / {total}",
        "Remplace {page} par le numéro de la page et {total} par leur nombre.",
    )

    # Fiche d'un lieu
    acteur_close_label = _a11y_label("Bouton de fermeture de la fiche", "Fermer")
    acteur_tabs_label = _a11y_label(
        "Onglets de la fiche",
        "Informations détaillées de la solution",
        "Suivi de l'adresse du lieu.",
    )
    share_label = _a11y_label(
        "Bouton et liens de partage",
        "partager",
        "Lu par les lecteurs d'écran sur le bouton qui ouvre les liens de partage.",
    )

    # Formulaire
    formulaire_title = _a11y_label(
        "Titre de la page (masqué)", "Que faire de mes objets et déchets"
    )
    formulaire_results_label = _a11y_label(
        "Zone des résultats", "Résultats du formulaire"
    )
    update_search_label = _a11y_label(
        "Bouton de modification de la recherche", "Modifier ma recherche"
    )

    edit_handler = TabbedInterface(
        [
            ObjectList(
                [
                    FieldPanel("skiplink_content_label"),
                    FieldPanel("breadcrumb_label"),
                    FieldPanel("new_window_mention"),
                    FieldPanel("modal_close_label"),
                    FieldPanel("loading_label"),
                    FieldPanel("copy_label"),
                    FieldPanel("search_submit_label"),
                    FieldPanel("search_widget_label"),
                ],
                heading="Toutes les pages",
            ),
            ObjectList(
                [
                    FieldPanel("header_search_label"),
                    FieldPanel("home_link_label"),
                    FieldPanel("home_link_operators"),
                ],
                heading="En-tête",
            ),
            ObjectList([FieldPanel("footer_nav_label")], heading="Pied de page"),
            ObjectList([FieldPanel("home_search_label")], heading="Page d'accueil"),
            ObjectList(
                [FieldPanel("produit_state_tabs_label")], heading="Fiche produit"
            ),
            ObjectList(
                [
                    MultiFieldPanel(
                        [
                            FieldPanel("footnote_label"),
                            FieldPanel("footnote_back_label"),
                            FieldPanel("footnotes_list_label"),
                        ],
                        heading="Notes de bas de page",
                    ),
                    MultiFieldPanel(
                        [
                            FieldPanel("rating_label_singular"),
                            FieldPanel("rating_label_plural"),
                        ],
                        heading="Notes en étoiles",
                    ),
                ],
                heading="Contenu des pages",
            ),
            ObjectList(
                [
                    MultiFieldPanel(
                        [
                            FieldPanel("view_mode_nav_label"),
                            FieldPanel("view_mode_legend"),
                            FieldPanel("digital_legend"),
                            FieldPanel("direction_legend"),
                            FieldPanel("actions_legend"),
                            FieldPanel("labels_legend"),
                            FieldPanel("map_region_label"),
                            FieldPanel("list_region_label"),
                            FieldPanel("assistant_map_region_label"),
                        ],
                        heading="Zones",
                    ),
                    MultiFieldPanel(
                        [
                            FieldPanel("map_title"),
                            FieldPanel("map_zoom_in"),
                            FieldPanel("map_zoom_out"),
                            FieldPanel("map_attribution_toggle"),
                            FieldPanel("map_feedback"),
                            FieldPanel("map_popup_close"),
                        ],
                        heading="Contrôles de la carte",
                    ),
                    MultiFieldPanel(
                        [
                            FieldPanel("list_table_caption"),
                            FieldPanel("list_table_fiche_header"),
                            FieldPanel("list_empty_message"),
                            FieldPanel("pagination_current_label"),
                        ],
                        heading="Mode liste",
                    ),
                ],
                heading="Carte",
            ),
            ObjectList(
                [
                    FieldPanel("acteur_close_label"),
                    FieldPanel("acteur_tabs_label"),
                    FieldPanel("share_label"),
                ],
                heading="Fiche d'un lieu",
            ),
            ObjectList(
                [
                    FieldPanel("formulaire_title"),
                    FieldPanel("formulaire_results_label"),
                    FieldPanel("update_search_label"),
                ],
                heading="Formulaire",
            ),
        ]
    )

    class Meta:
        verbose_name = "Accessibilité"


@register_setting
class FormPageValidationSettings(BaseGenericSetting):
    form_page = models.ForeignKey(
        "wagtailcore.Page",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Sélectionnez la page de formulaire utilisée pour "
        " le formulaire de contact. Celle-ci doit avoir exactement 4 champs",
    )

    panels = [
        PageChooserPanel("form_page", "sites_conformes_forms.FormPage"),
    ]

    class Meta:
        verbose_name = "Paramètres des pages de formulaire"


DEFAULT_CONSENT_BANNER_TEXT = (
    "Nous mesurons la fréquentation de ce site de façon anonyme, sans cookie. "
    "Vous pouvez accepter ou refuser les cookies, ou les choisir un par un en "
    "personnalisant."
)
DEFAULT_CONSENT_MANDATORY_TEXT = (
    "Ce site utilise des cookies nécessaires à son bon fonctionnement. "
    "Ils ne peuvent pas être désactivés."
)
DEFAULT_CONSENT_POSTHOG_DESCRIPTION = (
    "Mesure d'audience. Sans ce cookie, l'identifiant anonyme de votre visite "
    "est effacé à la fermeture de l'onglet. Avec ce cookie, il est conservé "
    "jusqu'à six mois : nous comprenons mieux votre parcours d'une visite à "
    "l'autre, ce qui nous aide à améliorer le service."
)


@register_setting
class ConsentSettings(BaseGenericSetting):
    banner_text = models.TextField(
        "Texte du bandeau",
        default=DEFAULT_CONSENT_BANNER_TEXT,
        help_text="Affiché dans le bandeau de consentement, au-dessus des boutons.",
    )
    panel_text = models.TextField(
        "Texte du panneau de personnalisation",
        blank=True,
        default="",
        help_text="Facultatif. Affiché en tête du panneau « Personnaliser » et de "
        "« Gestion des cookies » dans le pied de page.",
    )
    mandatory_text = models.TextField(
        "Texte des cookies obligatoires",
        default=DEFAULT_CONSENT_MANDATORY_TEXT,
        help_text="Affiché dans le panneau, sur la ligne « Cookies obligatoires ».",
    )
    posthog_name = models.CharField(
        "Nom", max_length=100, default="PostHog", help_text="Nom du service affiché."
    )
    posthog_description = models.TextField(
        "À quoi sert ce cookie",
        default=DEFAULT_CONSENT_POSTHOG_DESCRIPTION,
        help_text="Affiché sous le nom du service dans le panneau.",
    )

    panels = [
        HelpPanel(
            "Le bandeau s'affiche si tarteaucitron est activé dans "
            "« Scripts personnalisés »."
        ),
        MultiFieldPanel(
            [
                FieldPanel("banner_text"),
                FieldPanel("panel_text"),
                FieldPanel("mandatory_text"),
            ],
            heading="Textes généraux",
        ),
        MultiFieldPanel(
            [FieldPanel("posthog_name"), FieldPanel("posthog_description")],
            heading="Cookie PostHog",
        ),
    ]

    class Meta:
        verbose_name = "Consentement aux cookies"

    def services(self) -> dict[str, dict[str, str]]:
        """Texts of each tarteaucitron service, by service key."""
        return {
            "posthogqf": {
                "name": self.posthog_name,
                "description": self.posthog_description,
            },
        }


@register_snippet
class ConversionImmediatePage(models.Model):
    """A page listed here converts the visitor (as in "visiteur orienté",
    our north star metric) as soon as they view it, instead of requiring a
    Produit page view or a map interaction (the usual conversion triggers).

    This is done using an extra django model because at the moment
    Sites Conformes does not allow us to add fields to existing page
    models.
    """

    page = models.OneToOneField(
        "wagtailcore.Page",
        on_delete=models.CASCADE,
        related_name="+",
    )

    panels = [PageChooserPanel("page")]

    def __str__(self):
        return self.page.title

    class Meta:
        verbose_name = "Page convertissant dès la visite"
        verbose_name_plural = "Pages convertissant dès la visite"

    @classmethod
    def converts_immediately(cls, page) -> bool:
        return cls.objects.filter(page_id=page.pk).exists()


@register_setting
class EmbedSettings(BaseGenericSetting):
    backlink_assistant = RichTextField(
        "Backlink de l'iframe de l'assistant", blank=True
    )
    backlink_carte = RichTextField("Backlink de l'iframe de la carte", blank=True)
    backlink_formulaire = RichTextField(
        "Backlink de l'iframe du formulaire", blank=True
    )

    panels = [
        MultiFieldPanel(
            [
                FieldPanel("backlink_assistant"),
                FieldPanel("backlink_carte"),
                FieldPanel("backlink_formulaire"),
                HelpPanel(
                    "Les backlink sont cachés pendant dix minutes.\n"
                    "Cela veut dire qu'une mise à jour du contenu ci-dessus "
                    "ne sera reflétée qu'après ce délai."
                ),
            ],
            heading="Backlink",
        )
    ]

    class Meta:
        verbose_name = "Réglage des iframes"
