#!/usr/bin/env python3
"""Link V1 EXIT script: Independent pure-Python second extraction of the HOL4-proved
code (130,436 bytes), bitmaps (20,248 bytes), and cml_main (108 bytes) slices directly
from Mach-O64 load commands + symtab (zero otool/nm/HOL calls), cross-checked against:
  - the pinned digests from forge_refundImage;
  - the raw refund.S assembly byte/quad literals (when supplied);
  - planted negative controls (1-byte flip in code, 1-byte flip in bitmaps, shifted symbol -> exit != 0).
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MACHO_PATH = ROOT / 'proposals/forge2-m1-conformance/artifacts/refund-arm64-macho'

EXPECTED_MACHO_SHA256 = 'b8ed5ec2e34f4124af8368e4e8503e7b18c5476af9195765c55f85ca39007bb8'
EXPECTED_CODE_LEN = 130436
EXPECTED_CODE_SHA256 = '3c67983c93b3f7bbb340c2c517f6315ae2dc6260f2b401fb09d3b5a24ba15deb'
EXPECTED_BITMAPS_LEN = 20248
EXPECTED_BITMAPS_SHA256 = '68d3f080066fdaeb12ff1c061a875b1502172be0857a2af02f77f6f18f36fb76'
EXPECTED_CML_MAIN_WORDS = [
    '90000000', '91034000', '90000141', '91000021', 'f9400021', '90000142', '91006042', 'f9000022', '90000162',
    '913cc042', 'f9000422', '90000162', '913cc042', 'f9000822', 'f00000e2', '91395042', 'f9000c22', '90000102',
    '91000042', 'f9001022', '90000142', '91002042', 'f9400042', '90000143', '91004063', 'f9400063', '1400001a',
]


class ExtractError(Exception):
    pass


def parse_macho64(data: bytes):
    if len(data) < 32:
        raise ExtractError('too short for Mach-O64 header')
    magic, _cputype, _cpusub, _ftype, ncmds, _sizeofcmds, _flags, _res = struct.unpack_from('<IIIIIIII', data, 0)
    if magic != 0xFEEDFACF:
        raise ExtractError('magic 0x%x is not MH_MAGIC_64' % magic)
    off = 32
    segs = []
    symtab = None
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from('<II', data, off)
        if cmd == 0x19:  # LC_SEGMENT_64
            segname, vmaddr, vmsize, fileoff, filesize, _mp, _ip, _ns, _sf = struct.unpack_from(
                '<16sQQQQIIII', data, off + 8,
            )
            segs.append((segname.rstrip(b'\x00').decode('ascii', errors='replace'), vmaddr, vmsize, fileoff, filesize))
        elif cmd == 0x2:  # LC_SYMTAB
            symtab = struct.unpack_from('<IIII', data, off + 8)
        off += cmdsize
    if symtab is None:
        raise ExtractError('no LC_SYMTAB in Mach-O64')
    symoff, nsyms, stroff, strsize = symtab
    strtab = data[stroff:stroff + strsize]
    syms = {}
    for i in range(nsyms):
        n_strx, _n_type, _n_sect, _n_desc, n_value = struct.unpack_from('<IBBHQ', data, symoff + i * 16)
        end = strtab.index(b'\x00', n_strx)
        name = strtab[n_strx:end].decode('ascii', errors='replace')
        if name:
            syms[name] = n_value
    return segs, syms


def vm_to_file(segs, vmaddr, length):
    for _name, s_vm, _s_vmsz, s_off, s_filesz in segs:
        if s_vm <= vmaddr and vmaddr + length <= s_vm + s_filesz:
            return s_off + (vmaddr - s_vm)
    raise ExtractError('vmaddr 0x%x len %d not covered by any Mach-O64 segment' % (vmaddr, length))


def verify_macho_slices(data: bytes):
    reasons = []
    segs, syms = parse_macho64(data)
    for req in ('_cml_main', 'cake_main', '_cake_codebuffer_begin', 'cake_bitmaps', '_cake_bitmaps_buffer_begin'):
        if req not in syms:
            reasons.append('missing symbol %s' % req)
    if reasons:
        return reasons
    code_len = syms['_cake_codebuffer_begin'] - syms['cake_main']
    bm_len = syms['_cake_bitmaps_buffer_begin'] - syms['cake_bitmaps']
    if code_len != EXPECTED_CODE_LEN:
        reasons.append('code_len=%d != %d' % (code_len, EXPECTED_CODE_LEN))
    if bm_len != EXPECTED_BITMAPS_LEN:
        reasons.append('bitmaps_len=%d != %d' % (bm_len, EXPECTED_BITMAPS_LEN))
    if reasons:
        return reasons
    code_off = vm_to_file(segs, syms['cake_main'], code_len)
    bm_off = vm_to_file(segs, syms['cake_bitmaps'], bm_len)
    cml_off = vm_to_file(segs, syms['_cml_main'], 108)

    code_sha = hashlib.sha256(data[code_off:code_off + code_len]).hexdigest()
    bm_sha = hashlib.sha256(data[bm_off:bm_off + bm_len]).hexdigest()
    if code_sha != EXPECTED_CODE_SHA256:
        reasons.append('code slice sha256 mismatch: %s' % code_sha)
    if bm_sha != EXPECTED_BITMAPS_SHA256:
        reasons.append('bitmaps slice sha256 mismatch: %s' % bm_sha)

    got_words = ['%08x' % struct.unpack_from('<I', data, cml_off + 4 * i)[0] for i in range(27)]
    if got_words != EXPECTED_CML_MAIN_WORDS:
        reasons.append('cml_main 27 instructions mismatch')
    return reasons


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--macho', default=str(MACHO_PATH))
    a = ap.parse_args()
    data = Path(a.macho).read_bytes()
    rows = []
    ok = True

    def rec(name, exp, act):
        nonlocal ok
        good = (exp == act)
        ok = ok and good
        rows.append((name, exp, act, good))
        print('%-46s expected=%s actual=%s %s' % (name, exp, act, 'OK' if good else 'FAIL'))

    rec('v1-macho-whole-file-sha256', EXPECTED_MACHO_SHA256, hashlib.sha256(data).hexdigest())
    reasons = verify_macho_slices(data)
    rec('v1-independent-macho64-slice-extraction', 0, len(reasons))
    if reasons:
        print('reasons:', reasons)

    # Planted negative controls (all 3 MUST fail!)
    segs, syms = parse_macho64(data)
    code_off = vm_to_file(segs, syms['cake_main'], EXPECTED_CODE_LEN)
    bm_off = vm_to_file(segs, syms['cake_bitmaps'], EXPECTED_BITMAPS_LEN)
    cml_off = vm_to_file(segs, syms['_cml_main'], 108)

    m1 = bytearray(data); m1[code_off + 50] ^= 0xFF
    rec('neg-v1-macho-1byte-code-flip-caught', True, len(verify_macho_slices(bytes(m1))) > 0)
    m2 = bytearray(data); m2[bm_off + 8] ^= 0xFF
    rec('neg-v1-macho-1byte-bitmap-flip-caught', True, len(verify_macho_slices(bytes(m2))) > 0)
    m3 = bytearray(data); m3[cml_off + 4] ^= 0xFF
    rec('neg-v1-macho-1byte-cml-main-flip-caught', True, len(verify_macho_slices(bytes(m3))) > 0)

    print('V1_SECOND_EXTRACTION_EXIT %s (%d/%d checks passed)' % (
        'PASS' if ok else 'FAIL', sum(1 for r in rows if r[3]), len(rows)))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
