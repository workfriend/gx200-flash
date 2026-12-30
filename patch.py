#!/usr/bin/env python3
"""Patch Ricoh's official GX200 1.25 firmware. Needs only Python 3.8+ (no packages, no toolchain).

  python3 patch.py gx200-125.zip          (or a folder holding claunch3 and claunch8)

Writes:
  out/cfw/claunch3                 the custom firmware: copy this ALONE to the card
  out/nr/claunch8                  optional noise-reduction mod (flashed separately; read README.md)
  out/backup/claunch8              saves this camera's adjust data to the card (no flash write)
  out/stock/claunch3 claunch8      Ricoh's untouched files, kept for going back

The inputs and the outputs are checked against known SHA-256 values; anything else is refused.
Get the input from Ricoh (not included in this repo):
  https://www.ricoh-imaging.co.jp/english/r_dc/download/firmware/exe/gx200-125.zip
"""
import argparse, hashlib, os, pathlib, sys, tempfile, zipfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'tools'))

URL = 'https://www.ricoh-imaging.co.jp/english/r_dc/download/firmware/exe/gx200-125.zip'
STOCK = {'claunch3': '5e50798a3afd5e27ce3a311b36ddb4cd106ad7f2cc59bcbc2ff27acbbc3d5767',
         'claunch8': '683c6a6fd40c40709978b895d3fafe11bb2f6ea30bc5e55569dd5eb4a8161ed6'}
OUT_SHA = {'cfw/claunch3': 'dbb77c3d9f1af2625989f49f7eb94fb83effa594ed66d4450c08f7f45e06c53d',
           'nr/claunch8': '31b5d5cfaadbe47fcbbf96dee0db21bbff60632de43650540122bf57110cc30a',
           'backup/claunch8': 'f9517948adee6fff8e974af3de889b3265866f6555fe126c8b850205e3b077cd'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_stock(src):
    """{name: bytes} for whichever of claunch3 / claunch8 the input holds."""
    src = pathlib.Path(src)
    found = {}
    if src.is_dir():
        for p in src.rglob('*'):
            if p.name.lower() in STOCK and p.is_file():
                found[p.name.lower()] = p.read_bytes()
    elif zipfile.is_zipfile(src):
        with zipfile.ZipFile(src) as z:
            for info in z.infolist():
                name = info.filename.rsplit('/', 1)[-1].lower()
                if name in STOCK and '__MACOSX' not in info.filename:
                    found[name] = z.read(info)
    else:
        sys.exit(f'{src}: not a zip or folder. Download Ricoh\'s zip:\n  {URL}')
    return found


def checked(out, rel, make):
    """make(tmp_path) writes the file; it only gets its real name once its hash is right."""
    (out / rel).parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=(out / rel).parent)
    os.close(fd)
    try:
        make(tmp)
        got = sha(pathlib.Path(tmp).read_bytes())
        if got != OUT_SHA[rel]:
            sys.exit(f'Built {rel} has sha256 {got}, expected {OUT_SHA[rel]}. Not written.')
        os.replace(tmp, out / rel)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input', help="Ricoh's gx200-125.zip, or a folder holding claunch3 and claunch8")
    ap.add_argument('-o', '--out', default=str(HERE / 'out'), help='output folder (default: out/)')
    args = ap.parse_args()

    found = read_stock(args.input)
    for name, digest in STOCK.items():
        if name not in found:
            sys.exit(f'No stock {name} in {args.input}. Use the official 1.25 download:\n  {URL}')
        if sha(found[name]) != digest:
            sys.exit(f'{name} is not the official 1.25 file (sha256 {sha(found[name])[:16]}...). Nothing written.')

    import gx200_build_cfw as build
    import gx200_nr as nr
    import gx200_adjbackup as backup
    out = pathlib.Path(args.out)
    (out / 'stock').mkdir(parents=True, exist_ok=True)
    for name, data in found.items():
        (out / 'stock' / name).write_bytes(data)
    stock3, stock8 = str(out / 'stock' / 'claunch3'), str(out / 'stock' / 'claunch8')
    checked(out, 'cfw/claunch3', lambda p: build.build(stock3, p))
    checked(out, 'nr/claunch8', lambda p: nr.build(stock8, p))
    checked(out, 'backup/claunch8', lambda p: pathlib.Path(p).write_bytes(backup.build(stock8)))

    for rel, digest in OUT_SHA.items():
        print(f'{out / rel}\n  sha256 {digest}')
    print(f'Stock files for going back: {out / "stock"}')
    print('\nNext: read README.md. In short: format the card in the camera, copy ONLY out/cfw/claunch3 to its root,\n'
          'then with the camera off turn the dial to SCENE, hold UP and press Playback.')


if __name__ == '__main__':
    main()
