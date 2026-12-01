"""
Regression tests for objects and resources that used to accumulate over the
lifetime of a qtile session (e.g. every time screens are reconfigured).
"""

import pytest

import libqtile.bar
import libqtile.config
import libqtile.layout
import libqtile.widget
from test.helpers import BareConfig

RECONFIGURES = 10


def bar_screen(*widgets):
    return libqtile.config.Screen(top=libqtile.bar.Bar(list(widgets), 24))


def x11_resource_counts(display):
    """Count X resources of each type held by all clients of the display."""
    import xcffib
    import xcffib.res

    conn = xcffib.connect(display=display)
    try:
        res = conn(xcffib.res.key)
        totals = {}
        for client in res.QueryClients().reply().clients:
            reply = res.QueryClientResources(client.resource_base).reply()
            for t in reply.types:
                name = conn.core.GetAtomName(t.resource_type).reply().name.to_string()
                totals[name] = totals.get(name, 0) + t.count
        return totals
    finally:
        conn.disconnect()


class WidgetsConfig(BareConfig):
    screens = [
        bar_screen(
            libqtile.widget.TextBox("one"),
            libqtile.widget.TextBox("two"),
            libqtile.widget.Spacer(),
        )
    ]


WIDGET_DRAWERS = "str(sorted(id(w.drawer) for w in self.widgets_map.values()))"


@pytest.mark.parametrize("manager", [WidgetsConfig], indirect=True)
def test_reconfigure_screens_reuses_widget_drawers(manager):
    drawers = manager.c.eval(WIDGET_DRAWERS)
    assert len(manager.c.list_widgets()) == 3
    for _ in range(RECONFIGURES):
        manager.c.reconfigure_screens()
    assert manager.c.eval(WIDGET_DRAWERS) == drawers


@pytest.mark.parametrize("manager", [WidgetsConfig], indirect=True)
def test_reconfigure_screens_x11_pixmaps(manager, backend_name):
    if backend_name != "x11":
        pytest.skip("X11 only")
    display = manager.backend.env["DISPLAY"]

    # Let the first draw happen so lazily-created resources (e.g. the GC)
    # are counted in the baseline.
    manager.c.reconfigure_screens()
    before = x11_resource_counts(display)
    for _ in range(RECONFIGURES):
        manager.c.reconfigure_screens()
    after = x11_resource_counts(display)

    for kind in ("PIXMAP", "GC"):
        assert after.get(kind, 0) == before.get(kind, 0), kind


VM_DATA_KB = (
    "int([line for line in open('/proc/self/status') if line.startswith('VmData')][0].split()[1])"
)


def test_internal_window_resize(manager_nospawn, backend_name):
    if backend_name != "wayland":
        pytest.skip("Wayland only")
    manager_nospawn.start(BareConfig)
    c = manager_nospawn.c

    # Each resize reallocates the window's image buffer; 1000x500 ARGB is
    # ~2MB, so leaking the old one every time would be easy to spot.
    def resize_many():
        for i in range(RECONFIGURES * 2):
            c.eval(f"self._leak_test_win.place(0, 0, {1000 + i % 2}, 500, 0, None)")

    c.eval("self._leak_test_win = self.core.create_internal(0, 0, 100, 100)")
    c.eval("self._leak_test_win.unhide()")
    resize_many()
    before = int(c.eval(VM_DATA_KB))
    resize_many()
    after = int(c.eval(VM_DATA_KB))
    c.eval("self._leak_test_win.kill()")

    # Allow some slack for allocator noise, but much less than one leaked
    # buffer per resize (~40MB here).
    assert after - before < 8 * 1024


HOOK_COUNT = "sum([len(f) for r in hook.subscriptions.values() for f in r.values()])"
# Collect first so we only count drawers that are still reachable.
LIVE_DRAWERS = (
    "(lambda gc, Drawer: (gc.collect(), len([o for o in gc.get_objects()"
    " if isinstance(o, Drawer)]))[1])"
    "(__import__('gc'), __import__('libqtile.backend.base.drawer').backend.base.drawer.Drawer)"
)


def hook_count(manager):
    # self.eval() runs in libqtile.core.manager's namespace, which has `hook`
    return int(manager.c.eval(HOOK_COUNT))


class GeneratedScreensConfig(BareConfig):
    screens = []

    @staticmethod
    def generate_screens(outputs):
        return [
            bar_screen(
                libqtile.widget.TextBox("one"),
                libqtile.widget.Clock(),
                libqtile.widget.Spacer(),
            )
            for _ in outputs
        ]


@pytest.mark.parametrize("manager", [GeneratedScreensConfig], indirect=True)
def test_generate_screens_replaces_widgets(manager):
    widgets = sorted(manager.c.list_widgets())
    hooks = hook_count(manager)
    drawers = int(manager.c.eval(LIVE_DRAWERS))
    for _ in range(RECONFIGURES):
        manager.c.reconfigure_screens()
    assert sorted(manager.c.list_widgets()) == widgets
    assert hook_count(manager) == hooks
    assert int(manager.c.eval(LIVE_DRAWERS)) == drawers


class ClosureHooksConfig(BareConfig):
    screens = [
        bar_screen(
            libqtile.widget.Prompt(),
            libqtile.widget.Chord(),
            libqtile.widget.Clipboard(),
        )
    ]


@pytest.mark.parametrize("manager", [ClosureHooksConfig], indirect=True)
def test_reconfigure_screens_hook_subscriptions(manager):
    hooks = hook_count(manager)
    for _ in range(RECONFIGURES):
        manager.c.reconfigure_screens()
    assert hook_count(manager) == hooks


class PlasmaConfig(BareConfig):
    layouts = [libqtile.layout.Plasma()]


PLASMA_NODES = (
    "(lambda gc, Node: (gc.collect(), len([o for o in gc.get_objects()"
    " if isinstance(o, Node)]))[1])"
    "(__import__('gc'), __import__('libqtile.layout.plasma').layout.plasma.Node)"
)


@pytest.mark.parametrize("manager", [PlasmaConfig], indirect=True)
def test_plasma_releases_nodes(manager):
    manager.kill_window(manager.test_window("warmup"))
    nodes = int(manager.c.eval(PLASMA_NODES))
    hooks = hook_count(manager)
    for i in range(RECONFIGURES):
        manager.kill_window(manager.test_window(f"w{i}"))
    assert int(manager.c.eval(PLASMA_NODES)) == nodes
    assert hook_count(manager) == hooks


class TreeTabConfig(BareConfig):
    layouts = [libqtile.layout.TreeTab()]


@pytest.mark.parametrize("manager", [TreeTabConfig], indirect=True)
def test_delete_group_finalizes_layouts(manager):
    def cycle(name):
        manager.c.addgroup(name)
        manager.c.group[name].toscreen()
        manager.c.group["a"].toscreen()
        manager.c.delgroup(name)

    cycle("warmup")
    hooks = hook_count(manager)
    windows = len(manager.c.internal_windows())
    for i in range(RECONFIGURES):
        cycle(f"tmp{i}")
    assert hook_count(manager) == hooks
    assert len(manager.c.internal_windows()) == windows
