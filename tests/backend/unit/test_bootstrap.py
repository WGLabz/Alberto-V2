"""Phase 0 P0-01 bootstrap smoke test."""

import alberto


def test_package_import_and_version() -> None:
    assert alberto.__version__ == "0.1.0"
