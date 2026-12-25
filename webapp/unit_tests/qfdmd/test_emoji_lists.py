from wagtail.rich_text import RichText

from qfdmd.emoji_lists import make_bullet_paragraphs_lists


def test_consecutive_paragraphs_with_same_marker_become_a_list():
    html = (
        '<p class="fr-card__desc" data-block-key="a">✅ Épluchures.</p>'
        '<p class="fr-card__desc" data-block-key="b">✅ Pain.</p>'
    )

    assert make_bullet_paragraphs_lists(html) == (
        '<ul class="fr-raw-list fr-card__desc">'
        '<li data-block-key="a">✅ Épluchures.</li>'
        '<li data-block-key="b">✅ Pain.</li>'
        "</ul>"
    )


def test_marker_wrapped_in_bold_and_with_variation_selector_is_grouped():
    html = (
        "<p><b>‼️</b> <b>Huiles</b> usagées.</p>\n"
        "<p>‼️ <b>Déchets</b> non alimentaires.</p>"
        "<p><b>‼️ Lombricomposteur</b> : attention.</p>"
    )

    result = make_bullet_paragraphs_lists(html)

    assert result.count("<li") == 3
    assert result.startswith('<ul class="fr-raw-list">')
    assert result.endswith("</ul>")


def test_single_marked_paragraph_is_left_alone():
    html = "<p>👉 Retrouvez la vidéo.</p><p>✅ Un seul.</p>"

    assert make_bullet_paragraphs_lists(html) == html


def test_different_markers_are_not_merged():
    html = "<p>✅ Oui.</p><p>🟠 Peut-être.</p>"

    assert make_bullet_paragraphs_lists(html) == html


def test_paragraph_between_two_runs_splits_them():
    html = "<p>✅ A.</p><p>✅ B.</p><p>Texte.</p><p>✅ C.</p><p>✅ D.</p>"

    result = make_bullet_paragraphs_lists(html)

    assert result.count("<ul") == 2
    assert "<p>Texte.</p>" in result


def test_unmarked_paragraphs_are_untouched():
    html = "<p>Texte</p><p>- Tiret</p>"

    assert make_bullet_paragraphs_lists(html) == html


def test_consecutive_paragraphs_starting_with_a_dash_become_a_list():
    html = '<p data-block-key="a">- Amiante.</p><p data-block-key="b">- Fibro.</p>'

    assert make_bullet_paragraphs_lists(html) == (
        '<ul class="fr-raw-list">'
        '<li data-block-key="a">- Amiante.</li>'
        '<li data-block-key="b">- Fibro.</li>'
        "</ul>"
    )


def test_en_dash_paragraphs_become_a_list():
    html = "<p>– A.</p><p>– B.</p>"

    assert make_bullet_paragraphs_lists(html).startswith('<ul class="fr-raw-list">')


def test_dash_without_a_following_space_is_not_a_marker():
    html = "<p>-5 °C la nuit.</p><p>-10 °C en hiver.</p><p>–A</p><p>–B</p>"

    assert make_bullet_paragraphs_lists(html) == html


def test_hyphen_and_en_dash_are_not_merged():
    html = "<p>- A.</p><p>– B.</p>"

    assert make_bullet_paragraphs_lists(html) == html


def test_dash_followed_by_an_opening_tag_is_a_marker():
    html = (
        '<p class="fr-card__desc" data-block-key="a">- <b>Apporter.</b></p>'
        '<p class="fr-card__desc" data-block-key="b">-<b> Donner</b> vos lunettes.</p>'
        '<p class="fr-card__desc" data-block-key="c">-<strong>Revendre</strong>.</p>'
    )

    result = make_bullet_paragraphs_lists(html)

    assert result.count("<li") == 3
    assert result.startswith('<ul class="fr-raw-list fr-card__desc">')


def test_dash_followed_by_a_tag_then_a_digit_is_not_a_marker():
    html = "<p>-<b>5</b> °C la nuit.</p><p>-<b>10</b> °C en hiver.</p>"

    assert make_bullet_paragraphs_lists(html) == html


def test_paragraphs_whose_emoji_is_hidden_from_screen_readers_become_a_list():
    html = str(RichText("<p>➡️ <b>Donner</b> : asso.</p><p>➡️ <b>Vendre</b>.</p>"))
    assert 'aria-hidden="true"' in html

    result = make_bullet_paragraphs_lists(html)

    assert result.count("<li") == 2
    assert result.count('aria-hidden="true"') == 2
    assert "<p" not in result
