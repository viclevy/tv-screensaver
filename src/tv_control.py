# tv_control.py
import ipaddress
import logging
import socket
import subprocess
import re
import requests
from config import USE_TV_API_CHECK, TV_HOSTNAME, TV_IP

logger = logging.getLogger(__name__)


def _is_private_ip(ip):
    try:
        return ipaddress.ip_address(ip).is_private
    except ValueError:
        return False


def _resolve_tv_ips():
    """Return a list of IP addresses to try for the Samsung local API.

    If TV_HOSTNAME is set the hostname is resolved via DNS/mDNS, which may
    return multiple addresses (e.g. one for WiFi, one for wired Ethernet).
    All of them are returned so the caller can try each until one responds.
    Falls back to TV_IP when no hostname is configured, when resolution fails,
    or when resolution "succeeds" but returns only public (non-LAN) addresses
    — this happens if a router stops serving a local DNS/DHCP-hostname entry
    for the TV and the query falls through to public DNS instead; a resolved
    address is not necessarily a USEFUL one.
    """
    if TV_HOSTNAME:
        logger.debug("Resolving TV hostname: %s", TV_HOSTNAME)
        try:
            infos = socket.getaddrinfo(TV_HOSTNAME, 8001, proto=socket.IPPROTO_TCP)
            all_ips = list({info[4][0] for info in infos})  # deduplicate
            ips = [ip for ip in all_ips if _is_private_ip(ip)]
            if ips:
                logger.debug("Resolved %s -> %s", TV_HOSTNAME, ips)
                return ips
            if all_ips:
                logger.debug(
                    "Hostname %s resolved to non-LAN address(es) %s — ignoring, falling back to TV_IP",
                    TV_HOSTNAME, all_ips,
                )
            else:
                logger.debug("Hostname %s resolved but returned no addresses", TV_HOSTNAME)
        except OSError as e:
            logger.debug("Hostname resolution failed for %s: %s — falling back to TV_IP", TV_HOSTNAME, e)
    if TV_IP:
        logger.debug("Using static TV_IP: %s", TV_IP)
    else:
        logger.debug("No TV_HOSTNAME or TV_IP configured — returning empty list")
    return [TV_IP] if TV_IP else []


def _get_local_cec_logical_address(scan_output):
    """Best-effort parse of local CEC logical address from cec-client scan output."""
    m = re.search(r"logical address\(es\)\s*[:=]\s*.*?\((\d+)\)", scan_output, flags=re.IGNORECASE | re.DOTALL)
    if not m:
        logger.debug("Could not parse local CEC logical address from scan output")
        return None
    try:
        addr = int(m.group(1))
        logger.debug("Local CEC logical address: %d", addr)
        return addr
    except (TypeError, ValueError) as e:
        logger.debug("Failed to parse CEC logical address value '%s': %s", m.group(1), e)
        return None


def _device_section(scan_output, logical_address):
    """Return the raw text block for a device number, or None.

    cec-client prints device numbers in hex (e.g. "device #B:" for address
    11), so the lookup must format logical_address as hex, not decimal.
    """
    pattern = rf"device\s*#\s*{logical_address:X}\s*:([\s\S]*?)(?:\n\s*device\s*#\s*[0-9A-Fa-f]+\s*:|\Z)"
    m = re.search(pattern, scan_output, flags=re.IGNORECASE)
    return m.group(1) if m else None


def _device_section_active_source(scan_output, logical_address):
    """Return True/False if active source status for the given device section is parsed, else None."""
    section = _device_section(scan_output, logical_address)
    if section is None:
        logger.debug("No device section found for logical address %s", logical_address)
        return None
    active = re.search(r"active source\s*:\s*(yes|no)", section, flags=re.IGNORECASE)
    if not active:
        logger.debug("No active source field in device #%X section", logical_address)
        return None
    result = active.group(1).lower() == "yes"
    logger.debug("Device #%X active source: %s", logical_address, result)
    return result


def _device_section_vendor(scan_output, logical_address):
    """Return the vendor string for a device section, or None."""
    section = _device_section(scan_output, logical_address)
    if section is None:
        return None
    vendor = re.search(r"vendor\s*:\s*(.+)", section, flags=re.IGNORECASE)
    return vendor.group(1).strip() if vendor else None


# Default vendor/osd identity libcec (and therefore cec-client) reports for
# itself when no custom name is configured — this app never sets one, so
# this is how we recognize the Pi's own device row in a scan dump when we
# can't otherwise pin down our own logical address (see tv_input_is_pi).
_OWN_ADAPTER_VENDOR = "pulse eight"

def tv_is_on():
    """
    Primary check: use cec-client query (pow 0) and parse.
    Secondary optional check: Samsung local API (if USE_TV_API_CHECK and TV_IP set).
    Returns True if TV is on; False otherwise.
    """
    # Optionally use Samsung local API if user wants it.
    # Try every resolved IP (covers both WiFi and wired Ethernet addresses).
    if USE_TV_API_CHECK:
        logger.debug("tv_is_on: trying Samsung local API")
        for ip in _resolve_tv_ips():
            logger.debug("tv_is_on: querying http://%s:8001/api/v2/", ip)
            try:
                r = requests.get(f"http://{ip}:8001/api/v2/", timeout=2)
                logger.debug("tv_is_on: API response %d from %s", r.status_code, ip)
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
                    logger.debug("tv_is_on: power_state from API: %r", power_state)
                    if power_state:
                        result = str(power_state).lower() == "on"
                        logger.debug("tv_is_on: API result -> %s", result)
                        return result
            except Exception as e:
                logger.debug("tv_is_on: API request to %s failed: %s", ip, e)
                continue

    # fallback to cec-client
    logger.debug("tv_is_on: falling back to cec-client pow query")
    try:
        cmd = 'echo "pow 0" | cec-client -s -d 1'
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=5)
        out = (p.stdout or "") + (p.stderr or "")
        logger.debug("tv_is_on: cec pow output: %r", out.strip())
        out_low = out.lower()
        if "power status: on" in out_low:
            logger.debug("tv_is_on: cec -> on")
            return True
        if "power status: standby" in out_low:
            logger.debug("tv_is_on: cec -> standby (off)")
            return False
        # last-resort: see if 'on' appears
        if "on" in out_low and "standby" not in out_low:
            logger.debug("tv_is_on: cec last-resort 'on' match -> True")
            return True
        logger.debug("tv_is_on: cec output inconclusive — returning False")
    except Exception as e:
        logger.debug("tv_is_on: cec-client failed: %s", e)
    return False


def tv_input_is_pi():
    """
    Return whether the Raspberry Pi is currently the active HDMI-CEC source.

    Returns:
      - True: Pi source detected as active
      - False: another device is definitively the active source
      - None: could not determine source status (e.g. manual switch via remote)
    """
    logger.debug("tv_input_is_pi: running cec-client scan")
    try:
        # -d 1 suppresses the verbose CEC initialization that cec-client
        # performs at higher debug levels, including Active Source broadcasts
        # that would switch the TV's input to the Pi.
        cmd = 'echo "scan" | cec-client -s -d 1'
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=15)
        out = (p.stdout or "") + (p.stderr or "")
        logger.debug("tv_input_is_pi: scan output (%d chars): %r", len(out), out[:500])
        if not out.strip():
            logger.debug("tv_input_is_pi: empty scan output — returning None")
            return None

        logical_address = _get_local_cec_logical_address(out)
        if logical_address is None:
            # The "logical address(es)" banner only appears at higher
            # cec-client verbosity, which we deliberately avoid (-d 1) so the
            # Pi doesn't blast an Active Source announcement on every check.
            # That means this almost never resolves — fall back to
            # identifying our own device row in the bus dump by its known
            # libcec identity instead of by a freshly-negotiated address.
            logger.debug("tv_input_is_pi: could not determine local CEC address — trying vendor match")
            for m in re.finditer(r"device\s*#\s*([0-9a-fA-F]+)\s*:", out):
                dev_addr = int(m.group(1), 16)
                vendor = _device_section_vendor(out, dev_addr)
                if vendor and vendor.lower() == _OWN_ADAPTER_VENDOR:
                    logical_address = dev_addr
                    logger.debug("tv_input_is_pi: matched own device by vendor at #%X", dev_addr)
                    break
            else:
                logger.debug("tv_input_is_pi: no device matched our vendor identity — returning None")
                return None

        pi_active = _device_section_active_source(out, logical_address)
        logger.debug("tv_input_is_pi: Pi (addr=%X) active source: %r", logical_address, pi_active)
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
                logger.debug("tv_input_is_pi: device #%X claims active source — returning False", dev_addr)
                return False  # another device is definitively active

        logger.debug("tv_input_is_pi: no device claims active source — returning None (indeterminate)")
        return None  # no device claims active source — indeterminate
    except Exception as e:
        logger.debug("tv_input_is_pi: exception during scan: %s", e)
        return None

def turn_tv_on():
    logger.debug("turn_tv_on: sending CEC 'on 0'")
    try:
        subprocess.run('echo "on 0" | cec-client -s -d 1', shell=True, timeout=15)
        logger.debug("turn_tv_on: command sent")
    except Exception as e:
        logger.debug("turn_tv_on: failed: %s", e)

def switch_to_pi_input():
    """Broadcast CEC Active Source so the TV switches its input to the Pi's HDMI port."""
    logger.debug("switch_to_pi_input: sending CEC 'as'")
    try:
        subprocess.run('echo "as" | cec-client -s -d 1', shell=True, timeout=15)
        logger.debug("switch_to_pi_input: command sent")
    except Exception as e:
        logger.debug("switch_to_pi_input: failed: %s", e)

def turn_tv_off():
    logger.debug("turn_tv_off: sending CEC 'standby 0'")
    try:
        subprocess.run('echo "standby 0" | cec-client -s -d 1', shell=True, timeout=15)
        logger.debug("turn_tv_off: command sent")
    except Exception as e:
        logger.debug("turn_tv_off: failed: %s", e)
