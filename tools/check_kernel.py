"""Run an STM probe and CCP commands against the built BASIC kernel in PCE."""
import argparse
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time

from check_live import CFG, KEYS, screen
from encode import ROOT, assembled, records, transform
from image import add_file, disk_image, imagedisk, padded, payloads


def test_disk(folder, assembler):
    shutil.copyfile(ROOT/'tools/probe.a86', folder/'probe.a86')
    subprocess.run([assembler, 'probe.a86'], cwd=folder, check=True, timeout=30)
    path = folder/'probe.h86'
    # Single CODE group, base page at 0, entry at 0100h.
    code = bytes(256) + assembled(path, 256, max(records(path)) + 1)
    code += bytes(-len(code) % 16)
    n = len(code) // 16
    cmd = struct.pack('<B4H', 1, n, 0, n, n) + bytes(119) + code
    fs = bytearray(b'\xe5' * (320*512))
    block, entry = add_file(fs, 'SPEED.STR', (ROOT/'kernel/basic.str').read_bytes(), 2, 0, True)
    block, entry = add_file(fs, 'BASIC.STM', transform(cmd, [0xb4, 0xa5]), block, entry, True)
    add_file(fs, 'CHECK.TXT', b'SPEEDSTART FILE\r\n', block, entry)
    return disk_image(fs), 9*512 + entry*32


def exercise(folder, rom):
    config = CFG.format(rom=rom).replace('floppy_disk_drives=1', 'floppy_disk_drives=2')
    config = config.replace('drive0=0', 'drive0=0 drive1=1')
    config += 'disk { drive=1 type="auto" file="b.imd" optional=0 }\n'
    (folder/'cfg').write_text(config)
    keys = {**KEYS, '=': 'Equal', '.': 'Period', ':': '+Shift Semicolon -Shift'}
    log = folder/'pce.log'
    with log.open('wb') as output, subprocess.Popen(
            ['pce-ibmpc', '-c', 'cfg', '-t', 'null', '-g', 'cga'], cwd=folder,
            stdin=subprocess.PIPE, stdout=output, stderr=subprocess.STDOUT) as guest:
        def send(command):
            guest.stdin.write((command+'\n').encode())
            guest.stdin.flush()

        def expect(label, *lines):
            # Advance in bounded chunks. Never type or change media before
            # the previous guest action has visibly completed.
            frame = ''
            deadline = time.monotonic() + 40
            for i in range(12):
                file = folder/f'{label}{i}.bin'
                if file.exists():
                    file.unlink()
                send(f'c 400000\nsave "{file.name}" bin b800:0000 fa0')
                while not file.exists() or file.stat().st_size != 4000:
                    if guest.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError(label + ': ' + log.read_text(errors='replace')[-1000:])
                    time.sleep(0.01)
                frame = screen(file.read_bytes()).strip()
                # Old TYPE output remains on screen after the next command.
                visible = tuple(line for line in frame.splitlines() if line)
                if visible[-len(lines):] == lines:
                    return
                if 'FAIL' in frame:
                    break
            raise AssertionError(f'{label}: expected {lines}\n{frame}')

        def command(text, *lines):
            for char in text:
                send('key '+keys.get(char, char)+'\nc 60000')
            send('key Return')
            expect(text.split()[0].rstrip(':'), *lines)

        try:
            expect('boot', 'MEM OK', 'ATTR OK', 'CACHE OK', 'SWAP A')
            for drive, disk, marker in [(0, 'newa', 'SWAP B'), (1, 'newb', 'SWAP SELECTIVE'),
                                        (1, 'lastb', 'RESET OK')]:
                send(f'm disk.id {drive}\nm disk.eject {drive}\nm disk.insert {disk}.imd\nkey Return')
                if disk == 'lastb':
                    expect(disk, marker, 'A>')
                else:
                    expect(disk, marker)
            command('ren =check.txt', '=CHECK.TXT?', 'A>')
            command('type check.txt', 'A>type check.txt', 'SPEEDSTART FILE', 'A>')
            command('ren right.txt=check.txt', 'A>ren right.txt=check.txt', 'A>')
            command('b:', 'A>b:', 'B>')
            command('p:', 'P:?', 'B>')
            command('bogus', 'BOGUS?', 'B>')
            command('dir', 'B: CHECK    TXT', 'B>')
            command('a:', 'B>a:', 'A>')
            command('type right.txt', 'A>type right.txt', 'SPEEDSTART FILE', 'A>')
            send('q')
            if guest.wait(timeout=10):
                raise RuntimeError(log.read_text(errors='replace')[-1000:])
        finally:
            if guest.poll() is None:
                guest.kill()
    messages = log.read_text(errors='replace')
    assert 'unknown key:' not in messages
    for drive, disk in [(0, 'newa'), (1, 'newb'), (1, 'lastb')]:
        assert f'inserting disk {drive} ({disk}.imd)' in messages, disk


def run(rom, assembler):
    with tempfile.TemporaryDirectory(prefix='stm-kernel-') as temp:
        folder = Path(temp)
        image, entry = test_disk(folder, assembler)
        disks = ('disk', 'b', 'newa', 'newb', 'lastb')
        for name in disks:
            (folder/(name+'.imd')).write_bytes(imagedisk(image))
        exercise(folder, rom)
        # Compare all sectors, including the hidden loader. Only the valid
        # rename and two deliberately committed records may reach the disks.
        for name in disks:
            expected = image.copy()
            if name in ('disk', 'lastb'):
                start = (38 if name == 'disk' else 37)*9*512
                expected[start:start+128] = b'TEST RECORD'.ljust(128, b'\0')
            if name == 'newa':
                expected[entry+1:entry+9] = b'RIGHT   '
            actual = padded(payloads(folder/(name+'.imd')))
            if actual != expected:
                offset = next(i for i, pair in enumerate(zip(actual, expected)) if pair[0] != pair[1])
                raise AssertionError(f'{name}.imd: unexpected change at {offset:#x}')
    print('PASS: BDOS memory release, cleanup and disk attribute protection')
    print('PASS: BIOS read recovery, A/B media swaps, full and selective resets, retained B write')
    print('PASS: CCP blank and valid REN, TYPE, drive selection and command error recovery')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rom-dir', type=Path, required=True)
    parser.add_argument('--asm86', default='cpm86_asm86')
    args = parser.parse_args()
    run(args.rom_dir.resolve(), args.asm86)
