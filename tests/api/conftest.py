# -*- coding: utf-8 -*-
"""Izolace API testů: reset in-memory rate-limit bucketů mezi testy (TODO bod 41).

Rate limit je in-memory stav modulu; bez resetu by testy probíhající po
sobě napříč soubory sdílely stejný bucket a selhávaly na 429.
"""
import pytest

import app.api.server as server_module


@pytest.fixture(autouse=True)
def _reset_rate_limit_buckets():
    server_module._reset_rate_limits()
    yield
    server_module._reset_rate_limits()
