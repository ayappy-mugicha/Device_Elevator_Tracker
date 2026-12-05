import struct
from types import SimpleNamespace

import paho.mqtt.client as mqtt

import mqtt_pub
from send_filter import STOP, UP, ElevatorState


class FakeClient:
    def __init__(self, connected=True, rc=mqtt.MQTT_ERR_SUCCESS):
        self.connected = connected
        self.rc = rc
        self.sent = []

    def is_connected(self):
        return self.connected

    def publish(self, topic, payload, qos=0, retain=False):
        self.sent.append((topic, payload, qos, retain))
        return SimpleNamespace(rc=self.rc)


def make(client=None, heartbeat=60):
    client = client or FakeClient()
    return mqtt_pub.StatusPublisher(client, "elevator/status", "E003", heartbeat_seconds=heartbeat), client


S = ElevatorState(5, 2, STOP)


def test_payload_format_unchanged():
    payload = mqtt_pub.build_elevator_payload("E003", 5, 2, "UP", 1_700_000_000)
    assert len(payload) == 9
    assert struct.unpack("<HbbbI", payload) == (3, 5, 2, 1, 1_700_000_000)


def test_first_state_is_sent_retained_qos1():
    pub, client = make()
    assert pub.publish(S, now=100.0)
    topic, payload, qos, retain = client.sent[0]
    assert (topic, qos, retain) == ("elevator/status", 1, True)
    assert struct.unpack("<HbbbI", payload) == (3, 5, 2, 0, 100)


def test_same_state_is_not_resent_before_heartbeat():
    pub, client = make()
    pub.publish(S, now=100.0)
    assert not pub.publish(S, now=159.9)
    assert len(client.sent) == 1


def test_heartbeat_resends_same_state_with_fresh_time():
    pub, client = make()
    pub.publish(S, now=100.0)
    assert pub.publish(S, now=160.0)
    assert struct.unpack("<HbbbI", client.sent[1][1]) == (3, 5, 2, 0, 160)


def test_state_change_is_sent_immediately():
    pub, client = make()
    pub.publish(S, now=100.0)
    assert pub.publish(ElevatorState(6, 2, UP), now=101.0)
    assert len(client.sent) == 2


def test_reconnect_resends_full_state():
    pub, client = make()
    pub.publish(S, now=100.0)
    pub.mark_resend()
    assert pub.publish(S, now=101.0)
    assert not pub.publish(S, now=102.0)


def test_failed_publish_keeps_resend_pending():
    client = FakeClient(rc=mqtt.MQTT_ERR_NO_CONN)
    pub, _ = make(client)
    pub.mark_resend()
    assert not pub.publish(S, now=100.0)
    client.rc = mqtt.MQTT_ERR_SUCCESS
    assert pub.publish(S, now=100.5)


def test_nothing_sent_while_disconnected_or_unconfirmed_or_out_of_range():
    pub, client = make(FakeClient(connected=False))
    assert not pub.publish(S, now=100.0)
    client.connected = True
    assert not pub.publish(None, now=100.0)
    assert not pub.publish(ElevatorState(33, 0, STOP), now=100.0)
    assert client.sent == []


def test_connect_does_not_raise_when_broker_is_unreachable():
    settings = SimpleNamespace(
        DEVICE_ID="E003", MQTT_USERNAME="edge", MQTT_PASSWORD="x",
        MQTT_HOST="127.0.0.1", MQTT_PORT=1,
    )
    client = mqtt_pub.connect_mqtt_publisher(settings)
    try:
        assert client._client_id == b"elevator-edge-e003"
    finally:
        client.loop_stop()
        client.disconnect()
