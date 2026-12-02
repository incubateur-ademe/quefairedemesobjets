"""Objets of the carte filter and of the formulaire: the search terms of a
fiche (its title and its synonymes de recherche), standing for the
sous-catégories of that fiche."""

import unidecode
from django.contrib.postgres.lookups import Unaccent
from django.contrib.postgres.search import TrigramWordDistance
from django.db.models import Q, QuerySet
from django.db.models.functions import Coalesce, Length, Lower

from qfdmd.models import ProduitPage
from qfdmo.models import SousCategorieObjet
from search.models import SearchTerm


def _objets() -> QuerySet[SearchTerm]:
    return SearchTerm.objects.annotate(
        nom=Coalesce("searchtag__name", "produitpagesearchterm__searchable_title"),
        fiche_id=Coalesce(
            "searchtag__tagged_produit_page__content_object_id",
            "produitpagesearchterm__produit_page_id",
        ),
    )


def suggest_objets(
    query: str, limit: int, only_reemploi: bool = False
) -> list[SearchTerm]:
    """The objets closest to `query`, closest then shortest name first, each
    with its `nom` and its `premiere_sous_categorie`."""
    fiches = ProduitPage.objects.filter(live=True, sous_categorie_objet__isnull=False)
    if only_reemploi:
        fiches = fiches.filter(sous_categorie_objet__reemploi_possible=True)
    objets = list(
        _objets()
        .filter(disabled=False, fiche_id__in=fiches.values("pk"))
        .annotate(
            distance=TrigramWordDistance(
                unidecode.unidecode(query), Unaccent(Lower("nom"))
            ),
            length=Length("nom"),
        )
        .order_by("distance", "length", "id")[:limit]
    )

    premieres: dict[int, SousCategorieObjet] = {}
    for lien in (
        ProduitPage.sous_categorie_objet.through.objects.filter(
            produitpage_id__in=[objet.fiche_id for objet in objets]
        )
        .select_related("souscategorieobjet")
        .order_by("souscategorieobjet__libelle")
    ):
        premieres.setdefault(lien.produitpage_id, lien.souscategorieobjet)
    for objet in objets:
        objet.premiere_sous_categorie = premieres[objet.fiche_id]
    return objets


def sous_categorie_ids_of(objet_id) -> list[int]:
    """Sous-catégories of the fiche behind an objet id. Links shared before the
    legacy synonymes were removed carry a synonyme id: it still resolves."""
    if not str(objet_id).isdigit():
        return []
    objet = (
        _objets()
        .filter(Q(id=objet_id) | Q(legacy_synonyme_ids__contains=[int(objet_id)]))
        .first()
    )
    if objet is None:
        return []
    return list(
        SousCategorieObjet.objects.filter(
            produit_pages=objet.fiche_id, produit_pages__live=True
        ).values_list("id", flat=True)
    )
