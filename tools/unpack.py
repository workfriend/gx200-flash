"""Pull the ?LAUNCHn firmware files out of Ricoh's update zips and check their checksums.

Usage (from m32r-cam/work):  python3 -I ../tools/unpack.py ../firmware/*.zip ../*.zip
Writes fw/gx200_<n>.bin.
"""
import pathlib, re, struct, sys, zipfile, hashlib

NAMES = (("gx200", "gx200"),)


def checksum(d, load):
    # sum(byte * (((load + i) % 6) + 2)) over the payload
    return sum(((load + k) % 6 + 2) * sum(d[k::6]) for k in range(6)) & 0xFFFFFFFF


out = pathlib.Path("fw")
out.mkdir(exist_ok=True)
for z in sys.argv[1:]:
    p = pathlib.Path(z)
    model = next((m for k, m in NAMES if p.name.lower().startswith(k)), None)
    if not model or not zipfile.is_zipfile(p):
        print("skip", p)
        continue
    with zipfile.ZipFile(p) as zf:
        for info in zf.infolist():
            name = info.filename.rsplit("/", 1)[-1]
            if "MACOSX" in info.filename or not re.fullmatch(r".launch\d", name, re.I):
                continue
            d = zf.read(info)
            u = lambda o: struct.unpack_from(">I", d, o)[0]
            load, total, stored = u(0x20), u(0x164), u(0x16C)
            calc = checksum(d[0x200:0x200 + total], load)
            dst = out / f"{model}_{name[-1]}.bin"
            dst.write_bytes(d)
            print(f"{dst}  {len(d)} bytes  sha256 {hashlib.sha256(d).hexdigest()[:12]}  "
                  f"checksum {'OK' if calc == stored else 'MISMATCH'} ({stored:#x})")
