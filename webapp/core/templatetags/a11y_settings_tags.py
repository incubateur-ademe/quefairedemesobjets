from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def a11y_label(context, name, **values):
    """Label from the "Accessibilité" Wagtail setting, also for templates
    rendered without a request. Placeholders such as {page} are replaced by
    the keyword arguments."""
    from qfdmd.models import AccessibilitySettings

    settings = AccessibilitySettings.load(request_or_site=context.get("request"))
    label = getattr(settings, name)
    for key, value in values.items():
        label = label.replace("{" + key + "}", str(value))
    return label
