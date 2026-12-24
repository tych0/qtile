import subprocess
import sys

# Free a PangoLayout from the garbage collector while cffi is parsing a type, which it does
# with ffi._lock held.
GC_DURING_CFFI_PARSE = """
import gc

import cairocffi

from libqtile import pangocffi

gc.disable()

ctx = cairocffi.Context(cairocffi.ImageSurface(cairocffi.FORMAT_ARGB32, 10, 10))
layout = pangocffi.create_layout(ctx)
layout.cycle = layout
del layout

parser = pangocffi.ffi._parser
orig_parse = parser._parse
collected = []


def parse(*args):
    assert pangocffi.ffi._lock.locked()
    collected.append(gc.collect())
    return orig_parse(*args)


parser._parse = parse
pangocffi.ffi.new("int[7]")
assert any(collected)
"""


def test_layout_freed_while_cffi_lock_held():
    """Check that freeing a layout doesn't need cffi's (non-reentrant) lock."""
    # This needs a process which hasn't freed a layout yet, and which we can kill if it hangs.
    subprocess.run([sys.executable, "-c", GC_DURING_CFFI_PARSE], check=True, timeout=30)
