import io
import os
import platform
import struct
import zlib
from dataclasses import dataclass

from errors import AgentError, classify_desktop

try:
    import desktop_core as _core
    _IMPORT_PROBLEM = None
except Exception as exc:
    _core = None
    _IMPORT_PROBLEM = f"{type(exc).__name__}: {exc}"

try:
    from PIL import Image
    HAVE_PIL = True
except ImportError:
    Image = None
    HAVE_PIL = False


@dataclass
class Screenshot:
    png: bytes
    width: int          # real screen size
    height: int
    sent_width: int     # size the model sees (may be smaller)
    sent_height: int


def _placeholder_png(width, height):
    rows = b"".join(b"\x00" + b"\x20\x2a\x38" * width for _ in range(height))

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def _distro():
    try:
        with open("/etc/os-release", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("PRETTY_NAME="):
                    return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return None


class Desktop:
    def __init__(self, cfg):
        self.cfg = cfg
        self.dry_run = cfg.dry_run
        self.ready = self.dry_run or _core is not None

    def probe(self):
        system = platform.system()
        if system == "Linux":
            session = os.getenv("XDG_SESSION_TYPE", "unknown")
            name = f"Linux ({_distro() or 'unknown distro'}, session: {session})"
        else:
            name = f"{system} {platform.release()}"
        if self.dry_run:
            backend = "dry-run (simulated screen and input)"
        elif _core is not None:
            backend = "desktop_core (Rust)"
        else:
            backend = "unavailable"
        return {
            "platform": name,
            "backend": backend,
            "pil": HAVE_PIL,
            "problem": None if self.ready else (_IMPORT_PROBLEM or "desktop_core not imported"),
        }

    def _require(self):
        if not self.ready:
            raise AgentError("E_DESKTOP_MISSING", _IMPORT_PROBLEM or "desktop_core not imported")

    def _invoke(self, label, method, *args):
        self._require()
        if self.dry_run:
            return f"(dry-run) {label}"
        try:
            return getattr(_core, method)(*args)
        except AgentError:
            raise
        except Exception as exc:
            raise classify_desktop(exc, label) from exc

    def capture(self):
        self._require()
        if self.dry_run:
            width, height = 960, 540
            png = _placeholder_png(width, height)
        else:
            try:
                png, width, height = _core.capture()
            except Exception as exc:
                raise classify_desktop(exc, "screen capture") from exc
        return self._shrink(png, width, height)

    def _shrink(self, png, width, height):
        side = self.cfg.screenshot_max_side
        if not HAVE_PIL or max(width, height) <= side:
            return Screenshot(png, width, height, width, height)
        try:
            scale = side / max(width, height)
            new_w, new_h = int(width * scale), int(height * scale)
            image = Image.open(io.BytesIO(png)).convert("RGB").resize((new_w, new_h), Image.LANCZOS)
            buffer = io.BytesIO()
            image.save(buffer, "PNG", optimize=True)
            return Screenshot(buffer.getvalue(), width, height, new_w, new_h)
        except Exception:
            return Screenshot(png, width, height, width, height)

    def move(self, x, y):
        return self._invoke(f"move to ({x},{y})", "move_mouse", x, y)

    def click(self, x, y, button, clicks):
        self.move(x, y)
        return self._invoke(f"{clicks}x {button} click at ({x},{y})", "click", button, clicks)

    def type_text(self, text):
        return self._invoke(f"type {len(text)} characters", "type_text", text)

    def hotkey(self, keys):
        return self._invoke("hotkey " + "+".join(keys), "hotkey", keys)

    def press_key(self, key):
        return self._invoke(f"press {key}", "press_key", key)