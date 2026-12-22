"""A renamed import left a route calling a name that no longer existed: HTTP 500 only when the screen asked for it."""
import builtins
import dis
import importlib
import pkgutil

from aicentralv2 import cadu_connect


def _global_names(code):
    yield from (item.argval for item in dis.get_instructions(code) if item.opname == 'LOAD_GLOBAL')
    for constant in code.co_consts:
        if hasattr(constant, 'co_code'):
            yield from _global_names(constant)


def test_reports_modules_use_no_undefined_global_name():
    missing = []
    for info in pkgutil.iter_modules(cadu_connect.__path__):
        module = importlib.import_module(f'{cadu_connect.__name__}.{info.name}')
        with open(module.__file__, encoding='utf-8') as source:
            code = compile(source.read(), module.__file__, 'exec')
        missing += sorted({f'{info.name}.{name}' for name in _global_names(code)
                           if not hasattr(module, name) and not hasattr(builtins, name)})
    assert not missing, f'Names used and never defined: {missing}'
