from cough_tracker.discovery import Topics, discovery_payload


def test_each_room_is_its_own_device_with_unique_ids() -> None:
    a = discovery_payload("0.1.0", "room_a", "Room A")
    b = discovery_payload("0.1.0", "room_b", "Room B")
    assert a["device"]["identifiers"] == ["cough_tracker_room_a"]
    assert a["device"]["name"] == "Cough Tracker Room A"
    ids_a = {c["unique_id"] for c in a["components"].values()}
    ids_b = {c["unique_id"] for c in b["components"].values()}
    assert len(ids_a) == len(a["components"]) and not ids_a & ids_b
    assert a["components"]["coughs"]["state_topic"] == Topics("room_a").state
    assert (
        a["components"]["last_night_coughs"]["default_entity_id"]
        == "sensor.cough_tracker_room_a_last_night_coughs"
    )
    assert (
        Topics("room_a").discovery == "homeassistant/device/cough_tracker_room_a/config"
    )


def test_trend_sensors_keep_long_term_statistics() -> None:
    comps = discovery_payload("0.1.0", "r", "R")["components"]
    for key in (
        "last_night_coughs",
        "last_night_coughs_per_hour",
        "last_night_longest_quiet",
        "coughs_last_hour",
    ):
        assert comps[key]["state_class"] == "measurement"


def test_detection_switch() -> None:
    sw = discovery_payload("0.1.3", "r", "R")["components"]["detection"]
    assert sw["p"] == "switch"
    assert sw["default_entity_id"] == "switch.cough_tracker_r_detection"
    assert sw["state_topic"] == Topics("r").detection
    assert sw["command_topic"] == Topics("r").detection_set
