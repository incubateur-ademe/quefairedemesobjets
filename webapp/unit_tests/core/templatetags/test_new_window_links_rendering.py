from types import SimpleNamespace

from django.template import Context, Template
from django.template.loader import render_to_string


def test_link_component_title_has_the_mention_without_request(db):
    lien = SimpleNamespace(
        url="https://a.fr", titre_du_lien="Ecomaison", description=""
    )

    html = render_to_string("ui/components/lien/lien.html", {"lien": lien})

    assert 'title="Ecomaison - nouvelle fenêtre"' in html


def test_layout_announces_new_window_links_of_the_main_content(rf, db):
    template = Template(
        '{% extends "ui/layout/quefaire.html" %}{% block main %}'
        '<a href="https://a.fr" target="_blank">Un lien</a>{% endblock main %}'
    )

    html = template.render(Context({"request": rf.get("/")}))

    assert 'title="Un lien - nouvelle fenêtre"' in html
