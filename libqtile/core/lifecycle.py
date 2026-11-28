import atexit
import enum
import os
import sys

from libqtile.log_utils import logger

__all__ = [
    "lifecycle",
    "qtile_argv",
]


def qtile_argv(*args: str) -> list[str]:
    """
    Build an argv that runs the same qtile entry point this process was started
    from (sys.argv[0]), followed by `args`.

    Exec'ing this rather than sys.executable or a `qtile` looked up on PATH means
    the entry point's shebang (or a distro's wrapper script) is resolved afresh,
    and that it works when qtile's bin directory isn't on PATH at all.
    """
    return [sys.argv[0], *args]


Behavior = enum.Enum("Behavior", "NONE TERMINATE RESTART")


class LifeCycle:
    # This class exists mostly to move os.execv to the absolute last thing that
    # the python VM does before termination.
    # Be very careful about what references this class owns. Any object
    # referenced here when atexit fires will NOT be finalized properly.
    def __init__(self) -> None:
        self.behavior = Behavior.NONE
        self.exitcode: int = 0
        self.state_file: str | None = None
        atexit.register(self._atexit)

    def _atexit(self) -> None:
        if self.behavior is Behavior.RESTART:
            args = [s for s in sys.argv[1:] if not s.startswith("--with-state")]
            if "--no-spawn" not in args:
                args.append("--no-spawn")
            if self.state_file is not None:
                args.append("--with-state=" + self.state_file)
            argv = qtile_argv(*args)
            logger.warning("Restarting Qtile with os.execv(...)")
            # No other code will execute after the following line does
            os.execv(argv[0], argv)
        elif self.behavior is Behavior.TERMINATE:
            logger.warning("Qtile will now terminate")
            # the if statement should be unnecessary, but keeps code coverage working
            # calling os._exit prevents later injected atexit handlers from running
            if self.exitcode:
                os._exit(self.exitcode)
        elif self.behavior is Behavior.NONE:
            pass


lifecycle = LifeCycle()
