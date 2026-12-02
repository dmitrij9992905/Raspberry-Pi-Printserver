import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'web'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
_test_state = tempfile.TemporaryDirectory(prefix='printserver-web-tests-')
os.environ['PRINTSERVER_STATE'] = _test_state.name + '/state'
os.environ['PRINTSERVER_SCANS'] = _test_state.name + '/scans'
