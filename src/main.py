# main.py -- orchestrator for TV screensaver
import os
import random
import signal
import threading
import time
import logging
import concurrent.futures
from collections import deque
from datetime import datetime, timedelta
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

from config import TMP_DIR, ACTIVE_START_HOUR, ACTIVE_END_HOUR, TURN_ON_SCHEDULE, WEEKEND_TURN_ON_SCHEDULE, TURN_ON_WINDOW_MINUTES
from google_drive import get_drive_service, list_media_files, download_media_item, get_folder_modified_time, check_connectivity
from presence import PresenceMonitor
from tv_control import tv_is_on, turn_tv_on, turn_tv_off, tv_input_is_pi, switch_to_pi_input
from slideshow import SlideshowPlayer
from logging_config import setup_logging

logger = logging.getLogger(__name__)

# ensure tmp dir
os.makedirs(TMP_DIR, exist_ok=True)

# Set by SIGTERM/SIGINT so the main loop exits promptly and runs its cleanup.
# pygame/SDL installs its own SIGTERM handler on init that swallows the signal
# into an unread SDL_QUIT event, so `systemctl stop` would otherwise hang until
# systemd's 90s timeout fires a SIGKILL. We re-register our handler *after*
# SlideshowPlayer() (which calls pygame.init()) to take that back.
_shutdown = threading.Event()


def _request_shutdown(signum, _frame):
    logger.info("Received %s — shutting down gracefully", signal.Signals(signum).name)
    _shutdown.set()

def is_within_active_hours():
    """Return True if current time is within configured active hours."""
    h = datetime.now().hour
    return ACTIVE_START_HOUR <= h < ACTIVE_END_HOUR

def _current_turn_on_slot():
    """Return the slot start datetime if now falls within a scheduled turn-on window, else None."""
    now = datetime.now()
    slots = TURN_ON_SCHEDULE + WEEKEND_TURN_ON_SCHEDULE if now.weekday() >= 5 else TURN_ON_SCHEDULE
    for (h, m) in slots:
        slot_start = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if slot_start <= now < slot_start + timedelta(minutes=TURN_ON_WINDOW_MINUTES):
            return slot_start
    return None

def cleanup_tmp_dir():
    """Remove any files from the temporary directory (best-effort)."""
    try:
        for fname in os.listdir(TMP_DIR):
            path = os.path.join(TMP_DIR, fname)
            if os.path.isfile(path):
                os.remove(path)
    except Exception:
        logger.error("Error cleaning tmp dir")


def main_loop():
    """Primary orchestration loop: monitor presence, manage TV power and slideshows."""
    # ensure logging is configured when this is invoked directly
    if not logging.getLogger().handlers:
        setup_logging()

    logger.info("Starting screensaver main loop")
    presence = PresenceMonitor()
    player = SlideshowPlayer()

    # Register AFTER pygame.init() (inside SlideshowPlayer) so our handlers win
    # over the ones SDL installs for itself.
    signal.signal(signal.SIGTERM, _request_shutdown)
    signal.signal(signal.SIGINT, _request_shutdown)

    def _sleep(seconds):
        """Interruptible sleep. Returns True if shutdown has been requested."""
        return _shutdown.wait(seconds)

    # Validate Google Drive connectivity before doing anything with the TV.
    # Retry with back-off so transient network issues don't leave us stuck.
    CONNECTIVITY_RETRY_DELAYS = [10, 30, 60, 120, 300]  # seconds
    from config import FOLDER_NAME
    service = get_drive_service()
    folder_id = None
    media_files = None

    for attempt, delay in enumerate(CONNECTIVITY_RETRY_DELAYS, 1):
        try:
            folder_id, media_files = check_connectivity(service, FOLDER_NAME)
            break
        except Exception:
            logger.warning(
                "Drive connectivity check failed (attempt %d/%d), retrying in %ds",
                attempt, len(CONNECTIVITY_RETRY_DELAYS), delay, exc_info=True,
            )
            if _sleep(delay):
                logger.info("Shutdown requested during Drive connectivity retry")
                player.cleanup()
                return
    else:
        logger.error("Could not reach Google Drive after %d attempts. Exiting.", len(CONNECTIVITY_RETRY_DELAYS))
        return

    logger.info(f"Drive connectivity OK — {len(media_files)} media files")

    folder_modified_time = get_folder_modified_time(service, folder_id)
    CHANGE_CHECK_INTERVAL = 60    # seconds between quick folder-change checks
    FULL_REFRESH_INTERVAL = 900   # seconds between forced full refreshes
    SOURCE_RECHECK_INTERVAL = 15  # seconds between source checks while paused on non-Pi input
    last_change_check = time.monotonic()
    last_full_refresh = time.monotonic()

    # Fair-shuffle deck: play every item exactly once before reshuffling.
    # deque acts as the draw pile; when empty, refill from the full list.
    def _new_deck(items):
        deck = list(items)
        random.shuffle(deck)
        return deque(deck)

    deck = _new_deck(media_files)

    executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)
    prefetch_future = None
    prefetch_item = None
    tv_status_future = None  # background TV check result
    last_turn_on_attempt = None  # datetime of last scheduled turn-on attempt
    last_slideshow_time: float | None = None  # monotonic time when content was last shown
    manual_override_active = False  # sticky: True once a manual (non-scheduled) session is confirmed

    def _check_tv_status():
        """Run the slow TV checks (Samsung API + CEC scan) in a thread."""
        on = tv_is_on()
        src = tv_input_is_pi() if on else None
        return on, src

    try:
        while True:
            try:
                if _shutdown.is_set():
                    break
                now = time.monotonic()
                needs_refresh = (now - last_full_refresh >= FULL_REFRESH_INTERVAL)

                if not needs_refresh and now - last_change_check >= CHANGE_CHECK_INTERVAL:
                    try:
                        new_mod = get_folder_modified_time(service, folder_id)
                        if new_mod != folder_modified_time:
                            logger.info("Drive folder changed, refreshing media list")
                            needs_refresh = True
                            folder_modified_time = new_mod
                    except Exception:
                        logger.warning("Change check failed", exc_info=True)
                    last_change_check = now

                if needs_refresh:
                    try:
                        new_files = list_media_files(service, folder_id)
                        folder_modified_time = get_folder_modified_time(service, folder_id)
                        if new_files:
                            old_ids = {f['id'] for f in media_files}
                            new_ids = {f['id'] for f in new_files}
                            if old_ids != new_ids:
                                if prefetch_future is not None:
                                    prefetch_future.cancel()
                                    prefetch_future = None
                                    prefetch_item = None
                                media_files = new_files
                                deck = _new_deck(media_files)
                                logger.info(f"Media list changed — reshuffled deck: {len(media_files)} files")
                            else:
                                logger.debug(f"Media list unchanged ({len(media_files)} files), keeping deck")
                    except Exception:
                        logger.exception("Failed to refresh media list")
                    last_full_refresh = now
                    last_change_check = now

                # Determine whether to show content.
                # The TV status check (Samsung API + CEC scan) takes ~12s,
                # so we run it in a background thread while the current image
                # is still on screen.  On the first iteration (or after idle)
                # we must run it synchronously.
                if tv_status_future is not None:
                    try:
                        tv_on, source_status = tv_status_future.result(timeout=25)
                    except Exception:
                        logger.warning("Background TV status check failed", exc_info=True)
                        tv_on, source_status = False, None
                    tv_status_future = None
                else:
                    tv_on, source_status = _check_tv_status()

                # Manual override tracks whether the TV was turned on/switched to the
                # Pi's input by something other than our own schedule.  It must be
                # STICKY across loop iterations: CEC "active source" is a one-time
                # announcement, not a held state, so it naturally decays back to
                # indeterminate (None) within seconds of a device confirming it —
                # even while that device is still genuinely the selected input (e.g.
                # a photo is on screen and nothing is re-announcing over CEC).
                # Recomputing this fresh from a single read each iteration meant an
                # indeterminate read moments after a confirmed True would drop out of
                # manual override and — outside the scheduled hours — cause the app to
                # turn the TV off on someone actively watching it.  Only a DEFINITIVE
                # signal should change the sticky state: True confirms it, False (another
                # device confirmed active) or the TV being off clears it; None leaves it
                # exactly as it was.
                if not tv_on:
                    manual_override_active = False
                elif source_status is True:
                    manual_override_active = True
                elif source_status is False:
                    manual_override_active = False
                manual_override = manual_override_active

                # Occupancy is checked (via is_within_active_hours()/presence.is_occupied()
                # above) before any of the TV/CEC work below runs — if nobody's home and
                # we're not already in a manual-override session, there's nothing to check.
                if manual_override or (is_within_active_hours() and presence.is_occupied()):
                    if not tv_on:
                        slot = _current_turn_on_slot()
                        if slot is not None and (last_turn_on_attempt is None or last_turn_on_attempt < slot):
                            # Re-verify the TV is genuinely off immediately before turning
                            # it on — tv_on above may be a few seconds stale (e.g. a
                            # background check from the prior loop iteration).  We
                            # deliberately do NOT use tv_input_is_pi()'s peripheral
                            # "active source" data for this: CEC active source is a
                            # one-time, latched announcement, not a live status.  A Fire TV
                            # Stick on this bus has been observed reporting
                            # "active source: yes" in 100% of samples across multiple days
                            # regardless of whether the TV was actually on, so it cannot be
                            # used to detect real-time usage — it permanently blocked every
                            # scheduled turn-on.  tv_is_on()'s own polled power status is
                            # the only signal that's actually been shown to track reality.
                            if tv_is_on():
                                logger.info("TV is actually already on — skipping scheduled turn-on.")
                                if _sleep(15):
                                    break
                                continue
                            logger.info(f"Scheduled turn-on at {slot.hour}:{slot.minute:02d} -> turning TV on")
                            last_turn_on_attempt = datetime.now()
                            turn_tv_on()
                            switch_to_pi_input()
                            _sleep(10)  # small delay for TV to wake
                        else:
                            # TV is off and outside the scheduled turn-on window.
                            # If the slideshow was running very recently this is almost
                            # certainly a false-negative from the unreliable TV check —
                            # retry quickly rather than blacking out for 20+ minutes.
                            SLIDESHOW_GRACE_SECONDS = 120
                            recently_active = (
                                last_slideshow_time is not None
                                and time.monotonic() - last_slideshow_time < SLIDESHOW_GRACE_SECONDS
                            )
                            if recently_active:
                                logger.debug(
                                    "TV status check returned off, but slideshow was active "
                                    "recently; retrying in 5 s."
                                )
                                if _sleep(5):
                                    break
                                continue
                            logger.debug("TV off but outside scheduled turn-on window; waiting.")
                            if prefetch_future is not None:
                                prefetch_future.cancel()
                                prefetch_future = None
                                prefetch_item = None
                            cleanup_tmp_dir()
                            player.clear_screen()
                            if _sleep(15):
                                break
                            continue
                    else:
                        if manual_override:
                            logger.info("Manual override: TV on with Pi source — showing content")
                        else:
                            logger.info("TV already on; starting/continuing slideshow")

                    # During scheduled playback (not manual override), pause only
                    # when another device is DEFINITIVELY confirmed as the active
                    # source.  CEC detection is frequently indeterminate (None) —
                    # e.g. the user switched inputs via remote and no device
                    # announced itself — so treat None as "assume OK to play"
                    # rather than pausing; pausing on indeterminate reads leaves
                    # the screensaver permanently blacked out whenever detection
                    # can't get a definitive answer, which in practice is most
                    # of the time.
                    if not manual_override and source_status is False:
                        logger.info("TV source switched away from Pi; pausing screensaver")
                        if prefetch_future is not None:
                            prefetch_future.cancel()
                            prefetch_future = None
                            prefetch_item = None
                        cleanup_tmp_dir()
                        player.clear_screen()
                        if _sleep(SOURCE_RECHECK_INTERVAL):
                            break
                        continue
                    if source_status is None:
                        logger.debug("Could not determine active TV source; continuing slideshow")

                    # Draw next item from the deck
                    if prefetch_future is not None:
                        media_item = prefetch_item
                        try:
                            local = prefetch_future.result()
                        except Exception:
                            logger.error("Prefetch failed for %s", media_item.get("name"))
                            prefetch_future = None
                            prefetch_item = None
                            continue
                        prefetch_future = None
                        prefetch_item = None
                    else:
                        if not deck:
                            deck = _new_deck(media_files)
                            logger.info("All media shown — reshuffled deck")
                        media_item = deck.popleft()
                        logger.info(f"Downloading: {media_item.get('name')} ({len(media_files) - len(deck)}/{len(media_files)})")
                        try:
                            local = download_media_item(media_item)
                        except Exception:
                            logger.error("Download failed for item %s", media_item.get("name"))
                            continue

                    # Kick off prefetch of next item in the background
                    if not deck:
                        deck = _new_deck(media_files)
                        logger.info("All media shown — reshuffled deck")
                    prefetch_item = deck.popleft()
                    logger.info(f"Prefetching: {prefetch_item.get('name')} ({len(media_files) - len(deck)}/{len(media_files)})")
                    prefetch_future = executor.submit(download_media_item, prefetch_item)

                    if _shutdown.is_set():
                        break

                    # Display current item (prefetch and TV status check run concurrently)
                    tv_status_future = executor.submit(_check_tv_status)
                    mime = media_item.get("mimeType", "") or ""
                    if mime.startswith("image"):
                        logger.info(f"Displaying: {media_item.get('name')}")
                        player.display_image(local, media_item.get("takenTime"))
                    elif mime.startswith("video"):
                        logger.info(f"Playing: {media_item.get('name')}")
                        player.play_video(local, media_item.get("takenTime"))
                    else:
                        logger.warning("Unknown mime type: %s", mime)
                    last_slideshow_time = time.monotonic()

                    # Clean up the file we just displayed
                    try:
                        os.remove(local)
                    except Exception:
                        logger.error("Failed to remove downloaded file %s", local)

                    # brief pause then next media
                    _sleep(1)
                else:
                    # not occupied or outside schedule, and no manual override
                    # -> ensure TV off only if Pi didn't trigger a manual override
                    if tv_on:
                        logger.info("Not occupied or outside hours -> turning TV off")
                        turn_tv_off()
                    else:
                        logger.debug("Idle (no motion or outside hours).")
                    # cancel any in-flight prefetch and clean temp dir
                    if prefetch_future is not None:
                        prefetch_future.cancel()
                        prefetch_future = None
                        prefetch_item = None
                    cleanup_tmp_dir()
                    player.clear_screen()
                    if _sleep(15):
                        break
            except Exception:
                logger.exception("Loop exception")
                if _sleep(5):
                    break
    finally:
        logger.info("Main loop exiting — cleaning up")
        executor.shutdown(wait=False)
        cleanup_tmp_dir()
        player.cleanup()

if __name__ == "__main__":
    main_loop()
