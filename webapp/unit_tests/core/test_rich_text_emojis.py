from wagtail.rich_text import RichText


def test_rich_text_emojis_are_hidden_from_assistive_technologies():
    html = str(RichText("<p>Bravo 🎉</p>"))

    assert '<span aria-hidden="true"' in html
    assert "🎉</span>" in html
