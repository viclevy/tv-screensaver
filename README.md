TV Screensaver — README
-----------------------

Almost all of us are carrying a phone in our pocket these days and use it to take pictures we hardly ever consume. This project is intended to offer a way to consume some of these memories by displaying it on your livingroom tv when it is not being used.

Overview
--------
This project displays pictures and videos from Google Drive on a TV as a screensaver using a Raspberry Pi 4. It:
- Uses the Google Drive API to fetch pictures and videos from a designated folder.
- Uses HDMI-CEC to control the TV (wake/sleep via scheduled time slots).
- Uses MQTT motion messages for occupancy detection (your motion sensor topic).
- Auto-plays a slideshow of media with configurable intervals and automatically refreshes when the Google Drive folder is updated.
- Pauses playback if the TV input is switched away from the Pi, and resumes when switched back.

Pre-reqs
--------
1. Raspberry Pi 4 with Raspberry Pi OS Bookworm (64-bit).
2. HDMI connected to TV (CEC/Anynet+ enabled on TV).
3. Python 3 and a virtual environment.
4. Google Drive folder containing pictures and/or videos.

Install system packages
-----------------------
sudo apt update
sudo apt install -y cec-utils vlc python3-pip python3-venv

Install Python dependencies
----------------------------
cd /home/vic/workspaces/tv-screensaver
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

Core Concepts
--------------
**Occupancy Detection:**
The screensaver monitors an MQTT motion sensor topic. It considers the space "occupied" if:
- A motion event (payload: `1`, `on`, `true`, `True`) arrived within the last 35 minutes, OR
- A no-motion event (payload: `0`, `off`, `false`, `False`) arrived within the last 30 minutes (grace period)

The grace period allows the screensaver to stay on briefly after motion stops, preventing chattering.

**Scheduled Turn-On:**
The TV is only powered on during configured time windows (default: 4 PM and 8 PM, with a 30-minute window each).
This prevents the screensaver from waking the TV at unexpected times. If the TV is manually turned off, it will remain off until the next scheduled window.

**TV Source Detection:**
The screensaver monitors the TV's active HDMI input via CEC. If the user switches to a different input, playback pauses until the Pi input is selected again.

**Media Refresh:**
The screensaver periodically checks the Google Drive folder for changes (every 60 seconds). If media is added/removed, the list automatically refreshes without restarting the app.

**Photo Timestamps:**
Images and videos display their capture time as a subtitle. The screensaver prefers EXIF metadata; if unavailable, it uses the Google Drive upload date.

Edit config
-----------
Edit src/config.py to match your MQTT broker, motion sensor topic, active hours, scheduled turn-on times, and Google Drive setup.

Google Drive Setup (Service Account)
------------------------------------
1. Go to Google Cloud Console.
2. Create a new project (or use existing).
3. Enable "Google Drive API".
4. Navigate to Credentials and create a Service Account.
5. Generate a JSON key for the service account.
6. Save the JSON key as src/service_account.json (or update SERVICE_ACCOUNT_FILE in config.py).
7. In Google Drive, create a folder for your screensaver media (e.g., "Screensaver").
8. Share that folder with the service account email address (found in the JSON key).
9. Update the FOLDER_NAME in config.py to match your folder name.

Configuration Options
---------------------
Key settings in src/config.py:

**MQTT:**
- MQTT_BROKER, MQTT_PORT: Broker address and port
- MQTT_TOPIC: Motion sensor topic to subscribe to
- MOTION_OCCUPIED_WINDOW_SECONDS: How long motion stays "on" (default: 35 min)
- ZERO_UNOCCUPIED_GRACE_SECONDS: Grace period after motion stops (default: 30 min)

**Slideshow Timing:**
- IMAGE_SECONDS: How long images display (default: 15 seconds)
- VIDEO_MAX_SECONDS: Max video duration before stopping (default: 30 seconds)

**Active Hours:**
- ACTIVE_START_HOUR, ACTIVE_END_HOUR: 24-hour clock window when screensaver can run (default: 1 PM to 10 PM)
- Outside these hours, TV is turned off regardless of occupancy

**Scheduled Turn-On:**
- TURN_ON_SCHEDULE: List of (hour, minute) tuples to allow TV power-on (default: 4 PM and 8 PM)
- TURN_ON_WINDOW_MINUTES: Minutes after each slot when power-on is allowed (default: 30)

**TV Control:**
- USE_TV_API_CHECK: Set to True to use Samsung local API (requires TV_IP)
- TV_IP: Local IP of Samsung TV for API power status checks (optional)

Auto-start on boot (headless / kiosk setup)
--------------------------------------------
The screensaver runs on the physical console (tty1) using VLC for display — no X server or
Wayland compositor is needed. It auto-starts when the Pi boots via autologin on tty1 and
a startup script in ~/.bash_profile.

**Note:** The ~/.bash_profile configuration must be added manually. Here is how to set it up:

1. Configure autologin for your user on tty1:
   sudo mkdir -p /etc/systemd/system/getty@tty1.service.d
   sudo tee /etc/systemd/system/getty@tty1.service.d/autologin.conf << EOF
   [Service]
   ExecStart=
   ExecStart=-/sbin/agetty --autologin YOUR_USERNAME --noclear %I $TERM
   EOF
   sudo systemctl daemon-reload

2. Create/edit ~/.bash_profile to start the screensaver on tty1 with auto-restart:
   Edit or create ~/.bash_profile and add the following block:

   if [ "$(tty)" = "/dev/tty1" ]; then
       cd /home/vic/workspaces/tv-screensaver
       while true; do
           .venv/bin/python -m src.main
           sleep 5
       done
   fi

   This runs the screensaver in a restart loop, auto-restarting after crashes with a 5-second delay.

After a reboot, the screensaver will start automatically on the TV.

Monitoring / troubleshooting
-----------------------------
View live screensaver logs from SSH:
   tail -f /tmp/tv-screensaver.log

Check if the screensaver process is running:
   pgrep -a python

Stop the screensaver temporarily (kills current instance; autologin will restart it):
   pkill -f main.py

To permanently stop autologin:
   sudo systemctl disable getty@tty1.service

Notes & tuning
--------------
- The slideshow cycles through all media in the Google Drive folder, shuffled each cycle.
- Videos are muted and play for a configurable duration (VIDEO_MAX_SECONDS in config.py).
- Motion detection via MQTT can trigger the TV to wake/sleep based on occupancy and scheduled windows.
- The screensaver automatically detects when the TV is switched to a different input and pauses playback.
- Media is prefetched in the background while the current item plays, improving responsiveness.
- Media is downloaded to /tmp/tv-screensaver before playback and deleted afterward.
- Active hours are configured in config.py (ACTIVE_START_HOUR / ACTIVE_END_HOUR).
- If the TV occasionally doesn't report correct power state via CEC, set USE_TV_API_CHECK=True and
  supply TV_IP (supports local API on some Samsung TVs).

Enjoy your TV screensaver!
