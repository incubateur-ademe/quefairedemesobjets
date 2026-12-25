import re

from django import template
from django.template.context import Context
from django.utils.safestring import mark_safe

register = template.Library()

HEADING_PATTERN = re.compile(r"<(?P<slash>/?)h(?P<level>[1-6])\b")


@register.simple_tag(takes_context=True)
def url_remplace_params(context: Context, **kwargs):
    """
    COPY PASTED FROM https://github.com/numerique-gouv/django-dsfr/blob/064db1a8e98df0c07bfebf071b7a5b38e5706ac0/dsfr/templatetags/dsfr_tags.py
    We need a full absolute url instead of just a querystring
    """
    request = context["request"]
    query = request.GET.copy()

    for k in kwargs:
        query[k] = kwargs[k]

    # Build full absolute URL
    path = request.path
    query_string = query.urlencode()

    if query_string:
        return request.build_absolute_uri(f"{path}?{query_string}")
    return request.build_absolute_uri(path)


@register.simple_tag(takes_context=True)
def accordions_heading_tag(context: Context, blocks) -> str:
    """Accordion titles are h3, except when the accordions open the page body:
    they then sit directly under the page h1."""
    has_group_title = any(block.block_type == "title" for block in blocks)
    page_body = getattr(context.get("page"), "body", None)
    opens_page = bool(page_body) and page_body[0].value is blocks
    return "h2" if opens_page and not has_group_title else "h3"


@register.filter
def shift_headings(html: str, tag: str) -> str:
    """Re-level rich text headings so the highest one sits right under the tag."""
    html = str(html)
    levels = [int(match.group("level")) for match in HEADING_PATTERN.finditer(html)]
    if not levels:
        return mark_safe(html)  # noqa: S308
    offset = int(tag[1]) + 1 - min(levels)

    def shift(match: re.Match) -> str:
        level = min(int(match.group("level")) + offset, 6)
        return f"<{match.group('slash')}h{level}"

    return mark_safe(HEADING_PATTERN.sub(shift, html))  # noqa: S308


@register.simple_tag
def only_tiles(blocks) -> bool:
    """True when a stream holds tiles only: they are a list, not headings."""
    return len(blocks) > 0 and all(block.block_type == "tile" for block in blocks)
