# slideshow.py
import io
import os
import subprocess
import time
import logging
from datetime import datetime

from PIL import Image, ImageOps
import pillow_heif
pillow_heif.register_heif_opener()

os.environ.setdefault('SDL_VIDEODRIVER', 'kmsdrm')
os.environ.setdefault('SDL_NOMOUSE', '1')

import pygame

from config import IMAGE_SECONDS, VIDEO_MAX_SECONDS

logger = logging.getLogger(__name__)

FONT_PATH = '/usr/local/share/fonts/static/Merriweather_48pt-Regular.ttf'
FONT_SIZE = 80
TEXT_BG_COLOR = (0, 0, 0, 160)
TEXT_FG_COLOR = (255, 255, 255)
TEXT_MARGIN_TOP = 50
TEXT_MARGIN_RIGHT = 60
TEXT_PADDING_X = 28
TEXT_PADDING_Y = 14


def _write_srt(srt_path, text, duration_seconds):
    """Write a single-entry SRT subtitle file covering the full playback duration."""
    end = duration_seconds + 10  # small buffer beyond expected duration
    h, rem = divmod(end, 3600)
    m, s = divmod(rem, 60)
    with open(srt_path, 'w') as f:
        f.write(f"1\n00:00:00,000 --> {h:02d}:{m:02d}:{s:02d},000\n{text}\n")


class SlideshowPlayer:
    def __init__(self):
        pygame.init()
        self.screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN | pygame.NOFRAME)
        self.screen_w, self.screen_h = self.screen.get_size()
        pygame.mouse.set_visible(False)
        self.font = pygame.font.Font(FONT_PATH, FONT_SIZE)
        logger.info("SlideshowPlayer initialized (pygame %dx%d + cvlc video)",
                     self.screen_w, self.screen_h)

    def _init_display(self):
        """(Re-)initialize the pygame display after yielding DRM to cvlc."""
        self.screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN | pygame.NOFRAME)
        self.screen_w, self.screen_h = self.screen.get_size()
        pygame.mouse.set_visible(False)

    def _fmt_timestamp(self, creation_time_iso):
        if creation_time_iso:
            dt = datetime.fromisoformat(creation_time_iso.replace('Z', '+00:00'))
        else:
            dt = datetime.now()
        day = dt.day
        suffix = 'th' if 11 <= day <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(day % 10, 'th')
        return dt.strftime(f'%b {day}{suffix}, %Y')

    def _prerender(self, path, timestamp_text):
        """Load image, scale to fit screen, overlay timestamp. Returns a Surface."""
        # Use Pillow to apply EXIF orientation (phone photos store rotation metadata)
        pil_img = Image.open(path)
        pil_img = ImageOps.exif_transpose(pil_img)
        pil_img = pil_img.convert('RGB')
        raw = pil_img.tobytes()
        img = pygame.image.frombuffer(raw, pil_img.size, 'RGB').convert()
        img_w, img_h = img.get_size()
        scale = min(self.screen_w / img_w, self.screen_h / img_h)
        new_w = int(img_w * scale)
        new_h = int(img_h * scale)
        scaled = pygame.transform.smoothscale(img, (new_w, new_h))

        canvas = pygame.Surface((self.screen_w, self.screen_h)).convert()
        canvas.fill((0, 0, 0))
        canvas.blit(scaled, ((self.screen_w - new_w) // 2, (self.screen_h - new_h) // 2))

        if timestamp_text:
            text_surface = self.font.render(timestamp_text, True, TEXT_FG_COLOR)
            tw, th = text_surface.get_size()
            bg_surface = pygame.Surface(
                (tw + TEXT_PADDING_X * 2, th + TEXT_PADDING_Y * 2), pygame.SRCALPHA
            )
            bg_surface.fill(TEXT_BG_COLOR)
            bx = self.screen_w - TEXT_MARGIN_RIGHT - bg_surface.get_width()
            by = TEXT_MARGIN_TOP
            canvas.blit(bg_surface, (bx, by))
            canvas.blit(text_surface, (bx + TEXT_PADDING_X, by + TEXT_PADDING_Y))

        return canvas

    def clear_screen(self):
        """Fill the display with black (called when the screensaver goes idle)."""
        try:
            self.screen.fill((0, 0, 0))
            pygame.display.flip()
        except Exception:
            logger.exception("clear_screen error")

    def display_image(self, path, creation_time_iso=None, duration=IMAGE_SECONDS):
        """Display an image fullscreen for duration seconds with timestamp overlay."""
        try:
            ts = self._fmt_timestamp(creation_time_iso)
            surface = self._prerender(path, ts)
            self.screen.blit(surface, (0, 0))
            pygame.display.flip()
            logger.info(f"Displaying image: {path}")
            time.sleep(duration)
        except Exception:
            logger.exception("display_image error")

    def play_video(self, path, creation_time_iso=None, max_seconds=VIDEO_MAX_SECONDS):
        """Play a video fullscreen for up to max_seconds, muted, with timestamp subtitle."""
        srt_path = path + '.srt'
        try:
            ts = self._fmt_timestamp(creation_time_iso)
            _write_srt(srt_path, ts, max_seconds)

            # Release pygame display so cvlc can use DRM
            pygame.display.quit()
            time.sleep(0.5)

            cmd = [
                'cvlc',
                '--fullscreen',
                '--quiet',
                '--no-video-title-show',
                '--no-audio',
                f'--sub-file={srt_path}',
                '--freetype-font=Merriweather',
                '--play-and-exit',
                path,
            ]
            logger.info(f"Playing video: {path}")
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                proc.wait(timeout=max_seconds)
            except subprocess.TimeoutExpired:
                logger.info(f"Video reached max duration ({max_seconds}s), stopping")
                proc.terminate()
                proc.wait(timeout=5)
        except Exception:
            logger.exception("play_video error")
        finally:
            try:
                os.remove(srt_path)
            except OSError:
                pass
            # Re-initialize pygame display
            self._init_display()

    def cleanup(self):
        """Release pygame resources."""
        pygame.quit()
