import logging
from typing import NamedTuple, override

from django.contrib.gis.db import models
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.utils.functional import cached_property
from modelcluster.contrib.taggit import ClusterTaggableManager
from modelcluster.fields import ParentalManyToManyField
from modelsearch import index

from sites_conformes.core.abstract import SitesFacilesBasePage
from sites_conformes.core.blocks.badges_tags import badge_level_choices
from sites_conformes.core.models import AbstractContentPage
from taggit.models import ItemBase, TagBase, TaggedItemBase
from wagtail.admin.forms import WagtailAdminPageForm
from wagtail.admin.panels import (
    FieldPanel,
    FieldRowPanel,
    HelpPanel,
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

from qfdmd.blocks import STREAMFIELD_COMMON_BLOCKS, DecorativeImageBlock
from qfdmd.utils import see_more_button
from search.constants import SEARCH_TAG_HELP_TEXT
from search.models import SearchTerm

from . import forms as qfdmd_forms

logger = logging.getLogger(__name__)

# Slug of the ProduitIndexPage hosting the pages automatically migrated from
# legacy Produit records. Mirrors the historic /dechet/<slug>/ URLs so
# migrated pages keep their public URL, served by Wagtail.
LEGACY_PRODUIT_INDEX_SLUG = "dechet"
# Index page hosting the hand-made produit pages; finalized migrations move there.
CATEGORIES_INDEX_SLUG = "categories"

# Fields of the removed legacy Produit model, kept as a read-only archive on
# ProduitPage (prefixed with legacy_).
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

    # Raw copy (read-only in the admin) of the removed qfdmd.Produit fields, kept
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
        FieldPanel("commentaire"),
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
            LegacyProduitObjectList(legacy_produit_panels, heading="Produit legacy"),
            ObjectList(Page.promote_panels, heading="Promotion (SEO)"),
            ObjectList(Page.settings_panels, heading="Paramètres"),
        ],
    )

    search_fields = Page.search_fields + [
        index.SearchField("title", boost=10),
    ]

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


@register_snippet
class Lien(models.Model):
    titre_du_lien = models.CharField(blank=True, unique=True, help_text="Titre du lien")
    url = models.URLField(blank=True, help_text="URL", max_length=300)
    description = models.TextField(blank=True, help_text="Description")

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
