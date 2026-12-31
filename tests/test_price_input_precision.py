"""Price fields must let the browser submit four-decimal amounts (#616)."""

import pytest
from homeassistant.helpers.selector import NumberSelector

from custom_components.electricity_pro.config_flow import _supplier_schema
from custom_components.electricity_pro.grid_config import grid_schema
from custom_components.electricity_pro.insight_config import insight_schema

INSIGHTS = {"good_price_mode": "adaptive", "adaptive_target_percentile": 25}
NORD_POOL = {"forecast_nordpool_config_entry": "entry"}


@pytest.mark.parametrize(
    ("schema", "fields"),
    [
        (grid_schema("constant"), ("grid_fee_per_kwh", "energy_tax_per_kwh")),
        (
            grid_schema("time_of_use"),
            ("grid_fee_per_kwh", "grid_fee_high_per_kwh", "energy_tax_per_kwh"),
        ),
        (insight_schema(INSIGHTS), ("good_price_threshold", "adaptive_price_ceiling")),
        (_supplier_schema(None, NORD_POOL, True), ("supplier_markup_per_kwh",)),
    ],
)
def test_price_fields_have_no_decimal_limit(schema, fields):
    """Home Assistant only enforces the step in the browser, so check it here."""
    selectors = {marker.schema: value for marker, value in schema.schema.items()}
    for field in fields:
        assert isinstance(selectors[field], NumberSelector)
        assert selectors[field].config["step"] == "any"
        assert selectors[field](0.4525) == 0.4525
