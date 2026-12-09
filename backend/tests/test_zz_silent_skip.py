"""A test that does not run, for a reason the skip gate cannot account for."""

import pytest


def test_a_check_that_needs_a_binary_that_is_not_installed():
    pytest.skip("semgrep binary is not installed in this environment")
