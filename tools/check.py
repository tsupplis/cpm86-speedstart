"""Verify frozen references, complete source coverage, encoding and disk layout."""
import hashlib
from encode import ROOT, BASE, transform, assembled, records
from image import payloads, padded, filesystem, allocation

REFERENCES = {'boot-sector.bin': 'dc3aed33bd9297b143ed8ef4d70a0b4aa31807be0a138da185698ac8d561b487', 'basic.cmd': 'c41f2ca68d18c630ef08613e5f4b9178df084878864e4d0d626580ca04279bc3', 'speed.str': '777c5baf5f28fe777e3f57a397dac44fdd764fdf5598c21a6584e7c5c30de127', 'track0-sector9.bin': 'e88420334db238995376ef429fff1ebfdfb538d26d702f39f9e92f0704c50ff9'}


# Half-open CODE offsets. Match every assembled byte, including unchanged
# instructions inside a replacement, and leave all other bytes frozen.
BASIC_RANGES = {
    'basccp': [(9, 0x13), (0x13b, 0x13e), (0x3d6, 0x3d9), (0x5d3, 0x5d6),
               (0x653, 0x668), (0x74b, 0x74e), (0x755, 0x76a)],
    'basbdos': [(0xa40, 0xa4e), (0xa75, 0xa7b), (0xf51, 0xf5f), (0x103f, 0x1041),
                (0x1061, 0x1066), (0x1139, 0x113b), (0x1147, 0x115e),
                (0x2021, 0x2036), (0x2146, 0x2149), (0x2187, 0x2192)],
    'basbios': [(0x2b46, 0x2b5e), (0x2c16, 0x2c42), (0x3069, 0x308e)],
}


def check():
    for name, digest in REFERENCES.items():
        assert hashlib.sha256((BASE/name).read_bytes()).hexdigest() == digest, name
    k = ROOT/'kernel'
    reference = transform((BASE/'speed.str').read_bytes(), [255])
    assert (k/'speed.dec').read_bytes() == reference
    assert (k/'speed.str').read_bytes() == (BASE/'speed.str').read_bytes()
    for name, start, end in [('ccp', 0, 0xa00), ('bdos', 0xa00, 0x2500),
                             ('bios', 0x2500, 0x3f80)]:
        assert assembled(k/(name+'.h86'), start, end) == reference[128+start:128+end]
    decoded = bytearray(reference)
    for name, spans in BASIC_RANGES.items():
        changes = records(k/(name+'.h86'))
        assert set(changes) == {a for start, end in spans for a in range(start, end)}, name
        for address, value in changes.items():
            decoded[128+address] = value
    assert decoded[128+9:128+0x13] == b'\x7f\x07A:BASIC\0'
    encoded = (k/'basic.str').read_bytes()
    assert (k/'basic.dec').read_bytes() == decoded
    assert transform(encoded, [255]) == decoded
    app = (BASE/'basic.cmd').read_bytes()
    stm = (ROOT/'basic.stm').read_bytes()
    assert transform(stm, [0xb4, 0xa5]) == app
    assert stm[:128] == app[:128]
    code_end = 128 + int.from_bytes(app[1:3], 'little')*16
    assert stm[code_end:] == app[code_end:]
    image = (ROOT/'stm-basic.img').read_bytes()
    assert len(image) == 184320
    # Independent PCE parser verifies the IMD sector IDs and mixed geometry.
    assert padded(payloads(ROOT/'stm-basic.imd')) == image
    boot = bytearray((BASE/'boot-sector.bin').read_bytes())
    boot[0x40:0x66] = b'This is a SpeedStart BASIC data disk. '
    loader = bytearray((BASE/'track0-sector9.bin').read_bytes())
    loader[0xbb:0xd1] = b'Loading DR BASIC...\0\0\0'
    assert image[:512] == boot == (k/'basic-boot.bin').read_bytes()
    assert image[4096:4608] == loader == (k/'basic-loader.bin').read_bytes()
    fs = filesystem(image)
    expected = [('SPEED.STR', encoded), ('BASIC.STM', stm)]
    for name, data in expected:
        extracted = b''.join(fs[a:a+n] for a,n in allocation(fs, name))
        assert extracted == data + b'\x1a'*((-len(data)) % 128), name
    assert allocation(fs, 'SPEED.STR') == [(4096+n*1024, 1024) for n in range(2,18)]
    names = set()
    for i in range(64):
        entry = fs[4096+i*32:4096+(i+1)*32]
        if entry[0] == 0xe5:
            continue
        assert entry[0] == 0
        assert entry[9] & 128 and entry[10] & 128
        names.add(bytes(v & 127 for v in entry[1:12]))
    assert names == {b'SPEED   STR', b'BASIC   STM'}
    assert fs[512:4096] == b'\xe5'*(4096-512)
    print('PASS: original hashes; complete assembled kernel and boot sectors')
    print('PASS: fixed BASIC overlay ranges and kernel layout; CMD encoding round trips')
    print('PASS: raw/IMD sector payloads; fixed kernel allocation; BASIC file extents')


if __name__ == '__main__':
    check()
