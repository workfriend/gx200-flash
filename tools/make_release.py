#!/usr/bin/env python3
"""Make the one-file patcher attached to releases: patch.py with the builder modules inlined as source, one line per string.

  python3 tools/make_release.py [gx200_patch.py]
"""
import pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODULES = ('claunch', 'm32asm', 'gx200_text', 'gx200_looks', 'gx200_cfw_snap', 'cfw_shutter_cap',
           'gx200_cfw', 'gx200_build_cfw', 'gx200_nr',
           'gx200_adjbackup')
HOOK = "sys.path.insert(0, str(HERE / 'tools'))\n"

LOADER = '''# ---- builder modules, inlined from tools/ by tools/make_release.py ----
import importlib.abc, importlib.util


class _Inline(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path=None, target=None):
        return importlib.util.spec_from_loader(name, self) if name in _SOURCES else None

    def exec_module(self, module):
        module.__file__ = __file__
        exec(compile(_SOURCES[module.__name__], module.__name__ + '.py', 'exec'), module.__dict__)


sys.meta_path.insert(0, _Inline())
'''


def main(out):
    script = (ROOT / 'patch.py').read_text()
    assert HOOK in script
    blocks = []
    for name in MODULES:
        src = (ROOT / 'tools' / f'{name}.py').read_text()
        lines = ''.join(f'    {line!r},\n' for line in src.splitlines(keepends=True))
        blocks.append(f"_SOURCES[{name!r}] = ''.join([\n{lines}])\n")
    inline = '_SOURCES = {}\n' + ''.join(blocks) + LOADER
    script = script.replace(HOOK, inline)
    # a downloaded single file writes next to where it is run, and is run by its own name
    script = script.replace("default=str(HERE / 'out')", "default='out'")
    script = script.replace('python3 patch.py', 'python3 gx200_patch.py')
    # the single file travels without the repo, so it carries the license text itself
    notice = ''.join(f'# {line}'.rstrip() + '\n' for line in (ROOT / 'LICENSE').read_text().splitlines())
    shebang, rest = script.split('\n', 1)
    assert shebang.startswith('#!')
    script = f'{shebang}\n{notice}{rest}'
    pathlib.Path(out).write_text(script)
    print('wrote', out)


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'gx200_patch.py')
