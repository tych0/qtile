import os
import signal
import sys
from pathlib import Path

import pytest
import xcffib
import xcffib.xproto

import libqtile.bar
import libqtile.config
from libqtile import widget
from test.helpers import READY_FIFO_ENV, ready_fifo, wait_for_ready
from test.helpers import TestManager as BareManager


class TrayClient:
    """A minimal system tray client, which docks its icons only when told to."""

    def __init__(self, display):
        self.conn = xcffib.connect(display=display)
        self.screen = self.conn.get_setup().roots[0]
        self.root = self.screen.root

    def _atom(self, name):
        return self.conn.core.InternAtom(False, len(name), name).reply().atom

    def _sync(self):
        self.conn.core.GetInputFocus().reply()

    def create_icon(self):
        wid = self.conn.generate_id()
        self.conn.core.CreateWindow(
            self.screen.root_depth,
            wid,
            self.root,
            0,
            0,
            20,
            20,
            0,
            xcffib.xproto.WindowClass.InputOutput,
            self.screen.root_visual,
            0,
            [],
        )
        self._sync()
        return wid

    def destroy(self, wid):
        self.conn.core.DestroyWindow(wid)
        self._sync()

    def unmap(self, wid):
        self.conn.core.UnmapWindow(wid)
        self._sync()

    def dock(self, wid):
        tray = self.conn.core.GetSelectionOwner(self._atom("_NET_SYSTEM_TRAY_S0")).reply().owner
        assert tray
        event = xcffib.xproto.ClientMessageEvent.synthetic(
            format=32,
            window=tray,
            type=self._atom("_NET_SYSTEM_TRAY_OPCODE"),
            data=xcffib.xproto.ClientMessageData.synthetic([0, 0, wid, 0, 0], "I" * 5),
        )
        self.conn.core.SendEvent(False, tray, 0, event.pack())
        self._sync()

    def parent(self, wid):
        return self.conn.core.QueryTree(wid).reply().parent

    def is_mapped(self, wid):
        state = self.conn.core.GetWindowAttributes(wid).reply().map_state
        return state != xcffib.xproto.MapState.Unmapped


@pytest.fixture
def tray_client(manager_nospawn, minimal_conf_noscreen, backend_name):
    if backend_name == "wayland":
        pytest.skip("Skipping test on Wayland.")

    config = minimal_conf_noscreen
    config.screens = [libqtile.config.Screen(top=libqtile.bar.Bar([widget.Systray()], 40))]
    manager_nospawn.start(config)

    client = TrayClient(manager_nospawn.backend.env["DISPLAY"])
    yield client
    client.conn.disconnect()


def assert_tray(manager, client, wids):
    """Check that exactly these icons are in the tray, and are really shown there"""
    # The client round-trips with the X server after each request, so qtile's events are
    # already waiting for it. They schedule a draw, which runs before the next command.
    manager.c.sync()
    tray_icons = manager.c.widget["systray"].eval("sorted(i.wid for i in self.tray_icons)")
    assert tray_icons == str(sorted(wids))
    for wid in wids:
        assert client.parent(wid) != client.root
        assert client.is_mapped(wid)


def stop_for_restart(manager):
    """Shut qtile down as a restart does, but don't exec the new instance"""
    manager.c.eval(
        "from libqtile.core.lifecycle import lifecycle\n"
        "lifecycle.behavior = lifecycle.behavior.RESTART\n"
        "lifecycle._atexit = lambda: None\n"
        "self._stop()"
    )
    manager.proc.join(10)
    assert not manager.proc.is_alive()


def test_no_duplicates_multiple_instances(manager_nospawn, minimal_conf_noscreen, backend_name):
    """Check only one instance of Systray widget."""
    if backend_name == "wayland":
        pytest.skip("Skipping test on Wayland.")

    assert not widget.Systray._instances
    config = minimal_conf_noscreen
    config.screens = [
        libqtile.config.Screen(top=libqtile.bar.Bar([widget.Systray(), widget.Systray()], 10))
    ]

    manager_nospawn.start(config)

    widgets = manager_nospawn.c.bar["top"].info()["widgets"]
    assert len(widgets) == 2
    assert widgets[1]["name"] == "configerrorwidget"


def test_no_duplicates_mirror(manager_nospawn, minimal_conf_noscreen, backend_name):
    """Check systray is not mirrored."""
    if backend_name == "wayland":
        pytest.skip("Skipping test on Wayland.")

    assert not widget.Systray._instances
    systray = widget.Systray()
    config = minimal_conf_noscreen
    config.fake_screens = [
        libqtile.config.Screen(
            top=libqtile.bar.Bar([systray], 10),
            x=0,
            y=0,
            width=300,
            height=300,
        ),
        libqtile.config.Screen(
            top=libqtile.bar.Bar([systray], 10),
            x=0,
            y=300,
            width=300,
            height=300,
        ),
    ]

    manager_nospawn.start(config)

    # Second screen has tried to mirror the Systray instance
    widgets = manager_nospawn.c.screen[1].bar["top"].info()["widgets"]
    assert len(widgets) == 1
    assert widgets[0]["name"] == "configerrorwidget"


def test_systray_reconfigure_screens(manager_nospawn, minimal_conf_noscreen, backend_name):
    """Check systray does not crash when reconfiguring screens."""
    if backend_name == "wayland":
        pytest.skip("Skipping test on Wayland.")

    assert not widget.Systray._instances
    config = minimal_conf_noscreen
    config.screens = [libqtile.config.Screen(top=libqtile.bar.Bar([widget.Systray()], 10))]

    manager_nospawn.start(config)

    assert manager_nospawn.c.bar["top"].info()["widgets"][0]["name"] == "systray"

    manager_nospawn.c.reconfigure_screens()

    assert manager_nospawn.c.bar["top"].info()["widgets"][0]["name"] == "systray"


def test_systray_icons(manager_nospawn, minimal_conf_noscreen, backend_name, request):
    """Check icons are placed correctly."""

    if backend_name == "wayland":
        pytest.skip("Skipping test on Wayland.")

    script = Path(__file__).parent.parent / "scripts" / "systray.py"

    config = minimal_conf_noscreen
    config.screens = [libqtile.config.Screen(top=libqtile.bar.Bar([widget.Systray()], 40))]

    manager_nospawn.start(config)

    # No icons at this stage so length is 0
    assert manager_nospawn.c.widget["systray"].info()["widget"]["length"] == 0

    # The X server outlives this test, so make sure the icons don't: they would dock in
    # the systray of any later test.
    for name in ("qtile", "systray"):
        fifo = ready_fifo(f"systray-{name}")
        pid = manager_nospawn.c.spawn(
            f"env {READY_FIFO_ENV}={fifo} {sys.executable} {script.as_posix()} --name {name}"
        )
        request.addfinalizer(lambda pid=pid: os.kill(pid, signal.SIGKILL))
        wait_for_ready(fifo)

    manager_nospawn.c.sync()
    assert manager_nospawn.c.widget["systray"].eval("len(self.tray_icons)") == "2"

    # We now have two icons so widget should expand to leave space in bar for icons
    assert manager_nospawn.c.widget["systray"].info()["widget"]["length"] > 0

    # Check positioning of icon
    x = manager_nospawn.c.widget["systray"].eval("self.tray_icons[0].x")
    y = manager_nospawn.c.widget["systray"].eval("self.tray_icons[0].y")

    # Positions are relative to bar
    assert (int(x), int(y)) == (3, 10)

    # Icons should be in alphabetical order
    order = manager_nospawn.c.widget["systray"].eval("[i.name for i in self.tray_icons]")

    assert order == "['qtile', 'systray']"


def test_systray_icons_survive_restarts(
    manager_nospawn, minimal_conf_noscreen, tray_client, backend, request
):
    """Check icons are handed over between qtile instances (issue #6032)."""
    icons = [tray_client.create_icon() for _ in range(2)]
    for icon in icons:
        tray_client.dock(icon)
    assert_tray(manager_nospawn, tray_client, icons)
    stop_for_restart(manager_nospawn)

    # A lost icon is only destroyed by the restart after the one that lost it
    for _ in range(2):
        # Icons must be unmapped, or they will be managed as normal windows
        for icon in icons:
            assert tray_client.parent(icon) == tray_client.root
            assert not tray_client.is_mapped(icon)

        with BareManager(backend, request.config.getoption("--debuglog")) as manager:
            manager.start(minimal_conf_noscreen)
            for icon in icons:
                tray_client.dock(icon)
            assert_tray(manager, tray_client, icons)
            assert manager.c.windows() == []
            assert manager.c.group.info()["windows"] == []
            stop_for_restart(manager)


def test_systray_dead_icon(manager_nospawn, tray_client):
    """Check docking a window which is already gone doesn't break other icons."""
    dead = tray_client.create_icon()
    tray_client.destroy(dead)
    tray_client.dock(dead)

    icon = tray_client.create_icon()
    tray_client.dock(icon)
    assert_tray(manager_nospawn, tray_client, [icon])


def test_systray_unmapped_icon(manager_nospawn, tray_client):
    """Check an icon unmapped by its client is given back, and can be docked again."""
    icon = tray_client.create_icon()
    tray_client.dock(icon)
    assert_tray(manager_nospawn, tray_client, [icon])

    tray_client.unmap(icon)

    def assert_released():
        manager_nospawn.c.sync()
        assert manager_nospawn.c.widget["systray"].eval("len(self.tray_icons)") == "0"
        assert tray_client.parent(icon) == tray_client.root

    assert_released()

    tray_client.dock(icon)
    assert_tray(manager_nospawn, tray_client, [icon])

    # Once released, the icon shouldn't be mapped again when qtile disconnects
    tray_client.unmap(icon)
    assert_released()
    stop_for_restart(manager_nospawn)
    assert not tray_client.is_mapped(icon)
