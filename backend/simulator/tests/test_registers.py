import pytest

from sim.registers import BLOCK_WORDS, STATION_BASES, decode, encode, fields_for


def test_round_trip_station_block():
    values = {"state": 1, "fault_code": 0, "cycles": 123456, "good": 123000, "reject": 456,
              "last_cycle_s": 41.6, "last_serial": 70123, "last_result": 1,
              "platen_temp_c": 152.4, "setpoint_c": 147.5, "last_peak_c": 151.2}
    words = encode(fields_for("LAM-01"), values)
    assert len(words) == BLOCK_WORDS
    assert decode(fields_for("LAM-01"), words) == pytest.approx(values)


def test_32_bit_values_are_high_word_first():
    words = encode(fields_for("STR-01"), {"cycles": 70000})
    assert words[2:4] == [1, 70000 - 65536]


def test_scaling_stores_tenths():
    words = encode(fields_for("LAM-01"), {"platen_temp_c": 152.4})
    assert words[20] == 1524


def test_value_too_big_is_an_error_not_a_silent_wrap():
    with pytest.raises(ValueError):
        encode(fields_for("STR-01"), {"state": 70000})


def test_blocks_do_not_overlap():
    bases = sorted(STATION_BASES.values())
    assert all(b - a >= BLOCK_WORDS for a, b in zip([0, *bases], bases))
