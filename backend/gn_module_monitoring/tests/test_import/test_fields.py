import pytest

from gn_module_monitoring.command.imports.fields import (
    determine_field_type,
    values_field_type,
)


@pytest.mark.parametrize(
    "field_data, expected",
    [
        # datalist with a list of values: type deduced from the values
        ({"type_widget": "datalist", "values": [{"label": "Nord", "value": "N"}]}, "varchar"),
        ({"type_widget": "datalist", "values": ["Absence", "Abondante"]}, "varchar"),
        ({"type_widget": "datalist", "values": [{"label": "Un", "value": 1}, 2]}, "integer"),
        ({"type_widget": "datalist", "values": [{"label": "0.25", "value": 0.25}, 4]}, "number"),
        (
            {"type_widget": "datalist", "multiple": True, "values": ["Par plaques", "Directe"]},
            "varchar[]",
        ),
        ({"type_widget": "datalist", "multiple": True, "values": [1, 2]}, "integer[]"),
        # decimals in a multiple field: no number[] in the import, kept as text
        ({"type_widget": "datalist", "multiple": True, "values": [0.5, 1]}, "varchar[]"),
        # datalist fed by an API (nomenclatures, users...): unchanged
        ({"type_widget": "datalist", "api": "nomenclatures/nomenclature/STADE_VIE"}, "integer"),
        # type_util takes precedence over the values
        ({"type_widget": "datalist", "type_util": "taxonomy", "values": ["a"]}, "integer"),
        # other widgets: unchanged
        ({"type_widget": "text"}, "varchar"),
        ({"type_widget": "number"}, "integer"),
        ({"type_widget": "select", "values": [1, 2]}, "varchar"),
    ],
)
def test_determine_field_type(field_data, expected):
    assert determine_field_type(field_data) == expected


@pytest.mark.parametrize(
    "values, multiple, expected",
    [
        ([1, 2, 3], False, "integer"),
        ([{"value": 1}, {"value": 2}], False, "integer"),
        ([0.25, 4, 16], False, "number"),
        ([0.25, 4], True, "varchar"),
        (["1", "2"], False, "varchar"),  # numeric strings are stored as strings
        ([True, False], False, "varchar"),  # booleans are not integers
        ([1, "a"], False, "varchar"),
        ([{"label": "Aucun", "value": None}, 1], False, "integer"),  # None ignored
        ([], False, "varchar"),
    ],
)
def test_values_field_type(values, multiple, expected):
    assert values_field_type(values, multiple) == expected
