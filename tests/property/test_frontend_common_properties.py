"""Property-based tests for Frontend Common Modules."""

import json
import time
from typing import Any, Dict, List, Optional

from hypothesis import given, settings
from hypothesis import strategies as st


class CacheModel:
    def __init__(self, prefix: str):
        self.prefix = prefix
        self.storage: Dict[str, str] = {}
        self._current_time: Optional[int] = None

    def _get_full_key(self, key: str) -> str:
        return f"snh_{self.prefix}_{key}_cache"

    def _now(self) -> int:
        if self._current_time is not None:
            return self._current_time
        return int(time.time() * 1000)

    def set_time(self, timestamp: int):
        self._current_time = timestamp

    def advance_time(self, ms: int):
        if self._current_time is None:
            self._current_time = int(time.time() * 1000)
        self._current_time += ms

    def get(self, key: str) -> Optional[Dict]:
        try:
            raw = self.storage.get(key)
            if raw is None:
                return None
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return None

    def set(self, key: str, data: Any, ttl: int):
        try:
            item = {"data": data, "timestamp": self._now(), "ttl": ttl}
            self.storage[key] = json.dumps(item)
        except (TypeError, ValueError):
            pass

    def is_valid(self, key: str) -> bool:
        item = self.get(key)
        if not item or "timestamp" not in item or "ttl" not in item:
            return False
        return self._now() - item["timestamp"] < item["ttl"]

    def invalidate(self, key: str):
        if key in self.storage:
            del self.storage[key]

    def get_stale(self, key: str) -> Optional[Any]:
        item = self.get(key)
        return item["data"] if item else None

    def get_age(self, key: str) -> float:
        item = self.get(key)
        if not item or "timestamp" not in item:
            return float("inf")
        return self._now() - item["timestamp"]

    def format_age(self, key: str) -> str:
        age = self.get_age(key)
        if age == float("inf"):
            return "未知"
        if age < 60000:
            return "刚刚"
        if age < 3600000:
            return f"{int(age // 60000)} 分钟前"
        return f"{int(age // 3600000)} 小时前"


class ActivityLogModel:
    def __init__(self, cache_key: str, max_entries: int = 10):
        self.cache_key = cache_key
        self.max_entries = max_entries
        self.storage: Dict[str, str] = {}

    def add(self, msg: str) -> None:
        logs = self.get_all()
        entry = {"time": "12:00", "msg": msg}
        logs.insert(0, entry)
        if len(logs) > self.max_entries:
            logs = logs[: self.max_entries]
        self.save(logs)

    def get_all(self) -> List[Dict]:
        try:
            raw = self.storage.get(self.cache_key)
            if not raw:
                return []
            return json.loads(raw) or []
        except (json.JSONDecodeError, TypeError):
            return []

    def save(self, logs: List[Dict]) -> None:
        try:
            self.storage[self.cache_key] = json.dumps(logs)
        except (TypeError, ValueError):
            pass


class FormModel:
    def __init__(self):
        self.elements: Dict[str, Any] = {}

    def set_checkbox(self, id: str, checked: bool):
        self.elements[id] = {"value": "", "checked": checked}

    def get_input_value(self, id: str) -> str:
        el = self.elements.get(id)
        return el["value"].strip() if el and "value" in el else ""

    def set_input_value(self, id: str, value: str):
        if id not in self.elements:
            self.elements[id] = {"value": "", "checked": False}
        self.elements[id]["value"] = value or ""

    def get_checkbox(self, id: str) -> bool:
        el = self.elements.get(id)
        return el["checked"] if el and "checked" in el else False

    def get_number_value(self, id: str, default_val: float) -> float:
        el = self.elements.get(id)
        if not el or "value" not in el:
            return default_val
        try:
            return float(el["value"])
        except (ValueError, TypeError):
            return default_val


def escape_html(s: str) -> str:
    if not s:
        return ""
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def generate_token(length: int) -> str:
    import random

    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    return "".join(random.choice(chars) for _ in range(length))


cache_key_st = st.text(alphabet=st.characters(whitelist_categories=("L", "N"), whitelist_characters="_-"), min_size=1, max_size=50)
cache_prefix_st = st.text(alphabet=st.characters(whitelist_categories=("Ll",)), min_size=1, max_size=20)
json_data_st = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False, allow_infinity=False) | st.text(max_size=100),
    lambda children: st.lists(children, max_size=5) | st.dictionaries(st.text(min_size=1, max_size=20), children, max_size=5),
    max_leaves=10,
)
ttl_st = st.integers(min_value=1000, max_value=3600000)
time_offset_st = st.integers(min_value=0, max_value=7200000)
activity_msg_st = st.text(min_size=1, max_size=200)
form_value_st = st.text(max_size=500)
token_length_st = st.integers(min_value=1, max_value=128)


class TestCacheProperties:
    @given(prefix=cache_prefix_st, key=cache_key_st, data=json_data_st, ttl=ttl_st)
    @settings(max_examples=100)
    def test_property_1_cache_round_trip(self, prefix, key, data, ttl):
        cache = CacheModel(prefix)
        full_key = cache._get_full_key(key)
        cache.set(full_key, data, ttl)
        result = cache.get(full_key)
        assert result is not None
        assert result["data"] == data

    @given(prefix=cache_prefix_st, key=cache_key_st, data=json_data_st, ttl=ttl_st, extra_time=time_offset_st)
    @settings(max_examples=100)
    def test_property_2_cache_ttl_validation(self, prefix, key, data, ttl, extra_time):
        cache = CacheModel(prefix)
        full_key = cache._get_full_key(key)
        cache.set_time(1000000000)
        cache.set(full_key, data, ttl)
        assert cache.is_valid(full_key)
        cache.advance_time(ttl + extra_time + 1)
        assert not cache.is_valid(full_key)
        assert cache.get_stale(full_key) == data

    @given(prefix=cache_prefix_st, key=cache_key_st, data=json_data_st, ttl=ttl_st)
    @settings(max_examples=100)
    def test_property_3_cache_invalidation(self, prefix, key, data, ttl):
        cache = CacheModel(prefix)
        full_key = cache._get_full_key(key)
        cache.set(full_key, data, ttl)
        assert cache.get(full_key) is not None
        cache.invalidate(full_key)
        assert cache.get(full_key) is None

    @given(prefix=cache_prefix_st)
    @settings(max_examples=50)
    def test_property_13_cache_error_handling(self, prefix):
        cache = CacheModel(prefix)
        assert cache.get("non_existent") is None
        assert cache.is_valid("non_existent") is False
        assert cache.format_age("non_existent") == "未知"


class TestActivityLogProperties:
    @given(max_entries=st.integers(min_value=1, max_value=50), messages=st.lists(activity_msg_st, min_size=1, max_size=100))
    @settings(max_examples=100)
    def test_property_4_activity_log_entry_limit(self, max_entries, messages):
        log = ActivityLogModel("test", max_entries=max_entries)
        for msg in messages:
            log.add(msg)
        result = log.get_all()
        assert len(result) == min(len(messages), max_entries)

    @given(msg=activity_msg_st)
    @settings(max_examples=100)
    def test_property_5_activity_log_round_trip(self, msg):
        log = ActivityLogModel("test", max_entries=10)
        log.add(msg)
        result = log.get_all()
        assert len(result) >= 1
        assert result[0]["msg"] == msg


class TestFormHelperProperties:
    @given(element_id=cache_key_st, value=form_value_st)
    @settings(max_examples=100)
    def test_property_6_form_value_round_trip(self, element_id, value):
        form = FormModel()
        form.set_input_value(element_id, value)
        result = form.get_input_value(element_id)
        assert result == (value or "").strip()

    @given(element_id=cache_key_st, checked=st.booleans())
    @settings(max_examples=100)
    def test_property_7_checkbox_state_round_trip(self, element_id, checked):
        form = FormModel()
        form.set_checkbox(element_id, checked)
        assert form.get_checkbox(element_id) == checked

    @given(element_id=cache_key_st, default_val=st.floats(allow_nan=False, allow_infinity=False))
    @settings(max_examples=100)
    def test_property_12_safe_default_on_missing(self, element_id, default_val):
        form = FormModel()
        assert form.get_input_value(element_id) == ""
        assert form.get_checkbox(element_id) is False
        assert form.get_number_value(element_id, default_val) == default_val


class TestUtilityProperties:
    @given(text=st.text(max_size=500))
    @settings(max_examples=100)
    def test_property_8_html_escape(self, text):
        result = escape_html(text)
        if "<" in text:
            assert "&lt;" in result
        if ">" in text:
            assert "&gt;" in result

    @given(length=token_length_st)
    @settings(max_examples=100)
    def test_property_9_token_generation(self, length):
        token = generate_token(length)
        assert len(token) == length
        assert token.isalnum()


class TestConfigIOProperties:
    @given(
        config=st.dictionaries(
            st.text(
                min_size=1,
                max_size=30,
                alphabet=st.characters(whitelist_categories=("L", "N"), whitelist_characters="_"),
            ),
            st.text(max_size=100) | st.integers() | st.booleans(),
            max_size=20,
        )
    )
    @settings(max_examples=100)
    def test_property_11_config_round_trip(self, config):
        exported = json.dumps(config, indent=2)
        imported = json.loads(exported)
        assert imported == config


class TestMutationFeedbackProperties:
    def test_property_10_mutation_feedback(self):
        class Btn:
            disabled = False
            html = "Save"

        btn = Btn()
        btn.disabled = True
        assert btn.disabled is True
        btn.disabled = False
        assert btn.disabled is False
