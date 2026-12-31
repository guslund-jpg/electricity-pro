"""Constants for Electricity Pro."""

from typing import Final

from homeassistant.const import Platform

from .good_time import (
    GOOD_PRICE_MODE_ADAPTIVE as GOOD_PRICE_MODE_ADAPTIVE,
    GOOD_PRICE_MODE_FIXED as GOOD_PRICE_MODE_FIXED,
)

DOMAIN = "electricity_pro"
# Published tariffs can need four decimals. Home Assistant accepts no numeric step
# below 0.001, so price fields use its unrestricted step.
PRICE_STEP: Final = "any"
SERVICE_GET_MARKET_PRICE_FORECAST = "get_market_price_forecast"
SERVICE_PLAN_FLEXIBLE_LOAD = "plan_flexible_load"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"

CONF_SETUP_METHOD = "setup_method"
CONF_SOURCE_PROFILE = "source_profile"
CONF_TIBBER_DEVICE = "tibber_device"
CONF_POWER_ENTITY = "power_entity"
CONF_PRICE_ENTITY = "price_entity"
CONF_ENERGY_ENTITY = "energy_entity"
CONF_ENERGY_SOURCE_TYPE = "energy_source_type"
ENERGY_SOURCE_DAILY = "daily"
ENERGY_SOURCE_LIFETIME = "lifetime"
CONF_ACCUMULATED_COST_TODAY_ENTITY = "accumulated_cost_today_entity"
CONF_CURRENT_L1_ENTITY = "current_l1_entity"
CONF_CURRENT_L2_ENTITY = "current_l2_entity"
CONF_CURRENT_L3_ENTITY = "current_l3_entity"
CONF_VOLTAGE_L1_ENTITY = "voltage_l1_entity"
CONF_VOLTAGE_L2_ENTITY = "voltage_l2_entity"
CONF_VOLTAGE_L3_ENTITY = "voltage_l3_entity"
CONF_MONTHLY_PEAK_HOUR_CONSUMPTION_ENTITY = "monthly_peak_hour_consumption_entity"
CONF_MONTHLY_PEAK_HOUR_TIME_ENTITY = "monthly_peak_hour_time_entity"
CONF_GRID_FEE_PER_KWH = "grid_fee_per_kwh"
CONF_SUPPLIER_MARKUP_PER_KWH = "supplier_markup_per_kwh"
CONF_ENERGY_TAX_PER_KWH = "energy_tax_per_kwh"
CONF_GRID_FEE_HIGH_PER_KWH = "grid_fee_high_per_kwh"
CONF_GRID_FEE_HIGH_START = "grid_fee_high_start"
CONF_GRID_FEE_HIGH_END = "grid_fee_high_end"
CONF_GRID_FEE_HIGH_SEASON_START = "grid_fee_high_season_start"
CONF_GRID_FEE_HIGH_SEASON_END = "grid_fee_high_season_end"
CONF_GRID_FEE_WORKDAY_ENTITY = "grid_fee_workday_entity"
CONF_FIXED_SUPPLIER_FEE_MONTHLY = "fixed_supplier_fee_monthly"
CONF_FIXED_GRID_FEE_MONTHLY = "fixed_grid_fee_monthly"
CONF_GOOD_PRICE_THRESHOLD = "good_price_threshold"
CONF_GOOD_PRICE_MODE = "good_price_mode"
CONF_ADAPTIVE_TARGET_PERCENTILE = "adaptive_target_percentile"
CONF_ADAPTIVE_PRICE_CEILING = "adaptive_price_ceiling"
DEFAULT_ADAPTIVE_TARGET_PERCENTILE = 25
CONF_FORECAST_PRICE_AREA = "forecast_price_area"
CONF_FORECAST_CURRENCY = "forecast_currency"
CONF_FORECAST_NORDPOOL_CONFIG_ENTRY = "forecast_nordpool_config_entry"
CONF_PRICING_STRATEGY = "pricing_strategy"
CONF_PRICE_INCLUDED_COMPONENTS = "price_included_components"
CONF_PRICE_VAT_TREATMENT = "price_vat_treatment"
CONF_PRICE_VAT_RATE = "price_vat_rate"
CONF_PRICE_COMPLETENESS = "price_completeness"

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]
