from django import forms
from django.contrib.gis import forms as gis_forms

from core.widgets import NextAutocompleteInput


class SynonymeAutocompleteInput(NextAutocompleteInput):
    """Autocomplete widget for Synonyme objects."""

    search_view = "autocomplete_synonyme"
    limit = 5


class CarteAddressAutocompleteInput(NextAutocompleteInput):
    """combobox-autocomplete-list for the carte address search field.

    Proxies the BAN geocoding API server-side (see AutocompleteBanAddressView)
    and renders results as a server-rendered Turbo Frame listbox.

    Implements the W3C APG combobox-autocomplete-list pattern (RGAA 7.1, 7.3,
    11.10): the visible input carries role=combobox + aria-controls, the
    Turbo Frame's <ul> carries role=listbox, each result has role=option.
    """

    search_view = "qfdmo:autocomplete_address"
    limit = 5
    show_on_focus = True
    display_value = True


class AutoCompleteInput(forms.TextInput):
    # TODO: support an initial queryset that controls
    # the search view.
    template_name = "ui/forms/widgets/autocomplete.html"

    def __init__(
        self, attrs=None, data_controller="autocomplete", template_name=None, **kwargs
    ):
        self.data_controller = data_controller

        super().__init__(attrs=attrs, **kwargs)
        if template_name is not None:
            self.template_name = template_name

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        context["widget"]["data_controller"] = self.data_controller
        return context


class CustomOSMWidget(gis_forms.BaseGeometryWidget):
    # This widget is inspired from OSMWidget in django.contrib.gis.forms.widgets
    # but the SRID manipulation in geodjango breaks our implementation because the
    # raw coordinates displayed are in the wrong system, hence the partial rewrite
    # instead of inheritance.
    template_name = "admin/custom-openlayers-with-search.html"

    default_lon = 2.213749
    default_lat = 46.227638
    default_zoom = 5
    dataset_epsg = "EPSG:4326"
    map_epsg = "EPSG:3857"
    display_raw = True

    class Media:
        css = {
            "all": (
                "https://cdn.jsdelivr.net/npm/ol@v7.2.2/ol.css",
                "gis/css/ol3.css",
            )
        }
        js = (
            "https://cdn.jsdelivr.net/npm/ol@v7.2.2/dist/ol.js",
            "admin-map-widget.js",
        )

    def __init__(self, attrs=None):
        super().__init__(attrs)

        for key in (
            "dataset_epsg",
            "map_epsg",
            "default_zoom",
            "default_lat",
            "default_lon",
            "display_raw",
        ):
            self.attrs[key] = getattr(self, key)
        if attrs:
            self.attrs.update(attrs)

    def serialize(self, value):
        return value.json if value else ""
