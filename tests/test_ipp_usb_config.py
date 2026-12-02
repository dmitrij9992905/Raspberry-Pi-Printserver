"""Configuration constraints enforced by the bundled ipp-usb 0.9.34."""
import configparser
from pathlib import Path

from scanner import Scanner

CONFIG = Path(__file__).resolve().parents[1] / 'overlay/etc/ipp-usb/ipp-usb.conf'


def test_ipp_usb_port_range_is_valid_and_includes_application_endpoint():
    conf = configparser.ConfigParser(interpolation=None)
    conf.read(CONFIG)
    first = conf.getint('network', 'http-min-port')
    last = conf.getint('network', 'http-max-port')
    assert 1 <= first < last <= 65535
    assert Scanner().port == first


def test_ipp_usb_auth_rules_use_supported_operations():
    conf = configparser.ConfigParser(interpolation=None)
    conf.read(CONFIG)
    allowed = {'all', 'config', 'fax', 'print', 'scan'}
    for operations in conf['auth uid']:
        assert {operation.strip() for operation in operations.split(',')} <= allowed
