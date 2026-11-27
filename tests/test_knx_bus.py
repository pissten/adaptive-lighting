"""Tests for KNX physical-off telegram helpers."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from homeassistant.components.adaptive_lighting.knx_bus import (
    KnxPhysicalOffHook,
    is_group_write,
    is_group_write_or_response,
    payload_brightness_raw,
    payload_is_binary_off,
    payload_is_brightness,
    telegram_destination,
)


class GroupValueWrite:
    """Stand-in for xknx.telegram.apci.GroupValueWrite."""

    def __init__(self, value):
        self.value = value


class GroupValueRead:
    """Stand-in for xknx.telegram.apci.GroupValueRead."""

    value = None


class GroupValueResponse:
    """Stand-in for xknx.telegram.apci.GroupValueResponse."""

    def __init__(self, value):
        self.value = value


class DPTBinary:
    """Stand-in for xknx.dpt.DPTBinary."""

    def __init__(self, value):
        self.value = value


class DPTArray:
    """Stand-in for xknx.dpt.DPTArray."""

    def __init__(self, value):
        self.value = value


def test_payload_is_binary_off():
    """1-bit payloads decode as off/on; brightness payloads are ignored."""
    assert payload_is_binary_off(GroupValueWrite(DPTBinary(0))) is True
    assert payload_is_binary_off(GroupValueWrite(DPTBinary(1))) is False
    assert payload_is_binary_off(GroupValueWrite(0)) is True
    assert payload_is_binary_off(GroupValueWrite(False)) is True
    assert payload_is_binary_off(GroupValueWrite(DPTArray((17,)))) is None
    assert payload_is_binary_off(GroupValueRead()) is None


def test_is_group_write_or_response():
    """Only write/response APCI types are treated as off/on commands."""
    assert is_group_write_or_response(GroupValueWrite(0))
    assert not is_group_write_or_response(GroupValueRead())


def test_telegram_destination():
    """Group addresses stringify for map lookups."""
    telegram = SimpleNamespace(destination_address="1/1/0")
    assert telegram_destination(telegram) == "1/1/0"
    assert telegram_destination(SimpleNamespace(destination_address=None)) is None


def test_incoming_off_marks_physical_off():
    """An incoming OFF on a mapped switch address marks the light immediately."""
    manager = MagicMock()
    manager.lights = {"light.downlights_stue"}
    hook = KnxPhysicalOffHook(hass=MagicMock(), manager=manager)
    hook._off_listen = {"1/1/0": ["light.downlights_stue"]}
    hook._map_key = frozenset(manager.lights)

    hook._on_incoming(
        SimpleNamespace(
            destination_address="1/1/0",
            payload=GroupValueWrite(DPTBinary(0)),
        ),
    )
    manager.mark_physical_off.assert_called_once_with("light.downlights_stue")


def test_incoming_on_clears_physical_off_without_adapting():
    """Incoming ON notifies switch-on. It must not force-adapt."""
    manager = MagicMock()
    manager.lights = {"light.downlights_stue"}
    hook = KnxPhysicalOffHook(hass=MagicMock(), manager=manager)
    hook._off_listen = {"1/1/0": ["light.downlights_stue"]}
    hook._map_key = frozenset(manager.lights)

    hook._on_incoming(
        SimpleNamespace(
            destination_address="1/1/0",
            payload=GroupValueWrite(DPTBinary(1)),
        ),
    )
    manager.mark_physical_off.assert_not_called()
    manager.notify_knx_switch_on.assert_called_once_with("light.downlights_stue")
    assert not manager.notify_knx_external_brightness.called


def test_payload_is_brightness():
    """Brightness payloads are 1-byte arrays, not 1-bit on/off."""
    assert payload_is_brightness(GroupValueWrite(DPTArray((64,))))
    assert not payload_is_brightness(GroupValueWrite(DPTBinary(1)))
    assert not payload_is_brightness(GroupValueRead())
    assert payload_brightness_raw(GroupValueWrite(DPTArray((64,)))) == 64
    assert payload_brightness_raw(GroupValueWrite(DPTArray((0,)))) == 0
    assert payload_brightness_raw(GroupValueWrite(DPTBinary(1))) is None


def test_incoming_brightness_notifies_external_change():
    """Incoming brightness on an already-mapped dimming address is reported."""
    manager = MagicMock()
    manager.lights = {"light.bad"}
    hook = KnxPhysicalOffHook(hass=MagicMock(), manager=manager)
    hook._off_listen = {}
    hook._brightness_listen = {"1/4/2": ["light.bad"]}
    hook._map_key = frozenset(manager.lights)

    hook._on_incoming(
        SimpleNamespace(
            destination_address="1/4/2",
            payload=GroupValueWrite(DPTArray((64,))),
        ),
    )
    manager.notify_knx_external_brightness.assert_called_once_with("light.bad", 64)
    manager.mark_physical_off.assert_not_called()


def test_incoming_brightness_zero_is_not_physical_off():
    """Brightness 0% must not be treated as off; only 1-bit OFF is."""
    manager = MagicMock()
    manager.lights = {"light.bad"}
    hook = KnxPhysicalOffHook(hass=MagicMock(), manager=manager)
    hook._off_listen = {}
    hook._brightness_listen = {"1/4/2": ["light.bad"]}
    hook._map_key = frozenset(manager.lights)

    hook._on_incoming(
        SimpleNamespace(
            destination_address="1/4/2",
            payload=GroupValueWrite(DPTArray((0,))),
        ),
    )
    manager.mark_physical_off.assert_not_called()
    manager.notify_knx_external_brightness.assert_not_called()


def test_should_drop_brightness_when_guarded():
    """Brightness writes to a physically-off light are dropped."""
    manager = MagicMock()
    manager.lights = {"light.downlights_stue"}
    manager.is_physical_off.return_value = True
    hook = KnxPhysicalOffHook(hass=MagicMock(), manager=manager)
    hook._block = {"1/1/2": ["light.downlights_stue"]}
    hook._switch_gas = {"1/1/0"}
    hook._map_key = frozenset(manager.lights)

    telegram = SimpleNamespace(
        destination_address="1/1/2",
        payload=GroupValueWrite(DPTArray((17,))),
    )
    assert hook._should_drop(telegram) is True


def test_should_not_drop_outgoing_switch_off():
    """Outgoing OFF on the command address must still be sent (HA turn_off)."""
    manager = MagicMock()
    manager.lights = {"light.downlights_stue"}
    manager.is_physical_off.return_value = True
    hook = KnxPhysicalOffHook(hass=MagicMock(), manager=manager)
    hook._block = {"1/1/0": ["light.downlights_stue"]}
    hook._switch_gas = {"1/1/0"}
    hook._map_key = frozenset(manager.lights)

    telegram = SimpleNamespace(
        destination_address="1/1/0",
        payload=GroupValueWrite(DPTBinary(0)),
    )
    assert hook._should_drop(telegram) is False


def test_should_drop_outgoing_switch_on_when_guarded():
    """Outgoing ON is dropped while the physical-off guard is active."""
    manager = MagicMock()
    manager.lights = {"light.downlights_stue"}
    manager.is_physical_off.return_value = True
    hook = KnxPhysicalOffHook(hass=MagicMock(), manager=manager)
    hook._block = {"1/1/0": ["light.downlights_stue"]}
    hook._switch_gas = {"1/1/0"}
    hook._map_key = frozenset(manager.lights)

    telegram = SimpleNamespace(
        destination_address="1/1/0",
        payload=GroupValueWrite(DPTBinary(1)),
    )
    assert hook._should_drop(telegram) is True


def test_should_not_drop_when_not_guarded():
    """Writes pass through when the light is not physically off."""
    manager = MagicMock()
    manager.lights = {"light.downlights_stue"}
    manager.is_physical_off.return_value = False
    hook = KnxPhysicalOffHook(hass=MagicMock(), manager=manager)
    hook._block = {"1/1/2": ["light.downlights_stue"]}
    hook._switch_gas = {"1/1/0"}
    hook._map_key = frozenset(manager.lights)

    telegram = SimpleNamespace(
        destination_address="1/1/2",
        payload=GroupValueWrite(DPTArray((17,))),
    )
    assert hook._should_drop(telegram) is False


def test_is_group_write_excludes_response():
    """Scene pause must not fire on status reads/responses."""
    assert is_group_write(GroupValueWrite(DPTArray((1,))))
    assert not is_group_write(GroupValueResponse(DPTArray((1,))))
    assert not is_group_write(GroupValueRead())


def test_incoming_scene_write_pauses():
    """A GroupValueWrite on a pause address pauses the mapped lights."""
    manager = MagicMock()
    manager.lights = {"light.downlights_bad"}
    manager.knx_pause_address_map.return_value = {
        "1/4/21": ["light.downlights_bad"],
    }
    hook = KnxPhysicalOffHook(hass=MagicMock(), manager=manager)
    hook._map_key = frozenset(manager.lights)

    hook._on_incoming(
        SimpleNamespace(
            destination_address="1/4/21",
            payload=GroupValueWrite(DPTArray((1,))),
        ),
    )
    manager.notify_knx_scene_pause.assert_called_once_with(["light.downlights_bad"])
    manager.mark_physical_off.assert_not_called()


def test_incoming_scene_response_does_not_pause():
    """A GroupValueResponse on a pause address is a poll, not a scene."""
    manager = MagicMock()
    manager.lights = {"light.downlights_bad"}
    manager.knx_pause_address_map.return_value = {
        "1/4/21": ["light.downlights_bad"],
    }
    hook = KnxPhysicalOffHook(hass=MagicMock(), manager=manager)
    hook._map_key = frozenset(manager.lights)

    hook._on_incoming(
        SimpleNamespace(
            destination_address="1/4/21",
            payload=GroupValueResponse(DPTArray((1,))),
        ),
    )
    manager.notify_knx_scene_pause.assert_not_called()


def test_slotted_telegram_queue_hook_and_unhook():
    """Slotted TelegramQueue (xknx >=3.x) falls back to class-level outgoing hook."""
    import asyncio

    class SlottedQueue:
        __slots__ = ("sent", "callbacks")

        def __init__(self):
            self.sent = []
            self.callbacks = []

        def register_telegram_received_cb(self, cb, match_for_outgoing=False):
            self.callbacks.append(cb)
            return cb

        def unregister_telegram_received_cb(self, cb):
            self.callbacks.remove(cb)

        async def process_telegram_outgoing(self, telegram):
            self.sent.append(telegram)

    queue = SlottedQueue()
    other_queue = SlottedQueue()
    xknx = SimpleNamespace(telegram_queue=queue)
    hass = MagicMock()
    hass.data = {"knx": SimpleNamespace(xknx=xknx)}

    mgr1 = MagicMock()
    mgr1.lights = {"light.bad"}
    mgr1.is_physical_off.return_value = True
    mgr1.knx_pause_address_map.return_value = {}
    hook1 = KnxPhysicalOffHook(hass=hass, manager=mgr1)

    mgr2 = MagicMock()
    mgr2.lights = {"light.stue"}
    mgr2.is_physical_off.return_value = False
    mgr2.knx_pause_address_map.return_value = {}
    hook2 = KnxPhysicalOffHook(hass=hass, manager=mgr2)

    assert hook1.setup() is True
    assert hook2.setup() is True
    hook1._block = {"1/4/0": ["light.bad"]}
    hook1._switch_gas = {"1/4/0"}
    hook1._map_key = frozenset(mgr1.lights)
    hook2._block = {"1/1/0": ["light.stue"]}
    hook2._switch_gas = {"1/1/0"}
    hook2._map_key = frozenset(mgr2.lights)

    async def run():
        # Guarded ON telegram to light.bad is dropped by hook1
        await queue.process_telegram_outgoing(
            SimpleNamespace(destination_address="1/4/0", payload=GroupValueWrite(DPTBinary(1))),
        )
        # Unguarded telegram passes through to original process_telegram_outgoing
        allowed = SimpleNamespace(destination_address="1/1/0", payload=GroupValueWrite(DPTBinary(1)))
        await queue.process_telegram_outgoing(allowed)
        # Unhooked queue instance still sends normally
        other_msg = SimpleNamespace(destination_address="1/4/0", payload=GroupValueWrite(DPTBinary(1)))
        await other_queue.process_telegram_outgoing(other_msg)
        assert queue.sent == [allowed]
        assert other_queue.sent == [other_msg]

    asyncio.run(run())

    hook1.unhook()
    hook2.unhook()
    # Original descriptor restored on class
    assert SlottedQueue.process_telegram_outgoing.__name__ == "process_telegram_outgoing"
    asyncio.run(
        queue.process_telegram_outgoing(
            SimpleNamespace(destination_address="1/4/0", payload=GroupValueWrite(DPTBinary(1))),
        ),
    )
    assert len(queue.sent) == 2
