from qfdmo.geo_api import bbox_from_list_of_geojson


def _square(west: float, south: float, east: float, north: float) -> dict:
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [west, south],
                [east, south],
                [east, north],
                [west, north],
                [west, south],
            ]
        ],
    }


def test_bbox_from_list_of_geojson_covers_every_contour():
    # Contours come from geo.api.gouv.fr as parsed JSON, hence dicts
    contours = [_square(0, 0, 1, 1), _square(2, 3, 4, 5)]

    assert bbox_from_list_of_geojson(contours) == (0.0, 0.0, 4.0, 5.0)
