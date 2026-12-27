import re

import pytest
from django.template import Context, Template
from django.test import RequestFactory

from qfdmd.footnotes import make_footnotes_accessible
from qfdmd.models import AccessibilitySettings

LABELS = {
    "call_label": "Note de bas de page",
    "back_label": "retour au texte",
    "list_label": "Notes de bas de page",
}

HTML = (
    '<p>Texte (<a href="#sources">1</a>) et (<a href="#sources">1</a>).</p>'
    '<div id="sources"></div>'
    '<p><b>Sources :</b></p><p>(1) <a href="https://example.org">Source</a></p>'
)

# Excerpts of /categories/poeles-et-casseroles/: call 1 is a recognised call,
# call 2 is written ``<a>(2)</a>`` and is not.
POELES_ET_CASSEROLES_HTML = (
    '<p class="fr-callout__text" data-block-key="01ka1">grâce au recyclage de '
    'l’aluminium par rapport à sa production. (<a href="#sources">1</a>)</p>'
    '<p data-block-key="6v3bo">ce qui explique l’attention portée à leur usage. '
    '<a href="#sources">(2)</a></p>'
    '<div id="sources"></div>'
    '<div class="fr-container cmsfr-block-paragraph">'
    '<p data-block-key="32reb"><b>Sources pour les chiffres clés et FAQ :</b></p>'
    '<p data-block-key="4vq97">(1) <a href="https://www.info.gouv.fr/actualite/'
    'recyclage-connaissez-vous-bien-les-regles">INFO.GOUV - Recyclage : '
    "connaissez-vous bien les règles ?</a></p>"
    '<p data-block-key="5nain">(2) <a href="https://www.anses.fr/fr/content/'
    'pfas-substances-chimiques-persistantes">ANSES - PFAS : des substances '
    "chimiques très persistantes</a></p></div>"
)

# Excerpt of /categories/medicaments/: each note is a paragraph wholly inside a link.
MEDICAMENTS_HTML = (
    '<p>Texte <a href="#sources">1</a> et <a href="#sources">2</a>.</p>'
    '<div id="sources"></div>'
    '<div class="fr-container cmsfr-block-paragraph">'
    '<p data-block-key="8cd8p"><b>Sources pour les chiffres clés :</b></p>'
    '<p data-block-key="cvcln"><a href="https://www.legifrance.gouv.fr/codes/'
    'article_lc/LEGIARTI000018652359">(1) LEGIFRANCE - Code de la santé publique'
    "</a></p>"
    '<p data-block-key="bmnae"><a href="https://www.oecd.org/essentiel.pdf">(2) '
    "OCDE - Médicaments non utilisés ou périmés en 2018</a></p></div>"
)

# Excerpt of /categories/gros-electromenager/: notes are list items inside a link.
GROS_ELECTROMENAGER_HTML = (
    '<p>Texte <a href="#sources">1</a> et <a href="#sources">2</a>.</p>'
    '<div id="sources"></div>'
    '<p data-block-key="2rrbe"><b>Sources pour les chiffres clés :</b></p>'
    '<ul><li data-block-key="fkrl5"><a href="https://www.ecologie.gouv.fr/'
    'fiche.pdf">(1) ECOLOGIE.GOUV - Bonus Réparation</a></li>'
    '<li data-block-key="d05e2"><a href="https://librairie.ademe.fr/5356.html">'
    "(2) ADEME - Comment améliorer l'utilisation ?</a></li></ul>"
)

# Excerpt of /fiches/creme-solaire: call 1 points to an editor preview URL, so only
# note 2 has a call.
CREME_SOLAIRE_HTML = (
    '<p>Texte <a href="https://example.org/cms/pages/485/edit/preview/#sources">'
    '(1)</a> et <a href="#sources">(2)</a>.</p>'
    '<p data-block-key="k55d"><a href="https://www.unep.org/story">(1) UNEP</a></p>'
    '<p data-block-key="6r83c"><a href="https://ofb.gouv.fr/cp.pdf">(2) OFB</a></p>'
)


class TestMakeFootnotesAccessible:
    def test_rewrites_calls_and_notes(self):
        result = make_footnotes_accessible(HTML, **LABELS)

        assert 'id="appel-note-1"' in result
        assert 'id="appel-note-1-2"' in result
        assert 'aria-describedby="note-1"' in result
        assert '<li id="note-1" tabindex="-1">' in result
        assert 'aria-label="[1] retour au texte">[1]</a>' in result

    def test_leaves_unmatched_numbers_untouched(self):
        html = '<p><a href="#sources">2</a></p><p>(1) Note</p>'

        assert make_footnotes_accessible(html, **LABELS) == html

    def test_rewrites_a_call_written_with_parentheses_in_the_link(self):
        result = make_footnotes_accessible(POELES_ET_CASSEROLES_HTML, **LABELS)

        assert 'id="appel-note-2"' in result
        assert '<li id="note-2" tabindex="-1">' in result
        assert '<a href="#sources">(2)</a>' not in result

    def test_rewrites_a_call_with_a_double_hash(self):
        html = '<p>Texte <a href="##sources">1</a></p><p>(1) Note</p>'

        assert 'href="#note-1"' in make_footnotes_accessible(html, **LABELS)

    def test_rewrites_only_the_notes_that_have_a_call(self):
        html = '<p>Texte <a href="#sources">1</a></p><p>(1) Note</p><p>(2) Autre</p>'

        result = make_footnotes_accessible(html, **LABELS)

        assert '<li id="note-1" tabindex="-1">' in result
        assert result.endswith("</ol><p>(2) Autre</p>")

    def test_every_rewritten_call_has_a_target(self):
        result = make_footnotes_accessible(POELES_ET_CASSEROLES_HTML, **LABELS)

        targets = set(re.findall(r'href="#(note-\d+)"', result))
        ids = set(re.findall(r'id="(note-\d+)"', result))
        assert targets <= ids

    def test_splits_notes_separated_by_a_line_break(self):
        html = (
            '<p>A <a href="#sources">1</a> B <a href="#sources">(2)</a></p>'
            '<p data-block-key="x">(1) <a href="https://a.example">A</a><br/>'
            '(2) <a href="https://b.example">B</a></p>'
        )

        result = make_footnotes_accessible(html, **LABELS)

        assert '<li id="note-1" tabindex="-1">' in result
        assert '<li id="note-2" tabindex="-1">' in result
        assert "<br/>(2)" not in result
        assert result.count("<li ") == 2

    def test_keeps_a_line_break_that_is_not_followed_by_a_note(self):
        html = (
            '<p>A <a href="#sources">1</a></p>' "<p>(1) Note<br/>suite de la note</p>"
        )

        result = make_footnotes_accessible(html, **LABELS)

        assert "Note<br/>suite de la note</li>" in result

    def test_back_link_targets_the_first_call_outside_a_collapsed_accordion(self):
        html = (
            '<div class="fr-collapse" id="acc"><p>A <a href="#sources">1</a></p></div>'
            '<p>B <a href="#sources">1</a></p>'
            "<p>(1) Note</p>"
        )

        result = make_footnotes_accessible(html, **LABELS)

        assert 'href="#appel-note-1-2"' in result.split("<li")[1]

    def test_back_link_targets_the_first_call_when_all_are_collapsed(self):
        html = (
            '<div class="fr-collapse"><p>A <a href="#sources">1</a></p>'
            '<p>B <a href="#sources">1</a></p></div>'
            "<p>(1) Note</p>"
        )

        result = make_footnotes_accessible(html, **LABELS)

        assert 'href="#appel-note-1"' in result.split("<li")[1]

    def test_rewrites_notes_written_as_a_paragraph_inside_a_link(self):
        result = make_footnotes_accessible(MEDICAMENTS_HTML, **LABELS)

        assert '<li id="note-1" tabindex="-1">' in result
        assert '<li id="note-2" tabindex="-1">' in result
        assert (
            '<a href="https://www.oecd.org/essentiel.pdf">OCDE - Médicaments non '
            "utilisés ou périmés en 2018</a></li>"
        ) in result
        assert "(1)" not in result
        assert result.count("<ol ") == 1

    def test_rewrites_notes_written_as_list_items_inside_a_link(self):
        result = make_footnotes_accessible(GROS_ELECTROMENAGER_HTML, **LABELS)

        assert '<li id="note-1" tabindex="-1">' in result
        assert '<li id="note-2" tabindex="-1">' in result
        assert '<a href="https://librairie.ademe.fr/5356.html">ADEME' in result
        assert "<ul>" not in result
        assert result.count("<ol ") == 1

    def test_leaves_a_linked_note_without_recognised_call_untouched(self):
        result = make_footnotes_accessible(CREME_SOLAIRE_HTML, **LABELS)

        assert '<li id="note-2" tabindex="-1">' in result
        assert '<a href="https://www.unep.org/story">(1) UNEP</a>' in result
        assert "#note-1" not in result
        assert 'id="note-1"' not in result

    def test_leaves_a_list_that_is_not_only_notes_untouched(self):
        html = (
            '<p>Texte <a href="#sources">1</a></p>'
            '<ul><li><a href="https://a.example">(1) A</a></li><li>Autre</li></ul>'
        )

        assert make_footnotes_accessible(html, **LABELS) == html

    def test_leaves_plain_html_untouched(self):
        html = '<p>Rien <a href="#haut">ici</a></p>'

        assert make_footnotes_accessible(html, **LABELS) == html


@pytest.mark.django_db
def test_footnotes_tag_reads_labels_from_settings():
    AccessibilitySettings.objects.create(
        footnote_label="Renvoi",
        footnote_back_label="revenir",
        footnotes_list_label="Renvois",
    )
    template = Template(
        "{% load qfdmd_tags %}{% footnotes %}" + HTML + "{% endfootnotes %}"
    )

    result = template.render(Context({"request": RequestFactory().get("/")}))

    assert 'aria-label="Renvoi 1"' in result
    assert 'aria-label="[1] revenir"' in result
    assert 'aria-label="Renvois"' in result
