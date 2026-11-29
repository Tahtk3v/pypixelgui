import pytest

from pypixelgui import presets
from pypixelgui.live import mqtt_values as mv


@pytest.fixture(autouse=True)
def clean():
    mv.reset()
    yield
    mv.reset()


def test_extract_and_format():
    p = '{"temperature": 21.456, "state": {"value": "on"}, "list": [1, 2], "ok": true}'
    assert mv.extract(p, "temperature") == 21.456
    assert mv.extract(p, "state.value") == "on"
    assert mv.extract(p, "list.1") == 2
    assert mv.extract(p, "missing") is None
    assert mv.extract("42", "") == 42
    assert mv.extract("hello world", "") == "hello world"
    assert mv.format_value(21.456, 1) == "21.5"
    assert mv.format_value("21.456", 0) == "21"
    assert mv.format_value(True) == "ON"
    assert mv.format_value(None) == mv.NO_VALUE
    assert mv.format_value(3.0) == "3"


def test_cache_only_keeps_wanted_topics_and_subscribes():
    subscribed = []
    mv.want(["a/b"])
    mv.set_subscriber(subscribed.append)
    assert subscribed == ["a/b"]
    mv.want(["a/b", "c/d", "bad/#"])
    assert subscribed == ["a/b", "c/d"]
    assert not mv.update("other", b"1")
    assert mv.update("c/d", b'{"t": 5}')
    v = mv.Value.from_dict({"topic": "c/d", "key": "t", "unit": "W"})
    assert mv.text_of(v) == "5W"
    assert mv.text_of(mv.Value("a/b")) == mv.NO_VALUE


def test_topics_in_saved_presets():
    saved = [{"name": "x", "steps": [["mqtt", {"values": [{"topic": "s/1"}, {"topic": "s/+"}]}]]},
             {"name": "y", "steps": [["send_text", {"text": "hi"}]]}]
    assert mv.topics_in(saved) == {"s/1"}


@pytest.mark.parametrize("size", [(64, 16), (32, 32), (128, 32), (16, 16)])
def test_preset_draws_at_any_size(size):
    entry = {"name": "Home", "steps": [["mqtt", {"values": [
        {"topic": "z/sensor", "key": "temperature", "label": "Temp", "unit": "°", "decimals": 1},
        {"topic": "z/power", "label": "Power", "unit": "W", "color": "33ff33"}]}]]}
    p = presets.user_preset(entry)
    assert p.refresh == presets.LIVE_REFRESH["mqtt"]
    mv.want(["z/sensor", "z/power"])
    mv.update("z/sensor", b'{"temperature": 20.04}')
    mv.update("z/power", b"1234")
    (command, params), = p.steps(*size)
    assert command in ("send_image_b64", "send_image")
    assert "z/sensor" in mv.wanted()


def test_unchanged_values_draw_identically():
    entry = {"name": "P", "steps": [["mqtt", {"values": [{"topic": "p", "label": "P"}]}]]}
    p = presets.user_preset(entry)
    mv.want(["p"])
    mv.update("p", b"1")
    a = p.steps(64, 16)
    b = p.steps(64, 16)
    mv.update("p", b"2")
    c = p.steps(64, 16)
    assert a == b and a != c
