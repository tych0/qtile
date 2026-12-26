import pytest

from libqtile.config import Screen
from test.conftest import dualmonitor
from test.helpers import BareConfig, Retry


class SwappedConfig(BareConfig):
    """Puts the first output to the right of the second one"""

    reconfigure_screens = True
    screens = []

    @staticmethod
    def generate_screens(outputs):
        if len(outputs) == 1:
            return [Screen()]
        return [Screen(x=outputs[1].rect.width), Screen(x=0)]


class SwappedDebouncedConfig(SwappedConfig):
    screen_change_debounce_timeout = 0.1


@Retry(ignore_exceptions=(AssertionError,))
def wait_for_positions(manager, expected):
    screens = [(s["x"], s["width"]) for s in manager.c.get_screens()]
    assert screens == expected
    # qtile's idea of the layout has to match the compositor's
    outputs = manager.c.eval("[(o.rect.x, o.rect.width) for o in self.core.get_output_info()]")
    assert outputs == str(expected)


@dualmonitor
@pytest.mark.parametrize("wmanager", [SwappedConfig, SwappedDebouncedConfig], indirect=True)
def test_generate_screens_moves_outputs(wmanager):
    expected = [(640, 800), (0, 640)]
    wait_for_positions(wmanager, expected)
    wmanager.c.reconfigure_screens()
    wait_for_positions(wmanager, expected)
    wmanager.c.reload_config()
    wait_for_positions(wmanager, expected)
