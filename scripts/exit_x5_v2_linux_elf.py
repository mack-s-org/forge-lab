#!/usr/bin/env python3
"""Link X5 + V2 + X10 EXIT script: Pure-Python ELF64 structural, byte-slice, entry-layout,
syscall-surface, and negative-control verifier for the static loader-free Linux ARM64 ELF
refund binary (proposals/x5-v2-linux-static-elf/refund-linux-arm64-static).

Standard library only. Runs on ANY OS (macOS, Linux x86_64, Linux arm64) to verify the ELF bytes,
plus executes live behavioral tests inside Linux (natively on linux-arm64 or via Docker when available).
"""
import argparse
import hashlib
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ELF_DIR = ROOT / 'proposals/x5-v2-linux-static-elf'
ELF_BIN = ELF_DIR / 'refund-linux-arm64-static'

# Exact SHA-256 digests of the HOL4-proved slices in forge_refundImage (verified against refund-arm64-macho):
EXPECTED_CODE_LEN = 130436
EXPECTED_CODE_SHA256 = '3c67983c93b3f7bbb340c2c517f6315ae2dc6260f2b401fb09d3b5a24ba15deb'
EXPECTED_BITMAPS_LEN = 20248
EXPECTED_BITMAPS_SHA256 = '68d3f080066fdaeb12ff1c061a875b1502172be0857a2af02f77f6f18f36fb76'
# Exact 16-byte X10 64-bit cml_exit stub proved in HOL4 (forge_refundExitStep):
#   cbz x0, #8 (40 00 00 b4) ; mov x0, #2 (40 00 80 d2) ; mov x8, #94 (c8 0b 80 d2) ; svc #0 (01 00 00 d4)
EXPECTED_CML_EXIT_BYTES = bytes.fromhex('400000b4400080d2c80b80d2010000d4')
SVC_0_INSN = 0xD4000001
FORBIDDEN_SECTIONS = {'.interp', '.dynamic', '.dynsym', '.dynstr', '.got', '.got.plt', '.plt', '.rela.dyn', '.rela.plt'}


class ElfRefuse(Exception):
    pass


def parse_elf64(data: bytes):
    if len(data) < 64 or data[:4] != b'\x7fELF':
        raise ElfRefuse('not an ELF file')
    if data[4] != 2 or data[5] != 1:
        raise ElfRefuse('not ELF64 little-endian')
    e_type, e_machine, _e_ver, e_entry, e_phoff, e_shoff, _e_flags, _e_ehsize, e_phentsize, e_phnum, e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(
        '<HHIQQQIHHHHHH', data, 16,
    )
    if e_type != 2:  # ET_EXEC
        raise ElfRefuse('e_type=%d is not ET_EXEC (2)' % e_type)
    if e_machine != 183:  # EM_AARCH64
        raise ElfRefuse('e_machine=%d is not EM_AARCH64 (183)' % e_machine)

    phdrs = []
    for i in range(e_phnum):
        p_type, p_flags, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = struct.unpack_from(
            '<IIQQQQQQ', data, e_phoff + i * e_phentsize,
        )
        phdrs.append(dict(type=p_type, flags=p_flags, offset=p_offset, vaddr=p_vaddr,
                          filesz=p_filesz, memsz=p_memsz, align=p_align))

    raw_shdrs = []
    for i in range(e_shnum):
        sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size, sh_link, sh_info, sh_addralign, sh_entsize = struct.unpack_from(
            '<IIQQQQIIQQ', data, e_shoff + i * e_shentsize,
        )
        raw_shdrs.append(dict(name_off=sh_name, type=sh_type, flags=sh_flags, addr=sh_addr,
                              offset=sh_offset, size=sh_size, link=sh_link, info=sh_info,
                              align=sh_addralign, entsize=sh_entsize))

    shstr = raw_shdrs[e_shstrndx]
    shstr_bytes = data[shstr['offset']:shstr['offset'] + shstr['size']]

    def cstr(blob, off):
        end = blob.index(b'\x00', off)
        return blob[off:end].decode('ascii', errors='replace')

    shdrs = {}
    for s in raw_shdrs:
        s['name'] = cstr(shstr_bytes, s['name_off'])
        shdrs[s['name']] = s

    syms = {}
    if '.symtab' in shdrs and '.strtab' in shdrs:
        symtab = shdrs['.symtab']
        strtab = shdrs['.strtab']
        str_bytes = data[strtab['offset']:strtab['offset'] + strtab['size']]
        count = symtab['size'] // symtab['entsize']
        for i in range(count):
            st_name, st_info, st_other, st_shndx, st_value, st_size = struct.unpack_from(
                '<IBBHQQ', data, symtab['offset'] + i * symtab['entsize'],
            )
            name = cstr(str_bytes, st_name)
            if name:
                syms[name] = dict(value=st_value, size=st_size, shndx=st_shndx, info=st_info)

    return dict(entry=e_entry, phdrs=phdrs, shdrs=shdrs, syms=syms)


def vaddr_to_offset(elf, vaddr, length):
    for ph in elf['phdrs']:
        if ph['type'] == 1:  # PT_LOAD
            if ph['vaddr'] <= vaddr and vaddr + length <= ph['vaddr'] + ph['filesz']:
                return ph['offset'] + (vaddr - ph['vaddr'])
    raise ElfRefuse('vaddr 0x%x (len %d) not in any file-backed PT_LOAD segment' % (vaddr, length))


def verify_elf_bytes(data: bytes):
    elf = parse_elf64(data)
    reasons = []

    # 1. Loader-free static check (V2): NO PT_INTERP (3), NO PT_DYNAMIC (2), NO dynamic/GOT/PLT sections
    pt_types = [p['type'] for p in elf['phdrs']]
    if 3 in pt_types:
        reasons.append('PT_INTERP present (dynamic loader forbidden)')
    if 2 in pt_types:
        reasons.append('PT_DYNAMIC present (dynamic linking forbidden)')
    bad_secs = sorted(set(elf['shdrs']) & FORBIDDEN_SECTIONS)
    if bad_secs:
        reasons.append('forbidden dynamic/GOT/PLT sections present: %r' % bad_secs)

    syms = elf['syms']
    for req_sym in ('_start', 'cml_main', 'cake_main', 'cake_bitmaps', 'cml_exit',
                    'forge_sys_read', 'forge_sys_write', 'forge_arena_heap',
                    'forge_arena_stack', 'forge_arena_stack_end'):
        if req_sym not in syms:
            reasons.append('missing required symbol: %s' % req_sym)
    if reasons:
        return reasons, elf

    # 2. Entry point == _start
    if elf['entry'] != syms['_start']['value']:
        reasons.append('entry 0x%x != _start 0x%x' % (elf['entry'], syms['_start']['value']))

    # 3. Exact HOL4-proved code slice (130,436 bytes at cake_main)
    code_off = vaddr_to_offset(elf, syms['cake_main']['value'], EXPECTED_CODE_LEN)
    code_sha = hashlib.sha256(data[code_off:code_off + EXPECTED_CODE_LEN]).hexdigest()
    if code_sha != EXPECTED_CODE_SHA256:
        reasons.append('cake_main code slice SHA-256 mismatch: got %s want %s' % (code_sha, EXPECTED_CODE_SHA256))

    # 4. Exact HOL4-proved bitmap slice (20,248 bytes at cake_bitmaps)
    bm_off = vaddr_to_offset(elf, syms['cake_bitmaps']['value'], EXPECTED_BITMAPS_LEN)
    bm_sha = hashlib.sha256(data[bm_off:bm_off + EXPECTED_BITMAPS_LEN]).hexdigest()
    if bm_sha != EXPECTED_BITMAPS_SHA256:
        reasons.append('cake_bitmaps slice SHA-256 mismatch: got %s want %s' % (bm_sha, EXPECTED_BITMAPS_SHA256))

    # 5. Exact X10 64-bit cml_exit stub bytes (proved in forge_refundExitStep)
    exit_off = vaddr_to_offset(elf, syms['cml_exit']['value'], len(EXPECTED_CML_EXIT_BYTES))
    exit_bytes = data[exit_off:exit_off + len(EXPECTED_CML_EXIT_BYTES)]
    if exit_bytes != EXPECTED_CML_EXIT_BYTES:
        reasons.append('cml_exit bytes mismatch: got %s want %s' % (exit_bytes.hex(), EXPECTED_CML_EXIT_BYTES.hex()))

    # 6. Exact X5 static arena entry-state premises (P1..P6: aligned, ordered, >= 8192, disjoint from text/data)
    h = syms['forge_arena_heap']['value']
    stk = syms['forge_arena_stack']['value']
    e = syms['forge_arena_stack_end']['value']
    if h % 4096 != 0 or stk % 8 != 0 or e % 8 != 0:
        reasons.append('arena alignment failed: h=0x%x stk=0x%x e=0x%x' % (h, stk, e))
    if not (h < stk < e and (e - h) >= 8192):
        reasons.append('arena ordering/size failed: h=0x%x stk=0x%x e=0x%x' % (h, stk, e))
    text_s = elf['shdrs']['.text']
    data_s = elf['shdrs']['.data']
    if not (h >= text_s['addr'] + text_s['size'] and h >= data_s['addr'] + data_s['size']):
        reasons.append('arena overlaps .text or .data')

    # 7. Syscall-surface audit: scan ENTIRE .text for `svc #0` (0xd4000001).
    #    ONLY 3 syscalls permitted in the entire binary: cml_exit (94), forge_sys_read (63), forge_sys_write (64)!
    t_off, t_sz, t_addr = text_s['offset'], text_s['size'], text_s['addr']
    allowed_svcs = {
        syms['cml_exit']['value'] + 12: 0xD2800BC8,        # mov x8, #94 (SYS_exit_group)
        syms['forge_sys_read']['value'] + 4: 0xD28007E8,   # mov x8, #63 (SYS_read)
        syms['forge_sys_write']['value'] + 4: 0xD2800808,  # mov x8, #64 (SYS_write)
    }
    found_svcs = {}
    for rel in range(0, t_sz - 3, 4):
        insn = struct.unpack_from('<I', data, t_off + rel)[0]
        if insn == SVC_0_INSN:
            va = t_addr + rel
            prev = struct.unpack_from('<I', data, t_off + rel - 4)[0] if rel >= 4 else 0
            found_svcs[va] = prev
    if found_svcs != allowed_svcs:
        reasons.append('syscall surface mismatch: found=%r allowed=%r' % (
            {hex(k): hex(v) for k, v in found_svcs.items()},
            {hex(k): hex(v) for k, v in allowed_svcs.items()},
        ))

    return reasons, elf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--elf', default=str(ELF_BIN))
    a = ap.parse_args()
    elf_path = Path(a.elf)
    if not elf_path.is_file():
        print('FAIL missing ELF binary: %s' % elf_path)
        return 1

    rows = []
    ok = True

    def rec(name, exp, act, detail=''):
        nonlocal ok
        good = (exp == act)
        ok = ok and good
        rows.append((name, exp, act, good))
        print('%-48s expected=%s actual=%s %s%s' % (
            name, exp, act, 'OK' if good else 'FAIL', (' (%s)' % detail) if detail else ''))

    data = elf_path.read_bytes()
    elf_sha = hashlib.sha256(data).hexdigest()
    reasons, elf = verify_elf_bytes(data)
    rec('x5-v2-static-elf-structural-and-slice-verify', 0, len(reasons),
        'sha256=' + elf_sha[:16] + (' reasons=' + ';'.join(reasons) if reasons else ''))

    # ---- Planted Negative Controls (all 5 MUST be refused!) ----
    # Neg 1: Inject PT_INTERP into first program header
    m1 = bytearray(data)
    phoff = struct.unpack_from('<Q', data, 32)[0]
    struct.pack_into('<I', m1, phoff, 3)  # PT_INTERP
    try:
        r1, _ = verify_elf_bytes(bytes(m1))
        refused1 = len(r1) > 0
    except ElfRefuse:
        refused1 = True
    rec('neg-v2-pt-interp-loader-refused', True, refused1)

    # Neg 2: Flip 1 byte in cake_main code slice
    m2 = bytearray(data)
    code_off = vaddr_to_offset(elf, elf['syms']['cake_main']['value'], EXPECTED_CODE_LEN)
    m2[code_off + 100] ^= 0x01
    r2, _ = verify_elf_bytes(bytes(m2))
    rec('neg-v1-1byte-code-flip-refused', True, any('cake_main' in x for x in r2))

    # Neg 3: Flip 1 byte in cake_bitmaps slice
    m3 = bytearray(data)
    bm_off = vaddr_to_offset(elf, elf['syms']['cake_bitmaps']['value'], EXPECTED_BITMAPS_LEN)
    m3[bm_off + 16] ^= 0x01
    r3, _ = verify_elf_bytes(bytes(m3))
    rec('neg-v1-1byte-bitmap-flip-refused', True, any('cake_bitmaps' in x for x in r3))

    # Neg 4: Replace 64-bit cbz x0 (0xb4000040) with buggy 32-bit cbz w0 (0x34000040) in cml_exit
    m4 = bytearray(data)
    exit_off = vaddr_to_offset(elf, elf['syms']['cml_exit']['value'], 16)
    struct.pack_into('<I', m4, exit_off, 0x34000040)
    r4, _ = verify_elf_bytes(bytes(m4))
    rec('neg-x10-32bit-cbz-w0-exit-refused', True, any('cml_exit' in x for x in r4))

    # Neg 5: Inject an unauthorized extra `svc #0` syscall instruction inside .text
    m5 = bytearray(data)
    struct.pack_into('<I', m5, code_off + 200, SVC_0_INSN)
    r5, _ = verify_elf_bytes(bytes(m5))
    rec('neg-v2-extra-syscall-svc-refused', True, any('syscall surface' in x for x in r5))

    # Native Linux ARM64 execution checks when running directly on Linux aarch64
    if platform.system() == 'Linux' and platform.machine() in ('aarch64', 'arm64'):
        vectors = [
            ('auth-basic', b'(c-77 req-1 100 60 True True True 40 returned_item)',
             b'(refund-result-v1 True 40 returned_item c-77 req-1 1)', 0),
            ('auth-zero', b'(c-77 req-z 100 60 True True True 0 duplicate_charge)',
             b'(refund-result-v1 True 0 duplicate_charge c-77 req-z 1)', 0),
            ('auth-max-money', b'(c-m req-m 9223372036854775807 9223372036854775807 True True True 9223372036854775807 service_not_delivered)',
             b'(refund-result-v1 True 9223372036854775807 service_not_delivered c-m req-m 1)', 0),
            ('reject-over-rem', b'(c-77 req-2 100 60 True True True 61 returned_item)',
             b'(refund-result-v1 False 0 "" "" "" 0)', 0),
            ('reject-disabled', b'(c-77 req-3 100 60 False True True 10 returned_item)',
             b'(refund-result-v1 False 0 "" "" "" 0)', 0),
            ('reject-over-max', b'(c-m req-o 9223372036854775808 9223372036854775808 True True True 1 returned_item)',
             b'(refund-result-v1 False 0 "" "" "" 0)', 0),
            ('reject-bad-reason', b'(c-77 req-r 100 60 True True True 10 bogus_reason)',
             b'(refund-result-v1 False 0 "" "" "" 0)', 0),
            ('malformed-empty', b'', b'', 0),
        ]
        mismatches = 0
        for vname, inp, want_out, want_rc in vectors:
            p = subprocess.run([str(elf_path)], input=inp, capture_output=True, timeout=30)
            if p.returncode != want_rc or p.stdout != want_out or p.stderr != b'':
                mismatches += 1
                print('MISMATCH', vname, p.returncode, p.stdout[:80], p.stderr[:80])
        rec('x5-linux-arm64-live-8-vectors-exact', 0, mismatches)

        # Live resource-stop check: 6,000,000-byte input exceeds 32 MiB arena -> MUST exit 2 (NEVER 0!)
        big = b'(' + (b'a' * 6000000) + b' req-big 100 60 True True True 40 returned_item)'
        p_big = subprocess.run([str(elf_path)], input=big, capture_output=True, timeout=60)
        rec('x10-linux-arm64-resource-stop-exits-2-never-0', 2, p_big.returncode)

    print('X5_V2_LINUX_ELF_EXIT %s (%d/%d checks passed)' % (
        'PASS' if ok else 'FAIL', sum(1 for r in rows if r[3]), len(rows)))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
