import struct
import threading
import time

import paho.mqtt.client as mqtt

from send_filter import ElevatorState

PAYLOAD_FORMAT = "<HbbbI"
PAYLOAD_SIZE = struct.calcsize(PAYLOAD_FORMAT)
ELEVATOR_NUMERIC_ID = {"E001": 1, "E002": 2, "E003": 3}
DIRECTION_MAP = {"STOP": 0, "UP": 1, "DOWN": 2}
# サーバーは最後の受信から 150 秒でオフライン表示にする。その半分より短くする。
DEFAULT_HEARTBEAT_SECONDS = 60


def connect_mqtt_publisher(settings, on_reconnect=None):
    """接続を始めて client を返す。ブローカーに届かなくても落ちず、裏で再試行し続ける。

    Tailscale より先に起動しても、つながった時点で送り始める。
    """
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"elevator-edge-{settings.DEVICE_ID}".lower(),
    )
    if settings.MQTT_USERNAME:
        client.username_pw_set(settings.MQTT_USERNAME, settings.MQTT_PASSWORD or None)
    client.reconnect_delay_set(min_delay=1, max_delay=60)

    def on_connect(client, userdata, flags, reason_code, properties=None):
        if reason_code.is_failure:
            print(f"MQTTブローカーに接続失敗: {reason_code}", flush=True)
            return
        print(f"MQTTブローカーに接続: {settings.MQTT_HOST}:{settings.MQTT_PORT}", flush=True)
        if on_reconnect is not None:
            on_reconnect()

    def on_disconnect(client, userdata, flags, reason_code, properties=None):
        print(f"MQTTブローカーから切断: {reason_code}（再接続します）", flush=True)

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.connect_async(settings.MQTT_HOST, settings.MQTT_PORT, keepalive=60)
    client.loop_start()
    return client


def _elevator_id_to_uint16(elevator_id) -> int:
    key = str(elevator_id).upper()
    if key in ELEVATOR_NUMERIC_ID:
        return ELEVATOR_NUMERIC_ID[key]
    digits = "".join(ch for ch in key if ch.isdigit())
    if digits:
        return int(digits)
    return 0


def _direction_to_byte(direction) -> int:
    if isinstance(direction, str):
        return DIRECTION_MAP.get(direction.upper(), 0)
    if isinstance(direction, (int, float)):
        value = int(direction)
        if value in (0, 1, 2):
            return value
    return 0


def build_elevator_payload(elevator_id, current_floor, occupancy, direction, observed_at: int) -> bytes:
    id_num = _elevator_id_to_uint16(elevator_id)
    direction_val = _direction_to_byte(direction)
    try:
        c_floor = int(current_floor)
        occ = int(occupancy)
    except (TypeError, ValueError):
        c_floor = 0
        occ = 0
    observed = int(observed_at)
    payload = struct.pack(PAYLOAD_FORMAT, id_num, c_floor, occ, direction_val, observed)
    if len(payload) != PAYLOAD_SIZE:
        raise ValueError(f"MQTT payload must be {PAYLOAD_SIZE} bytes, got {len(payload)}")
    return payload


class StatusPublisher:
    """送る状態を受け取り、必要なときだけ送る（ADR-0007 / F-10, F-11）。

    - 状態が前回送ったものと違えば送る。
    - 同じでも、前回の送信から heartbeat_seconds たてば時刻だけ新しくして送る。
    - retained・QoS1。サーバーが再起動しても最新の状態をすぐ受け取れる。
    - 接続し直したら（mark_resend）、次の呼び出しで全状態を送り直す。
    """

    def __init__(self, client, topic, elevator_id, heartbeat_seconds=DEFAULT_HEARTBEAT_SECONDS):
        self.client = client
        self.topic = topic
        self.elevator_id = elevator_id
        self.heartbeat_seconds = float(heartbeat_seconds)
        self.last_sent = None
        self.last_sent_at = 0.0
        self._resend = threading.Event()

    def mark_resend(self):
        """接続のたびに呼ぶ（MQTT のスレッドから呼ばれる）。"""
        self._resend.set()

    def publish(self, state: ElevatorState | None, now: float | None = None) -> bool:
        """送ったら True。"""
        if state is None:
            return False
        if not 1 <= state.floor <= 32:
            return False
        if not 1 <= _elevator_id_to_uint16(self.elevator_id) <= 99:
            return False
        if not self.client.is_connected():
            return False
        current = time.time() if now is None else now
        resend = self._resend.is_set()
        changed = state != self.last_sent
        due = current - self.last_sent_at >= self.heartbeat_seconds
        if not (resend or changed or due):
            return False

        if resend:
            # 送信中に再接続が来ても取りこぼさないよう、送る前に下ろす。
            self._resend.clear()
        payload = build_elevator_payload(
            self.elevator_id, state.floor, state.occupancy, state.direction, int(current)
        )
        result = self.client.publish(self.topic, payload, qos=1, retain=True)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            print(f"MQTT送信エラー: {result.rc}", flush=True)
            if resend:
                self._resend.set()
            return False
        self.last_sent = state
        self.last_sent_at = current
        reason = "接続" if resend else ("変化" if changed else "ハートビート")
        print(f"--- [{reason}] MQTT送信 bytes={len(payload)} hex={payload.hex().upper()}", flush=True)
        return True
