"""
Regression tests for objects and resources that used to accumulate over the
lifetime of a qtile session (e.g. every time screens are reconfigured).
"""

import pytest

import libqtile.bar
import libqtile.config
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
