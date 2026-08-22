# config.py -- read from environment variables or use defaults

import os

# MQTT (presence)
MQTT_BROKER = os.getenv('MQTT_BROKER', 'localhost')
MQTT_PORT = int(os.getenv('MQTT_PORT', 1883))
MQTT_TOPIC = os.getenv('MQTT_TOPIC', 'rtl_433/devices/motion/event')

HOME_DIR = os.getenv('HOME_DIR', os.path.dirname(os.path.abspath(__file__)))

# Google Drive Service Account (download from Google Cloud Console)
SERVICE_ACCOUNT_FILE = os.getenv('GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE',
                                  f"{HOME_DIR}/service_account.json")

# Google Drive folder containing screensaver media
FOLDER_NAME = os.getenv('GOOGLE_DRIVE_FOLDER_NAME', 'Screensaver')

# Temporary download dir for media items
TMP_DIR = os.getenv('TMP_DIR', '/tmp/tv-screensaver')

# Slideshow config
IMAGE_SECONDS = int(os.getenv('IMAGE_SECONDS', 20))
VIDEO_MAX_SECONDS = int(os.getenv('VIDEO_MAX_SECONDS', 30))

# Active hours (local Pi time) in 24-hour clock — defines the window the screensaver is
# allowed to run.  The TV will be turned OFF outside this window even if occupied.
# Must be <= the earliest hour in TURN_ON_SCHEDULE/WEEKEND_TURN_ON_SCHEDULE below, since
# a scheduled turn-on is only attempted while within this window.
ACTIVE_START_HOUR = int(os.getenv('ACTIVE_START_HOUR', 12))  # noon
ACTIVE_END_HOUR = int(os.getenv('ACTIVE_END_HOUR', 22))      # 10 PM

# Scheduled turn-on slots: the screensaver will only initiate powering on the TV at these
# times (24-hour clock).  Each slot has a TURN_ON_WINDOW_MINUTES window; one attempt is
# made per slot per continuous run (if the user turns the TV off it stays off until the
# next slot).  WEEKEND_TURN_ON_SCHEDULE adds extra slots on Saturday/Sunday only.
TURN_ON_SCHEDULE = [(16, 0), (20, 0)]     # every day: 4 PM and 8 PM (edit in config.py)
WEEKEND_TURN_ON_SCHEDULE = [(12, 0)]      # Sat & Sun only: also at noon (edit in config.py)
TURN_ON_WINDOW_MINUTES = 30               # minutes after the slot time to allow a turn-on (edit in config.py)

# Occupancy rules (seconds)
MOTION_OCCUPIED_WINDOW_SECONDS = 35 * 60  # 35 minutes (edit in config.py)
ZERO_UNOCCUPIED_GRACE_SECONDS = 30 * 60   # 30 minutes after payload->0 (edit in config.py)

# TV handling
USE_TV_API_CHECK = os.getenv('USE_TV_API_CHECK', 'True').lower() in ('true', '1', 'yes')
# TV_HOSTNAME is preferred over TV_IP: the hostname is resolved to all current IP addresses
# at check-time, so the TV is reachable whether it is on WiFi or wired Ethernet.
# TV_IP is kept as a fallback when no hostname is configured.
TV_HOSTNAME = os.getenv('TV_HOSTNAME', '')  # e.g. 'SamsungTV.local' or router DHCP name
TV_IP = os.getenv('TV_IP', '')  # fallback static IP (used only when TV_HOSTNAME is unset)
