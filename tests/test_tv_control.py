import unittest
from unittest.mock import patch, Mock

# Tests rely on PYTHONPATH being set (for example via .env / VS Code settings)
from tv_control import tv_is_on, turn_tv_on, turn_tv_off, tv_input_is_pi
import tv_control

class TestTVControl(unittest.TestCase):
    def tearDown(self):
        # reset module-level flags to defaults to avoid cross-test pollution
        tv_control.USE_TV_API_CHECK = False
        tv_control.TV_IP = None

    @patch('tv_control.requests.get')
    def test_api_reports_on(self, mock_get):
        tv_control.USE_TV_API_CHECK = True
        tv_control.TV_IP = '1.2.3.4'
        resp = Mock()
        resp.status_code = 200
        resp.json.return_value = {'device': {'PowerState': 'on'}}
        mock_get.return_value = resp

        self.assertTrue(tv_is_on())
        mock_get.assert_called_once_with('http://1.2.3.4:8001/api/v2/', timeout=2)

    @patch('tv_control.requests.get')
    def test_api_reports_off(self, mock_get):
        tv_control.USE_TV_API_CHECK = True
        tv_control.TV_IP = '1.2.3.4'
        resp = Mock()
        resp.status_code = 200
        resp.json.return_value = {'powerState': 'off'}
        mock_get.return_value = resp

        self.assertFalse(tv_is_on())

    @patch('tv_control.requests.get')
    @patch('tv_control.subprocess.run')
    def test_api_fails_fallback_to_cec_on(self, mock_run, mock_get):
        tv_control.USE_TV_API_CHECK = True
        tv_control.TV_IP = '1.2.3.4'
        mock_get.side_effect = Exception("network")
        # simulate cec-client output indicating on
        cp = Mock()
        cp.stdout = "logical address: 0\npower status: on\n"
        cp.stderr = ""
        mock_run.return_value = cp

        self.assertTrue(tv_is_on())
        mock_run.assert_called()  # ensure fallback called

    @patch('tv_control.subprocess.run')
    def test_cec_reports_standby(self, mock_run):
        tv_control.USE_TV_API_CHECK = False
        tv_control.TV_IP = None
        cp = Mock()
        cp.stdout = "some text\npower status: standby\n"
        cp.stderr = ""
        mock_run.return_value = cp

        self.assertFalse(tv_is_on())

    @patch('tv_control.subprocess.run')
    def test_cec_last_resort_on_detection(self, mock_run):
        tv_control.USE_TV_API_CHECK = False
        tv_control.TV_IP = None
        cp = Mock()
        cp.stdout = "DEVICE RESPONDED: ON MODE\n"
        cp.stderr = ""
        mock_run.return_value = cp

        self.assertTrue(tv_is_on())

    @patch('tv_control.subprocess.run')
    def test_cec_exceptions_return_false(self, mock_run):
        tv_control.USE_TV_API_CHECK = False
        tv_control.TV_IP = None
        mock_run.side_effect = Exception("cec missing")
        self.assertFalse(tv_is_on())

    @patch('tv_control.subprocess.run')
    def test_tv_input_is_pi_true_when_active(self, mock_run):
        cp = Mock()
        cp.stdout = """
logical address(es): Playback 1 (4)
device #0: TV
active source: no
device #4: Playback 1
active source: yes
"""
        cp.stderr = ""
        mock_run.return_value = cp

        self.assertTrue(tv_input_is_pi())

    @patch('tv_control.subprocess.run')
    def test_tv_input_is_pi_false_when_not_active(self, mock_run):
        cp = Mock()
        cp.stdout = """
logical address(es): Playback 1 (4)
device #4: Playback 1
active source: no
"""
        cp.stderr = ""
        mock_run.return_value = cp

        self.assertFalse(tv_input_is_pi())

    @patch('tv_control.subprocess.run')
    def test_tv_input_is_pi_none_when_not_parsable(self, mock_run):
        cp = Mock()
        cp.stdout = "scan output without logical address"
        cp.stderr = ""
        mock_run.return_value = cp

        self.assertIsNone(tv_input_is_pi())

    @patch('tv_control.subprocess.run')
    def test_tv_input_is_pi_none_on_exception(self, mock_run):
        mock_run.side_effect = Exception("cec error")
        self.assertIsNone(tv_input_is_pi())

    @patch('tv_control.subprocess.run')
    def test_turn_tv_on_calls_subprocess(self, mock_run):
        turn_tv_on()
        mock_run.assert_called_once_with('echo "on 0" | cec-client -s -d 1', shell=True, timeout=15)

    @patch('tv_control.subprocess.run')
    def test_turn_tv_off_calls_subprocess(self, mock_run):
        turn_tv_off()
        mock_run.assert_called_once_with('echo "standby 0" | cec-client -s -d 1', shell=True, timeout=15)

if __name__ == '__main__':
    unittest.main()