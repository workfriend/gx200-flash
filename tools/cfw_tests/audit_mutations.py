#!/usr/bin/env python3
"""Prove audit_refs.py catches real mistakes (run from m32r-cam/work).

  python3 -I ../tools/cfw_tests/audit_mutations.py SCRATCH_DIR

Each case copies tools/ to SCRATCH_DIR, plants one mistake in the generator (gx200_cfw.py), rebuilds the CFW with the
copied builder and runs the copied audit on it. The case passes only if the audit FAILS, in the section named.
A control case (no mutation) must PASS.
"""
import os, re, sys, shutil, subprocess
TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.abspath(sys.argv[1])

CASES = [  # (name, old text in gx200_cfw.py, new text, section that must fail)
    ('control (unchanged)', None, None, None),
    ('flush call 4 bytes off (0x20354c04 -> 0x20354c08)',
     "'''\n", None, '3'),                                  # filled below: needs the exact flush constant site
    ('settings pointer typo (0x2007f390 -> 0x2007f398)', 'li32 r1,#0x2007f390', 'li32 r1,#0x2007f398', '3'),
    ('Min. Shutter byte moved onto a stock-used offset (0x800 -> 0x200)', 'SET_MINSHUT = 0x800', 'SET_MINSHUT = 0x200', '4'),
    ('Min. Shutter byte outside the settings block (0x800 -> 0x1001)', 'SET_MINSHUT = 0x800', 'SET_MINSHUT = 0x1001', '4'),
    ('getter returns a wrong struct (0x200ea7dc -> 0x200ea7e0)',
     "S17, B17, L17 = sites['tone'][3], bufs['tone'], last['tone']",
     "S17, B17, L17 = 0x200ea7e0, bufs['tone'], last['tone']", '3'),
    ('Min. Shutter cur byte off by one (0x202e8101 -> 0x202e8102)', 'ROWCUR = 0x202e8101', 'ROWCUR = 0x202e8102', '3'),
    ('style getter 4 bytes off (0x201d9c4c -> 0x201d9c50)', 'STYLE_GETTER = 0x201d9c4c', 'STYLE_GETTER = 0x201d9c50', '3'),
    ('hook code in section 1, which the camera never loads', '(0x200c8bc4, 0x200c8c00), (0x200c8c10, 0x200c9000)',
     '(0x20091c10, 0x20092000)', '1'),
]

def run(name, old, new, want):
    d = os.path.join(OUT, re.sub(r'\W+', '_', name)[:40]); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(TOOLS, os.path.join(d, 'tools'), ignore=shutil.ignore_patterns('__pycache__'))
    g = os.path.join(d, 'tools', 'gx200_cfw.py'); s = open(g).read()
    if old is not None:
        assert s.count(old) >= 1, f'{name}: mutation anchor not found'
        s = s.replace(old, new); open(g, 'w').write(s)
    out = os.path.join(d, 'claunch3')
    b = subprocess.run([sys.executable, '-I', os.path.join(d, 'tools', 'gx200_build_cfw.py'), 'fw/gx200_3.bin', out],
                       capture_output=True, text=True)
    if b.returncode: return name, want, 'BUILD REFUSED', b.stderr.strip().splitlines()[-1][:90], want is not None
    a = subprocess.run([sys.executable, '-I', os.path.join(d, 'tools', 'cfw_tests', 'audit_refs.py'), out],
                       capture_output=True, text=True, env=dict(os.environ, CAM='gx200'))
    res = (a.stdout.strip().splitlines() or ['?'])[-1]
    failed = re.findall(r"'(\d)[^']*'", res) if 'FAIL' in res else []
    ok = (want is None and 'PASS' in res) or (want is not None and want in failed)
    return name, want, res, '', ok

def main():
    os.makedirs(OUT, exist_ok=True)
    src = open(os.path.join(TOOLS, 'gx200_cfw.py')).read()
    m = re.search(r'li32 r0,#0x20354c04|0x20354c04', src); assert m, 'flush constant not found'
    CASES[1] = (CASES[1][0], m[0], m[0].replace('0x20354c04', '0x20354c08'), '3')
    allok = True
    import concurrent.futures as cf
    with cf.ThreadPoolExecutor(4) as ex: results = list(ex.map(lambda c: run(*c), CASES))      # own directory per case
    for name, want, res, note, ok in results:
        allok &= ok
        print(f'{"OK  " if ok else "MISS"} {name:66} expect {"PASS" if want is None else "FAIL in " + want:10} got {res} {note}')
    print('ALL MUTATIONS CAUGHT' if allok else 'SOME MUTATION NOT CAUGHT')
    return 0 if allok else 1

if __name__ == '__main__': sys.exit(main())
