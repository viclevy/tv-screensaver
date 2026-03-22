# presence.py
import threading
from datetime import datetime, timezone
import paho.mqtt.client as mqtt
from config import MQTT_BROKER, MQTT_PORT, MQTT_TOPIC, MOTION_OCCUPIED_WINDOW_SECONDS, ZERO_UNOCCUPIED_GRACE_SECONDS

class PresenceMonitor:
    def __init__(self):
        """Start an MQTT client and track timestamps of recent motion events.

        This will subscribe to `MQTT_TOPIC` and record last motion/zero timestamps
        for `is_occupied()` checks.
        """
        self.last_motion_time = None   # when payload==1 occurred (UTC)
        self.last_zero_time = None     # when payload==0 occurred (UTC)
        self._lock = threading.Lock()
        self.client = mqtt.Client()
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.connect(MQTT_BROKER, MQTT_PORT)
        self.client.loop_start()

    def _on_connect(self, client, userdata, flags, rc):
        """MQTT on_connect callback: subscribe to the configured topic."""
        client.subscribe(MQTT_TOPIC)

    def _on_message(self, client, userdata, msg):
        """MQTT on_message callback: decode payload and update motion timestamps."""
        payload = msg.payload.decode().strip()
        now = datetime.now(timezone.utc)
        with self._lock:
            if payload in ("1", "on", "true", "True"):
                self.last_motion_time = now
            elif payload in ("0", "off", "false", "False"):
                self.last_zero_time = now

    def is_occupied(self):
        """
        Occupied if:
          - last motion within MOTION_OCCUPIED_WINDOW_SECONDS
        OR
          - last_zero_time exists and less than ZERO_UNOCCUPIED_GRACE_SECONDS ago
        """
        now = datetime.now(timezone.utc)
        with self._lock:
            if self.last_motion_time is not None:
                delta = (now - self.last_motion_time).total_seconds()
                if delta <= MOTION_OCCUPIED_WINDOW_SECONDS:
                    return True
            if self.last_zero_time is not None:
                delta0 = (now - self.last_zero_time).total_seconds()
                if delta0 < ZERO_UNOCCUPIED_GRACE_SECONDS:
                    return True
        return False
