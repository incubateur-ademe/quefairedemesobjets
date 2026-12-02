from django.db import migrations

TAG_MAX_LENGTH = 100


def tag_name(nom: str) -> str:
    # Taggit splits tag names on commas in the admin.
    return nom.replace(", ", "\uff0c").replace(",", "\uff0c")[:TAG_MAX_LENGTH]


def replacement_pages(apps) -> dict[int, int]:
    """Synonyme id → id of the page replacing its legacy fiche: its own
    redirection first, then its produit's, then the page its produit was
    migrated to. A page a synonyme is excluded from never replaces it."""
    Page = apps.get_model("wagtailcore", "Page")
    Synonyme = apps.get_model("qfdmd", "Synonyme")
    Produit = apps.get_model("qfdmd", "Produit")
    direct = dict(
        apps.get_model("qfdmd", "LegacyIntermediateSynonymePage").objects.values_list(
            "synonyme_id", "page_id"
        )
    )
    by_produit = dict(
        apps.get_model("qfdmd", "LegacyIntermediateProduitPage").objects.values_list(
            "produit_id", "page_id"
        )
    )
    excluded = dict(
        apps.get_model(
            "qfdmd", "LegacyIntermediateProduitPageSynonymeExclusion"
        ).objects.values_list("synonyme_id", "page_id")
    )
    live_pages = set(Page.objects.filter(live=True).values_list("pk", flat=True))
    migrated = {
        produit_id: page_id
        for produit_id, page_id in Produit.objects.filter(
            legacy_imported_as_produit_page__isnull=False
        ).values_list("pk", "legacy_imported_as_produit_page_id")
        if page_id in live_pages
    }

    pages = {}
    for synonyme_id, produit_id in Synonyme.objects.order_by().values_list(
        "searchterm_ptr_id", "produit_id"
    ):
        candidates = [
            direct.get(synonyme_id),
            *(
                page_id
                for page_id in (by_produit.get(produit_id), migrated.get(produit_id))
                if page_id != excluded.get(synonyme_id)
            ),
        ]
        if page_id := next((c for c in candidates if c), None):
            pages[synonyme_id] = page_id
    return pages


def create_redirects(apps, pages: dict[int, int]) -> None:
    """/dechet/<slug>/ keeps leading to the page that replaced the fiche."""
    Page = apps.get_model("wagtailcore", "Page")
    Redirect = apps.get_model("wagtailredirects", "Redirect")
    Synonyme = apps.get_model("qfdmd", "Synonyme")
    url_paths = dict(
        Page.objects.filter(pk__in=pages.values()).values_list("pk", "url_path")
    )
    for synonyme_id, slug in (
        Synonyme.objects.order_by()
        .filter(searchterm_ptr_id__in=pages)
        .values_list("searchterm_ptr_id", "slug")
    ):
        page_id = pages[synonyme_id]
        if not slug or url_paths[page_id].endswith(f"/dechet/{slug}/"):
            continue
        Redirect.objects.get_or_create(
            old_path=f"/dechet/{slug}",
            site=None,
            defaults={"redirect_page_id": page_id, "is_permanent": False},
        )


def convert_to_search_tags(apps, pages: dict[int, int]) -> list[int]:
    """Enabled synonymes never imported as a search tag become one on their
    fiche, so they stay findable. Returns the ids of the created tags."""
    ProduitPage = apps.get_model("qfdmd", "ProduitPage")
    ProduitPageSearchTerm = apps.get_model("qfdmd", "ProduitPageSearchTerm")
    SearchTag = apps.get_model("qfdmd", "SearchTag")
    Synonyme = apps.get_model("qfdmd", "Synonyme")
    TaggedSearchTag = apps.get_model("qfdmd", "TaggedSearchTag")

    live_fiches = set(
        ProduitPage.objects.filter(live=True).values_list("pk", flat=True)
    )
    titles = {
        page_id: (title or "").lower()
        for page_id, title in ProduitPageSearchTerm.objects.values_list(
            "produit_page_id", "searchable_title"
        )
    }
    created = []
    # In migration state Synonyme is not a SearchTerm child: its parent fields
    # are reached through `searchterm_ptr`, and its ordering is stale.
    for synonyme_id, nom, slug, search_variants in (
        Synonyme.objects.order_by()
        .filter(
            searchterm_ptr__disabled=False,
            imported_as_search_tag__isnull=True,
            legacy_imported_as_search_tag__isnull=True,
        )
        .values_list(
            "searchterm_ptr_id", "nom", "slug", "searchterm_ptr__search_variants"
        )
    ):
        page_id = pages.get(synonyme_id)
        name = tag_name(nom)
        slug = (slug or "")[:TAG_MAX_LENGTH]
        if (
            page_id not in live_fiches
            or not slug
            or name.lower() == titles.get(page_id)
            or SearchTag.objects.filter(name__iexact=name).exists()
            or SearchTag.objects.filter(slug=slug).exists()
        ):
            continue
        tag = SearchTag.objects.create(
            name=name,
            slug=slug,
            search_variants=search_variants,
        )
        TaggedSearchTag.objects.create(tag=tag, content_object_id=page_id)
        created.append(tag.pk)
    return created


def remember_legacy_ids(apps, pages: dict[int, int]) -> None:
    """Carte links shared before this migration carry a synonyme id: the
    search term standing for a synonyme remembers it. That term is the search
    tag the synonyme was imported as, else the tag bearing its name, else the
    title of the fiche that replaced it."""
    ProduitPageSearchTerm = apps.get_model("qfdmd", "ProduitPageSearchTerm")
    SearchTag = apps.get_model("qfdmd", "SearchTag")
    SearchTerm = apps.get_model("search", "SearchTerm")
    Synonyme = apps.get_model("qfdmd", "Synonyme")

    # A tag taken off its fiche stands for nothing anymore.
    tags = SearchTag.objects.filter(tagged_produit_page__isnull=False)
    tag_ids = set(tags.values_list("searchterm_ptr_id", flat=True))
    tags_by_name = {
        name.lower(): pk for pk, name in tags.values_list("searchterm_ptr_id", "name")
    }
    titles_by_page = dict(
        ProduitPageSearchTerm.objects.values_list(
            "produit_page_id", "searchterm_ptr_id"
        )
    )
    synonymes_by_term: dict[int, list[int]] = {}
    for synonyme_id, nom, imported, legacy_imported in (
        Synonyme.objects.order_by()
        .values_list(
            "searchterm_ptr_id",
            "nom",
            "imported_as_search_tag_id",
            "legacy_imported_as_search_tag_id",
        )
        .order_by("searchterm_ptr_id")
    ):
        term_id = (
            (imported if imported in tag_ids else None)
            or (legacy_imported if legacy_imported in tag_ids else None)
            or tags_by_name.get(tag_name(nom).lower())
            or titles_by_page.get(pages.get(synonyme_id))
        )
        if term_id:
            synonymes_by_term.setdefault(term_id, []).append(synonyme_id)
    for term_id, synonyme_ids in synonymes_by_term.items():
        SearchTerm.objects.filter(pk=term_id).update(legacy_synonyme_ids=synonyme_ids)


def index_search_tags(tag_ids: list[int]) -> None:
    # The index is only written by the live models.
    from modelsearch.index import insert_or_update_object

    from qfdmd.models import SearchTag

    for tag in SearchTag.objects.filter(pk__in=tag_ids):
        insert_or_update_object(tag)


def replace_synonymes(apps, schema_editor):
    Synonyme = apps.get_model("qfdmd", "Synonyme")
    if not Synonyme.objects.order_by().exists():
        return

    pages = replacement_pages(apps)
    create_redirects(apps, pages)
    if tag_ids := convert_to_search_tags(apps, pages):
        index_search_tags(tag_ids)
    remember_legacy_ids(apps, pages)
    # Dropping the Synonyme table would leave its SearchTerm rows behind. In
    # SQL: the stale ordering of Synonyme breaks the ORM cascade.
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("""
            DELETE FROM qfdmd_legacyintermediatesynonymepage;
            DELETE FROM qfdmd_legacyintermediateproduitpagesynonymeexclusion;
            UPDATE qfdmd_searchtag SET legacy_existing_synonyme_id = NULL;
            WITH removed AS (
                DELETE FROM qfdmd_synonyme RETURNING searchterm_ptr_id
            )
            DELETE FROM search_searchterm
            WHERE id IN (SELECT searchterm_ptr_id FROM removed);
            """)


class Migration(migrations.Migration):
    dependencies = [
        ("qfdmd", "0094_lieudedepot_and_consignes_block"),
        ("qfdmo", "0194_remove_souscategorieobjet_afficher_fields"),
        ("search", "0003_searchterm_legacy_synonyme_ids"),
        ("wagtailcore", "0097_baselogentry_uuid_action_timestamp_indexes"),
        ("wagtailredirects", "0008_add_verbose_name_plural"),
    ]

    operations = [
        migrations.RunPython(replace_synonymes, migrations.RunPython.noop),
    ]
