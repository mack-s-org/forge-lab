/* Link X5 + V2 + X6: Minimal, freestanding, libc-free, 100% model-total FFI for the refund binary.
 *
 * Replaces CakeML's 890-line basis_ffi.c (which links libc, calls open/close/malloc, and aborts on
 * assert(alen >= 1) in fficlose — U393).
 *
 * Every function below is total (zero assert, zero abort, zero libc, zero heap allocation):
 *   - ffiread:    reads stdin (fd 0) via direct Linux syscall SYS_read; returns error byte 1 on any invalid call.
 *   - ffiwrite:   writes stdout/stderr (fd 1 or 2) via direct Linux syscall SYS_write; returns error byte 1 otherwise.
 *   - ffiopen_in: refuses all opens (no openat syscall); returns error byte 1 if alen >= 1.
 *   - fficlose:   refuses all closes (no close syscall, no assert on alen == 0!); returns error byte 1 if alen >= 1.
 */

extern long forge_sys_read(long fd, void *buf, unsigned long count);
extern long forge_sys_write(long fd, const void *buf, unsigned long count);

static unsigned long byte2_to_u64(const unsigned char *b) {
    return ((unsigned long)b[0] << 8) | (unsigned long)b[1];
}

static void u64_to_byte2(unsigned long v, unsigned char *b) {
    b[0] = (unsigned char)((v >> 8) & 0xFFUL);
    b[1] = (unsigned char)(v & 0xFFUL);
}

static long byte8_to_i64(const unsigned char *b) {
    unsigned long u =
        ((unsigned long)b[0] << 56) | ((unsigned long)b[1] << 48) |
        ((unsigned long)b[2] << 40) | ((unsigned long)b[3] << 32) |
        ((unsigned long)b[4] << 24) | ((unsigned long)b[5] << 16) |
        ((unsigned long)b[6] << 8)  |  (unsigned long)b[7];
    return (long)u;
}

void ffiread(unsigned char *c, long clen, unsigned char *a, long alen) {
    if (alen < 1) return;
    if (clen != 8 || alen < 4) {
        a[0] = 1;
        return;
    }
    long fd = byte8_to_i64(c);
    unsigned long n = byte2_to_u64(a);
    if (fd != 0 || (unsigned long)alen < n + 4UL) {
        a[0] = 1;
        return;
    }
    long nread = forge_sys_read(0, a + 4, n);
    if (nread < 0 || (unsigned long)nread > n) {
        a[0] = 1;
        return;
    }
    a[0] = 0;
    u64_to_byte2((unsigned long)nread, a + 1);
}

void ffiwrite(unsigned char *c, long clen, unsigned char *a, long alen) {
    if (alen < 1) return;
    if (clen != 8 || alen < 4) {
        a[0] = 1;
        return;
    }
    long fd = byte8_to_i64(c);
    unsigned long n = byte2_to_u64(a);
    unsigned long off = byte2_to_u64(a + 2);
    if ((fd != 1 && fd != 2) || (unsigned long)alen < n + off + 4UL) {
        a[0] = 1;
        return;
    }
    long nw = forge_sys_write(fd, a + 4 + off, n);
    if (nw < 0 || (unsigned long)nw > n) {
        a[0] = 1;
        return;
    }
    a[0] = 0;
    u64_to_byte2((unsigned long)nw, a + 1);
}

void ffiopen_in(unsigned char *c, long clen, unsigned char *a, long alen) {
    (void)c;
    (void)clen;
    if (alen >= 1) {
        a[0] = 1;
    }
}

void fficlose(unsigned char *c, long clen, unsigned char *a, long alen) {
    (void)c;
    (void)clen;
    if (alen >= 1) {
        a[0] = 1;
    }
}
