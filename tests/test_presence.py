import unittest
from unittest.mock import patch, Mock
from datetime import datetime, timezone, timedelta

from presence import PresenceMonitor
from config import MQTT_TOPIC, MOTION_OCCUPIED_WINDOW_SECONDS, ZERO_UNOCCUPIED_GRACE_SECONDS


@patch('presence.mqtt.Client')
class TestPresenceMonitor(unittest.TestCase):
    def test_constructor_starts_client(self, mock_client_cls):
        mock_client = mock_client_cls.return_value
        pm = PresenceMonitor()
        mock_client.connect.assert_called_once()
        mock_client.loop_start.assert_called_once()
        # ensure callbacks were assigned to instance methods
        # bound method objects are freshly created on attribute access, so compare
        # the bound method's __self__ (the instance) and __func__ (the function) instead
        self.assertEqual(getattr(mock_client.on_connect, "__self__", None), pm)
        self.assertEqual(getattr(mock_client.on_connect, "__func__", None), getattr(pm._on_connect, "__func__", None))
        self.assertEqual(getattr(mock_client.on_message, "__self__", None), pm)
        self.assertEqual(getattr(mock_client.on_message, "__func__", None), getattr(pm._on_message, "__func__", None))

    def test_on_connect_subscribes(self, mock_client_cls):
        mock_client = mock_client_cls.return_value
        pm = PresenceMonitor()
        # call the on_connect callback and assert subscribe called
        pm._on_connect(mock_client, None, None, 0)
        mock_client.subscribe.assert_called_once_with(MQTT_TOPIC)

    def test_on_message_sets_last_motion(self, mock_client_cls):
        pm = PresenceMonitor()
        msg = Mock()
        msg.payload = b'1'
        pm._on_message(None, None, msg)
        self.assertIsNotNone(pm.last_motion_time)
        self.assertTrue(pm.is_occupied())

    def test_on_message_recognizes_variants(self, mock_client_cls):
        pm = PresenceMonitor()
        for payload in (b'on', b'true', b'True'):
            pm.last_motion_time = None
            msg = Mock(); msg.payload = payload
            pm._on_message(None, None, msg)
            self.assertIsNotNone(pm.last_motion_time)

        # zero/false variants
        pm.last_zero_time = None
        for payload in (b'0', b'off', b'false', b'False'):
            msg = Mock(); msg.payload = payload
            pm._on_message(None, None, msg)
            self.assertIsNotNone(pm.last_zero_time)

    def test_is_occupied_motion_timeout(self, mock_client_cls):
        pm = PresenceMonitor()
        pm.last_motion_time = datetime.now(timezone.utc) - timedelta(seconds=MOTION_OCCUPIED_WINDOW_SECONDS + 10)
        self.assertFalse(pm.is_occupied())

    def test_is_occupied_zero_grace(self, mock_client_cls):
        pm = PresenceMonitor()
        # recent zero => considered occupied (within grace)
        pm.last_zero_time = datetime.now(timezone.utc) - timedelta(seconds=ZERO_UNOCCUPIED_GRACE_SECONDS - 5)
        self.assertTrue(pm.is_occupied())
        # older zero => not occupied
        pm.last_zero_time = datetime.now(timezone.utc) - timedelta(seconds=ZERO_UNOCCUPIED_GRACE_SECONDS + 5)
        self.assertFalse(pm.is_occupied())


if __name__ == '__main__':
    unittest.main()
