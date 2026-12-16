import logging
import warnings

import pytest

from libqtile.log_utils import init_log


@pytest.fixture
def restore_logging():
    qtile_logger = logging.getLogger("libqtile")
    warnings_logger = logging.getLogger("py.warnings")
    saved = (list(qtile_logger.handlers), list(warnings_logger.handlers), qtile_logger.level)
    with warnings.catch_warnings():
        yield
    logging.captureWarnings(False)
    qtile_logger.handlers[:] = saved[0]
    warnings_logger.handlers[:] = saved[1]
    qtile_logger.setLevel(saved[2])


def test_log_warnings(tmp_path, restore_logging):
    log_path = tmp_path / "qtile.log"

    init_log(log_path=log_path)
    warnings.warn("not routed", DeprecationWarning)
    init_log(log_path=log_path, log_warnings=True)
    warnings.warn("routed to log", DeprecationWarning)
    # re-initialising without the flag must detach the handler again
    init_log(log_path=log_path)
    warnings.warn("not routed again", DeprecationWarning)

    for h in logging.getLogger("libqtile").handlers:
        h.flush()
    contents = log_path.read_text()
    assert "routed to log" in contents
    assert "not routed" not in contents
