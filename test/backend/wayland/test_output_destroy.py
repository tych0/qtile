import pytest

from libqtile.config import Screen
from test.conftest import dualmonitor
from test.helpers import BareConfig, Retry

# There is no way to unplug a headless output from outside of the compositor.
UNPLUG = """
import ctypes
from libqtile.backend.wayland.core import ffi, lib

@ffi.callback("void(int, int, int, int, struct wlr_output *)")
def loop(x, y, width, height, output, found=(found := []), ffi=ffi):
    if x > 0:
        found.append(int(ffi.cast("uintptr_t", output)))

lib.qw_server_loop_output_dims(self.core.qw, loop)
destroy = ctypes.CDLL("libwlroots-0.20.so").wlr_output_destroy
destroy.argtypes = [ctypes.c_void_p]
destroy.restype = None
destroy(found[0])
"""

# Screen(wallpaper=...) would load the image with gdk-pixbuf, which can hang since
# qtile was forked from pytest.
PAINT_WALLPAPER = """
import cairocffi
from libqtile.backend.wayland.core import ffi, lib

surface = cairocffi.ImageSurface(cairocffi.FORMAT_ARGB32, 64, 64)
lib.qw_server_paint_wallpaper(
    self.core.qw,
    self.screens[1].x,
    self.screens[1].y,
    ffi.cast("cairo_surface_t *", surface._pointer),
    lib.WALLPAPER_MODE_STRETCH,
)
"""


def count_nodes(manager):
    """Count the leaf nodes (rects and buffers) in the scene."""

    def count(node):
        return (node["type"] != "tree") + sum(count(c) for c in node["children"])

    return count(manager.c.core.stacking_info())


@Retry(ignore_exceptions=(AssertionError,))
def wait_for_screens(manager, num):
    assert len(manager.c.get_screens()) == num


@dualmonitor
@pytest.mark.parametrize("background", ["none", "color", "wallpaper"])
def test_unplugged_output_leaves_nothing_behind(wmanager_nospawn, background):
    class Config(BareConfig):
        screens = [Screen(), Screen(background="#00ff00" if background == "color" else None)]
        reconfigure_screens = True
        screen_change_debounce_timeout = 0

    wmanager_nospawn.start(Config)
    wait_for_screens(wmanager_nospawn, 2)
    if background == "wallpaper":
        wmanager_nospawn.c.eval(PAINT_WALLPAPER)
    before = count_nodes(wmanager_nospawn)

    wmanager_nospawn.c.eval(UNPLUG)
    wait_for_screens(wmanager_nospawn, 1)

    # The background, if any, the black rect that goes behind fullscreen windows,
    # and the one that covers the output when the session is locked.
    expected = 2 if background == "none" else 3
    assert before - count_nodes(wmanager_nospawn) == expected
