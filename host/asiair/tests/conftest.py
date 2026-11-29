import pytest


def pytest_configure(config):
    config.addinivalue_line("markers", "sim: real SMB or Samba simulator")
