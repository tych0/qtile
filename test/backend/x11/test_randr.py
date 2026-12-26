from types import SimpleNamespace

import pytest
import xcffib
import xcffib.randr

from libqtile.backend.x11 import xcbq
from libqtile.config import ScreenRect

LAPTOP_MODE = SimpleNamespace(id=10, width=1920, height=1200)
BIG_MODE = SimpleNamespace(id=20, width=2560, height=1440)
SMALL_MODE = SimpleNamespace(id=21, width=1920, height=1080)
ROOT = 1


class Reply(SimpleNamespace):
    def reply(self):
        return self

    def check(self):
        pass


class FakeServer:
    """Just enough of an X server with RandR. Like the real one, it refuses CRTCs which
    are outside of the root window, and to make that smaller than the CRTCs."""

    def __init__(self):
        self.atoms = {"EDID": 1}
        self.conn = lambda key: self
        self.conn.core = self
        self.conn.flush = lambda: None
        self.size = (1920, 1200)
        self.primary = 0
        self.crtcs = {
            i: Reply(x=0, y=0, width=0, height=0, mode=0, rotation=1, outputs=[])
            for i in (1, 2, 3)
        }
        self.outputs = {}
        self.edids = {}
        self.broken = set()
        self.changes = 0

    def plug(self, id, name, modes, edid=b""):
        self.outputs[id] = (name, modes)
        self.edids[id] = edid

    def unplug(self, id):
        # The CRTC stays on
        self.outputs[id] = (self.outputs[id][0], None)

    def lit(self):
        """Map of the lit outputs to their (x, y, mode)"""
        return {
            self.outputs[o][0]: (c.x, c.y, c.mode)
            for c in self.crtcs.values()
            if c.mode
            for o in c.outputs
        }

    # Requests
    def GetOutputPrimary(self, root):  # noqa: N802
        return Reply(output=self.primary)

    def GetScreenResources(self, root):  # noqa: N802
        return Reply(outputs=list(self.outputs), modes=[LAPTOP_MODE, BIG_MODE, SMALL_MODE])

    def GetOutputInfo(self, output, time):  # noqa: N802
        if output in self.broken:
            raise xcffib.ProtocolException()
        name, modes = self.outputs[output]
        connection = xcffib.randr.Connection
        return Reply(
            name=name.encode(),
            connection=connection.Connected if modes else connection.Disconnected,
            modes=[m.id for m in modes or []],
            crtcs=list(self.crtcs),
            crtc=next((i for i, c in self.crtcs.items() if output in c.outputs), 0),
        )

    def GetCrtcInfo(self, crtc, time):  # noqa: N802
        return self.crtcs[crtc]

    def GetOutputProperty(self, output, *args):  # noqa: N802
        return Reply(data=self.edids[output])

    def GetGeometry(self, root):  # noqa: N802
        return Reply(width=self.size[0], height=self.size[1])

    def GrabServer(self):  # noqa: N802
        pass

    def UngrabServer(self):  # noqa: N802
        pass

    def SetScreenSize(self, root, width, height, mm_width, mm_height, is_checked):  # noqa: N802
        for c in self.crtcs.values():
            assert c.x + c.width <= width and c.y + c.height <= height
        self.size = (width, height)
        self.changes += 1
        return Reply()

    def SetCrtcConfig(self, crtc, time, config_time, x, y, mode, rotation, n, outputs):  # noqa: N802
        assert n == len(outputs)
        assert bool(mode) == bool(outputs)
        width = height = 0
        if mode:
            m = next(m for m in (LAPTOP_MODE, BIG_MODE, SMALL_MODE) if m.id == mode)
            width, height = m.width, m.height
            assert x + width <= self.size[0] and y + height <= self.size[1]
            for i, c in self.crtcs.items():
                assert i == crtc or not set(outputs) & set(c.outputs)
        self.crtcs[crtc] = Reply(
            x=x, y=y, width=width, height=height, mode=mode, rotation=rotation, outputs=outputs
        )
        self.changes += 1
        return Reply(status=xcffib.randr.SetConfig.Success)


@pytest.fixture
def server():
    server = FakeServer()
    server.plug(100, "eDP-1", [LAPTOP_MODE])
    server.plug(101, "DP-1", None)
    server.plug(102, "DP-2", None)
    server.SetCrtcConfig(1, 0, 0, 0, 0, LAPTOP_MODE.id, 1, 1, [100])
    server.randr = xcbq.RandR(server)
    reconfigure(server)
    server.changes = 0
    return server


def reconfigure(server, moves={}):
    """What Qtile.reconfigure_screens() does"""
    outputs = server.randr.plan(ROOT)
    server.randr.apply(ROOT, moves)
    if not moves:
        assert {o.port: (o.rect.x, o.rect.y) for o in outputs} == {
            port: state[:2] for port, state in server.lit().items()
        }
    changes = server.changes
    server.randr.plan(ROOT)
    server.randr.apply(ROOT, {})
    assert server.changes == changes, "our own change must not cause another one"
    return outputs


LAPTOP_ONLY = {"eDP-1": (0, 0, LAPTOP_MODE.id)}


def test_startup_changes_nothing(server):
    assert server.lit() == LAPTOP_ONLY
    assert server.changes == 0


def test_startup_leaves_unlit_output_alone(server):
    # The user may have turned it off before starting qtile
    server.plug(101, "DP-1", [BIG_MODE])
    server.randr = xcbq.RandR(server)
    reconfigure(server)
    assert server.lit() == LAPTOP_ONLY


def test_plug_and_unplug(server):
    server.plug(101, "DP-1", [BIG_MODE, SMALL_MODE])
    outputs = reconfigure(server)
    assert [o.rect for o in outputs] == [
        ScreenRect(0, 0, 1920, 1200),
        ScreenRect(1920, 0, 2560, 1440),
    ]
    assert server.lit() == {**LAPTOP_ONLY, "DP-1": (1920, 0, BIG_MODE.id)}
    assert server.size == (1920 + 2560, 1440)

    server.unplug(101)
    reconfigure(server)
    assert server.lit() == LAPTOP_ONLY
    assert server.size == (1920, 1200)


def test_remembers_layout(server):
    server.plug(101, "DP-1", [BIG_MODE, SMALL_MODE])
    reconfigure(server)

    # The user moves the new monitor to the left and changes its mode with xrandr
    server.SetCrtcConfig(1, 0, 0, 1920, 0, LAPTOP_MODE.id, 1, 1, [100])
    server.SetCrtcConfig(2, 0, 0, 0, 0, SMALL_MODE.id, 1, 1, [101])
    docked = server.lit()
    reconfigure(server)
    assert server.lit() == docked

    server.unplug(101)
    reconfigure(server)
    assert server.lit() == LAPTOP_ONLY

    server.plug(101, "DP-1", [BIG_MODE, SMALL_MODE])
    reconfigure(server)
    assert server.lit() == docked


def test_laptop_screen_turned_off_while_docked(server):
    server.plug(101, "DP-1", [BIG_MODE])
    reconfigure(server)
    server.SetCrtcConfig(1, 0, 0, 0, 0, 0, 1, 0, [])
    reconfigure(server)
    docked = {"DP-1": (0, 0, BIG_MODE.id)}
    assert server.lit() == docked

    # Another monitor must not turn it back on
    server.plug(102, "DP-2", [SMALL_MODE])
    reconfigure(server)
    assert server.lit() == {**docked, "DP-2": (2560, 0, SMALL_MODE.id)}

    # but when it's the only one left, we need it
    server.unplug(101)
    server.unplug(102)
    reconfigure(server)
    assert server.lit() == LAPTOP_ONLY


def test_all_unplugged(server):
    server.unplug(100)
    assert reconfigure_nothing(server) == []
    server.plug(100, "eDP-1", [LAPTOP_MODE])
    reconfigure(server)
    assert server.lit() == LAPTOP_ONLY


def reconfigure_nothing(server):
    outputs = server.randr.plan(ROOT)
    server.randr.apply(ROOT, {})
    assert server.changes == 0
    return outputs


def test_mirrored_outputs_on_one_crtc(server):
    server.plug(101, "DP-1", [LAPTOP_MODE])
    server.SetCrtcConfig(1, 0, 0, 0, 0, LAPTOP_MODE.id, 1, 2, [100, 101])
    reconfigure(server)
    mirrored = {**LAPTOP_ONLY, "DP-1": (0, 0, LAPTOP_MODE.id)}
    assert server.lit() == mirrored

    # Turning off one of them must not affect the other
    server.unplug(101)
    reconfigure(server)
    assert server.lit() == LAPTOP_ONLY

    server.plug(101, "DP-1", [LAPTOP_MODE])
    reconfigure(server)
    assert server.lit() == mirrored


def test_too_many_monitors(server):
    del server.crtcs[2], server.crtcs[3]
    server.plug(101, "DP-1", [BIG_MODE])
    server.randr.plan(ROOT)
    server.randr.apply(ROOT, {})
    assert server.lit() == LAPTOP_ONLY


@pytest.mark.parametrize("edid", [b"\x00" * 64, b"\x01" + b"\x00" * 127])
def test_broken_edid(server, edid):
    server.plug(101, "DP-1", [BIG_MODE], edid=edid)
    outputs = reconfigure(server)
    assert [(o.port, o.make) for o in outputs] == [("eDP-1", None), ("DP-1", None)]


def test_disappearing_output(server):
    server.plug(101, "DP-1", [BIG_MODE])
    server.broken.add(101)
    assert [o.port for o in reconfigure(server)] == ["eDP-1"]


def test_moves(server):
    server.plug(101, "DP-1", [BIG_MODE])
    reconfigure(server, moves={(0, 0): (0, 1440), (1920, 0): (0, 0)})
    assert server.lit() == {
        "eDP-1": (0, 1440, LAPTOP_MODE.id),
        "DP-1": (0, 0, BIG_MODE.id),
    }
    assert server.size == (2560, 1440 + 1200)
