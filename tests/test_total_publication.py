"""Exercise automatic total publication without forcing entity writes."""

from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, EVENT_STATE_CHANGED
from homeassistant.core import callback
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact

from custom_components.electricity_pro.pricing import PriceCompleteness


TOTALS = {
    "current_energy": "sensor.electricity_pro_energy_today",
    "energy_this_month": "sensor.electricity_pro_energy_this_month",
    "cost_today": "sensor.electricity_pro_cost_today",
    "cost_this_month": "sensor.electricity_pro_cost_this_month",
    "total_supplier_cost_this_month": "sensor.electricity_pro_total_supplier_cost_this_month",
}
START = datetime(2026, 12, 2, 12, tzinfo=UTC)


@pytest.fixture(autouse=True)
def publication_clock(hass, freezer, monkeypatch):
    """Advance the event-loop clock with wall time, without early timer firing."""
    freezer.move_to(START)
    loop_start = hass.loop.time()
    monkeypatch.setattr(
        hass.loop,
        "time",
        lambda: loop_start + (dt_util.utcnow() - START).total_seconds(),
    )


async def setup_totals(hass, setup_electricity_pro, *, energy="1000"):
    await hass.config.async_set_time_zone("UTC")
    return await setup_electricity_pro(
        energy_value=energy,
        energy_source_type="lifetime",
        price_value="2",
        price_completeness=PriceCompleteness.PARTIAL,
        grid_fee_per_kwh=0,
        energy_tax_per_kwh=0,
        supplier_markup_per_kwh=0,
        fixed_supplier_fee_monthly=0,
        good_price_threshold=3,
    )


async def source_energy(hass, value, *, force_update=False):
    hass.states.async_set(
        "sensor.test_energy",
        str(value),
        {"unit_of_measurement": "kWh"},
        force_update=force_update,
    )
    await hass.async_block_till_done()


async def tick(hass, freezer, at):
    freezer.move_to(at)
    async_fire_time_changed_exact(hass, dt_util.utcnow())
    await hass.async_block_till_done()


@pytest.mark.parametrize("gap", [0.5, 1, 2])
async def test_bursts_coalesce_without_losing_energy_or_cost(
    hass, setup_electricity_pro, freezer, gap
):
    freezer.move_to(START)
    entry = await setup_totals(hass, setup_electricity_pro)
    changes = Counter()

    def changed(event):
        if event.data["entity_id"] in TOTALS.values():
            changes[event.data["entity_id"]] += 1

    unsubscribe = hass.bus.async_listen(EVENT_STATE_CHANGED, changed)
    try:
        steps = int(120 / gap)
        for i in range(1, steps + 1):
            at = START + timedelta(seconds=i * gap)
            freezer.move_to(at)
            await source_energy(hass, Decimal(1000) + Decimal(i) / 1000)
            await tick(hass, freezer, at)

        energy = Decimal(steps) / 1000
        assert entry.runtime_data.data.results.current_energy == energy
        for key, entity_id in TOTALS.items():
            state = hass.states.get(entity_id)
            assert Decimal(state.state) == energy * (
                1 if key in ("current_energy", "energy_this_month") else 2
            )
            assert changes[entity_id] == 2
    finally:
        unsubscribe()


@pytest.mark.parametrize("lifecycle", ["reload", "stop"])
async def test_lifecycle_publishes_pending_value_before_removal(
    hass, setup_electricity_pro, freezer, lifecycle
):
    entry = await setup_totals(hass, setup_electricity_pro)
    states = []

    def changed(event):
        if event.data["entity_id"] == TOTALS["current_energy"]:
            states.append(event.data["new_state"].state)

    unsubscribe = hass.bus.async_listen(EVENT_STATE_CHANGED, changed)
    try:
        freezer.move_to(START + timedelta(seconds=10))
        await source_energy(hass, "1000.05")
        assert not states
        if lifecycle == "reload":
            assert await hass.config_entries.async_reload(entry.entry_id)
            assert states == ["0.05", "unavailable", "0.05"]
        else:
            hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
            await hass.async_block_till_done()
            assert states == ["0.05"]
    finally:
        unsubscribe()


async def test_currency_transition_pairs_pending_amount_with_its_own_unit(
    hass, setup_electricity_pro, freezer
):
    await setup_totals(hass, setup_electricity_pro)
    states = []

    def changed(event):
        if event.data["entity_id"] == TOTALS["cost_today"]:
            state = event.data["new_state"]
            states.append(
                (Decimal(state.state), state.attributes["unit_of_measurement"])
            )

    unsubscribe = hass.bus.async_listen(EVENT_STATE_CHANGED, changed)
    try:
        freezer.move_to(START + timedelta(seconds=10))
        await source_energy(hass, "1001")
        assert not states
        hass.states.async_set(
            "sensor.test_price", "3", {"unit_of_measurement": "EUR/kWh"}
        )
        await hass.async_block_till_done()
        assert states == [(Decimal(2), "SEK"), (Decimal(0), "EUR")]
    finally:
        unsubscribe()


async def test_daily_counter_reset_publishes_both_sides_of_the_reset(
    hass, setup_electricity_pro, freezer
):
    await setup_electricity_pro(energy_value="1000")
    states = []

    # Observe publication order on the event loop, without executor reordering.
    @callback
    def changed(event):
        if event.data["entity_id"] == TOTALS["current_energy"]:
            states.append(Decimal(event.data["new_state"].state))

    unsubscribe = hass.bus.async_listen(EVENT_STATE_CHANGED, changed)
    try:
        freezer.move_to(START + timedelta(seconds=10))
        await source_energy(hass, "1001")
        await source_energy(hass, "0")
        assert states == [1001, 0]
        await source_energy(hass, "2")
        await tick(hass, freezer, START + timedelta(minutes=1))
        assert states == [1001, 0, 2]
    finally:
        unsubscribe()


@pytest.mark.parametrize("increment", [0, 1])
async def test_manual_monthly_reset_publishes_metadata_even_when_already_zero(
    hass, setup_electricity_pro, freezer, increment
):
    entry = await setup_totals(hass, setup_electricity_pro)
    freezer.move_to(START + timedelta(seconds=10))
    await source_energy(hass, str(1000 + increment))
    reset_at = START + timedelta(seconds=20)
    freezer.move_to(reset_at)
    await entry.runtime_data.async_reset_monthly_energy()
    await hass.async_block_till_done()
    state = hass.states.get(TOTALS["energy_this_month"])
    assert Decimal(state.state) == 0
    assert datetime.fromisoformat(state.attributes["tracking_started_at"]) == reset_at


async def test_first_known_zero_is_published_without_waiting_for_a_minute(
    hass, setup_electricity_pro
):
    await setup_totals(hass, setup_electricity_pro, energy="unavailable")
    assert hass.states.get(TOTALS["current_energy"]).state == "unavailable"
    await source_energy(hass, "1000")
    for entity in TOTALS.values():
        assert Decimal(hass.states.get(entity).state) == 0


async def test_minute_publication_retains_sub_display_precision(
    hass, setup_electricity_pro, freezer
):
    await setup_totals(hass, setup_electricity_pro)
    freezer.move_to(START + timedelta(seconds=10))
    await source_energy(hass, "1000.000000001")
    await tick(hass, freezer, START + timedelta(minutes=1))
    assert Decimal(hass.states.get(TOTALS["current_energy"]).state) == Decimal(
        "0.000000001"
    )
    assert Decimal(hass.states.get(TOTALS["cost_today"]).state) == Decimal(
        "0.000000002"
    )


async def test_irregular_readings_keep_the_latest_total_at_the_next_deadline(
    hass, setup_electricity_pro, freezer
):
    entry = await setup_totals(hass, setup_electricity_pro)
    for i, second in enumerate((0.1, 1.3, 58.4, 61.5, 73.2, 119.9), start=1):
        at = START + timedelta(seconds=second)
        freezer.move_to(at)
        await source_energy(hass, Decimal(1000 + i))
        await tick(hass, freezer, at)
    assert entry.runtime_data.data.results.current_energy == 6
    await tick(hass, freezer, START + timedelta(seconds=125))
    assert Decimal(hass.states.get(TOTALS["current_energy"]).state) == 6
    assert Decimal(hass.states.get(TOTALS["cost_today"]).state) == 12


async def test_price_changes_within_a_minute_keep_interval_accounting(
    hass, setup_electricity_pro, freezer
):
    entry = await setup_totals(hass, setup_electricity_pro)
    freezer.move_to(START + timedelta(seconds=10))
    await source_energy(hass, "1001")
    freezer.move_to(START + timedelta(seconds=20))
    hass.states.async_set("sensor.test_price", "-1", {"unit_of_measurement": "SEK/kWh"})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.electricity_pro_effective_price").state == "-1"
    assert Decimal(
        hass.states.get("sensor.electricity_pro_current_cost_rate").state
    ) == Decimal("-1.234")
    freezer.move_to(START + timedelta(seconds=30))
    await source_energy(hass, "1002")
    assert entry.runtime_data.data.results.accumulated_cost_today == Decimal("2.5")
    assert Decimal(hass.states.get(TOTALS["cost_today"]).state) == 0
    await tick(hass, freezer, START + timedelta(minutes=1))
    assert Decimal(hass.states.get(TOTALS["cost_today"]).state) == Decimal("2.5")


async def test_short_load_is_included_and_live_power_remains_immediate(
    hass, setup_electricity_pro, freezer
):
    freezer.move_to(START)
    entry = await setup_totals(hass, setup_electricity_pro)
    for seconds, power, energy, rate in (
        (5, "6000", "1000", Decimal(12)),
        (35, "0", "1000.05", Decimal(0)),
    ):
        freezer.move_to(START + timedelta(seconds=seconds))
        hass.states.async_set("sensor.test_power", power, {"unit_of_measurement": "W"})
        await source_energy(hass, energy)
        assert hass.states.get("sensor.electricity_pro_current_power").state == power
        assert (
            Decimal(hass.states.get("sensor.electricity_pro_current_cost_rate").state)
            == rate
        )
    assert entry.runtime_data.data.results.current_energy == Decimal("0.05")
    assert hass.states.get(TOTALS["current_energy"]).state == "0"
    await tick(hass, freezer, START + timedelta(minutes=1))
    assert Decimal(hass.states.get(TOTALS["current_energy"]).state) == Decimal("0.05")
    assert Decimal(hass.states.get(TOTALS["cost_today"]).state) == Decimal("0.10")
    assert (
        hass.states.get(
            "binary_sensor.electricity_pro_good_time_to_use_electricity"
        ).state
        == "on"
    )


async def test_pending_value_is_flushed_before_source_unavailability(
    hass, setup_electricity_pro, freezer
):
    freezer.move_to(START)
    await setup_totals(hass, setup_electricity_pro)
    states = []

    # Observe publication order on the event loop, without executor reordering.
    @callback
    def changed(event):
        if event.data["entity_id"] == TOTALS["current_energy"]:
            states.append(event.data["new_state"].state)

    unsubscribe = hass.bus.async_listen(EVENT_STATE_CHANGED, changed)
    try:
        freezer.move_to(START + timedelta(seconds=10))
        await source_energy(hass, "1000.05")
        assert not states
        await source_energy(hass, "unavailable")
        assert states == ["0.05", "unavailable"]
        await source_energy(hass, "1000.05")
        assert states[-1] == "0.05"
        assert hass.states.get(TOTALS["energy_this_month"]).state == "0.05"
    finally:
        unsubscribe()
