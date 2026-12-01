from libqtile.backend.base import drawer


class FakeWindow:
    pass


def make_layout():
    d = drawer.Drawer(FakeWindow(), 100, 20)
    return d.textlayout("hello world", "ffffff", "sans", 10, None)


def test_textlayout_font_size_updates_size():
    layout = make_layout()
    width, height = layout.width, layout.height
    layout.font_size = 40
    assert layout.font_size == 40
    assert layout.width > width
    assert layout.height > height


def test_textlayout_font_family_updates_layout():
    layout = make_layout()
    layout.font_family = "monospace"
    assert layout.font_family == "monospace"
