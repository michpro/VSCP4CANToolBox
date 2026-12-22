"""Shared loader: vscp.dictionary + vscp.utils without GUI side effects.

vscp/__init__ pulls the whole GUI (via vscp.tools), so tests must NOT
`import vscp`. This helper exec-loads utils.py and dictionary.py with a
stub package, and exposes a ready Dictionary instance.
"""
import importlib.util
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def load_dictionary():
    """Exec-loads utils + dictionary, returns (module, Dictionary instance)."""
    pkg = types.ModuleType('vscp_dict_pkg')
    pkg.__path__ = [str(REPO / 'vscp')]
    sys.modules.setdefault('vscp_dict_pkg', pkg)

    if 'vscp_dict_pkg.utils' not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            'vscp_dict_pkg.utils', str(REPO / 'vscp' / 'utils.py'))
        utils_mod = importlib.util.module_from_spec(spec)
        sys.modules['vscp_dict_pkg.utils'] = utils_mod
        spec.loader.exec_module(utils_mod)

    if 'vscp_dict_pkg.dictionary' not in sys.modules:
        src = (REPO / 'vscp' / 'dictionary.py').read_text(encoding='utf-8')
        src = src.replace('from .utils import search',
                          'from vscp_dict_pkg.utils import search')
        # units import: try relative first, fall back to file load
        spec = importlib.util.spec_from_loader('vscp_dict_pkg.dictionary',
                                               loader=None)
        mod = importlib.util.module_from_spec(spec)
        mod.__dict__['__vscp_repo__'] = str(REPO)
        sys.modules['vscp_dict_pkg.dictionary'] = mod
        exec(compile(src, str(REPO / 'vscp' / 'dictionary.py'), 'exec'),
             mod.__dict__)

    mod = sys.modules['vscp_dict_pkg.dictionary']
    return mod, mod.Dictionary()
