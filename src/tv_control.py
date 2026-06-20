# tv_control.py
import socket
import subprocess
import re
import requests
from config import USE_TV_API_CHECK, TV_HOSTNAME, TV_IP


def _resolve_tv_ips():
    """Return a list of IP addresses to try for the Samsung local API.

    If TV_HOSTNAME is set the hostname is resolved via DNS/mDNS, which may
    return multiple addresses (e.g. one for WiFi, one for wired Ethernet).
    All of them are returned so the caller can try each until one responds.
    Falls back to TV_IP when no hostname is configured.
    """
    if TV_HOSTNAME:
        try:
            infos = socket.getaddrinfo(TV_HOSTNAME, 8001, proto=socket.IPPROTO_TCP)
            ips = list({info[4][0] for info in infos})  # deduplicate
            if ips:
                return ips
        except OSError:
            pass  # hostname unresolvable — fall through to TV_IP
    return [TV_IP] if TV_IP else []


def _get_local_cec_logical_address(scan_output):
    """Best-effort parse of local CEC logical address from cec-client scan output."""
    m = re.search(r"logical address\(es\)\s*[:=]\s*.*?\((\d+)\)", scan_output, flags=re.IGNORECASE | re.DOTALL)
    if not m:
        return None
    try:
        return int(m.group(1))
    except (TypeError, ValueError):
        return None


def _device_section_active_source(scan_output, logical_address):
    """Return True/False if active source status for the given device section is parsed, else None."""
    pattern = rf"device\s*#\s*{logical_address}\s*:([\s\S]*?)(?:\n\s*device\s*#\s*\d+\s*:|\Z)"
    m = re.search(pattern, scan_output, flags=re.IGNORECASE)
    if not m:
        return None
    section = m.group(1)
    active = re.search(r"active source\s*:\s*(yes|no)", section, flags=re.IGNORECASE)
    if not active:
        return None
    return active.group(1).lower() == "yes"

def tv_is_on():
    """
    Primary check: use cec-client query (pow 0) and parse.
    Secondary optional check: Samsung local API (if USE_TV_API_CHECK and TV_IP set).
    Returns True if TV is on; False otherwise.
    """
    # Optionally use Samsung local API if user wants it.
    # Try every resolved IP (covers both WiFi and wired Ethernet addresses).
    if USE_TV_API_CHECK:
        for ip in _resolve_tv_ips():
            try:
                r = requests.get(f"http://{ip}:8001/api/v2/", timeout=2)
                if r.status_code == 200:
                    data = r.json()
                    # older/newer Samsung TVs expose slightly different shapes; support both
                    power_state = None
                    if isinstance(data, dict):
                        dev = data.get("device")
                        if isinstance(dev, dict):
                            power_state = dev.get("PowerState")
                        if not power_state:
                            power_state = data.get("powerState") or data.get("PowerState")
                    if power_state:
                        return str(power_state).lower() == "on"
            except Exception:
                continue

    # fallback to cec-client
    try:
        cmd = 'echo "pow 0" | cec-client -s -d 1'
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=3)
        out = (p.stdout or "") + (p.stderr or "")
        out_low = out.lower()
        if "power status: on" in out_low:
            return True
        if "power status: standby" in out_low:
            return False
        # last-resort: see if 'on' appears
        if "on" in out_low and "standby" not in out_low:
            return True
    except Exception:
        pass
    return False


def tv_input_is_pi():
    """
    Return whether the Raspberry Pi is currently the active HDMI-CEC source.

    Returns:
      - True: Pi source detected as active
      - False: another device is definitively the active source
      - None: could not determine source status (e.g. manual switch via remote)
    """
    try:
        # -d 1 suppresses the verbose CEC initialization that cec-client
        # performs at higher debug levels, including Active Source broadcasts
        # that would switch the TV's input to the Pi.
        cmd = 'echo "scan" | cec-client -s -d 1'
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=15)
        out = (p.stdout or "") + (p.stderr or "")
        if not out.strip():
            return None

        logical_address = _get_local_cec_logical_address(out)
        if logical_address is None:
            return None

        pi_active = _device_section_active_source(out, logical_address)
        if pi_active is True:
            return True

        # Pi says "no" — but check whether ANY other device claims active
        # source.  If no device is active, the user likely switched inputs
        # manually via the TV remote and CEC simply doesn't know, so return
        # None rather than a definitive False.
        for m in re.finditer(r"device\s*#\s*([0-9a-fA-F]+)\s*:", out):
            dev_addr = int(m.group(1), 16)
            if dev_addr == logical_address:
                continue
            if _device_section_active_source(out, dev_addr) is True:
                return False  # another device is definitively active

        return None  # no device claims active source — indeterminate
    except Exception:
        return None

def turn_tv_on():
    try:
        subprocess.run('echo "on 0" | cec-client -s -d 1', shell=True, timeout=5)
    except Exception:
        pass

def switch_to_pi_input():
    """Broadcast CEC Active Source so the TV switches its input to the Pi's HDMI port."""
    try:
        subprocess.run('echo "as" | cec-client -s -d 1', shell=True, timeout=5)
    except Exception:
        pass

def turn_tv_off():
    try:
        subprocess.run('echo "standby 0" | cec-client -s -d 1', shell=True, timeout=5)
    except Exception:
        pass
