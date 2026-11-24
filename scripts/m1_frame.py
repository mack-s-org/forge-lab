"""Link X15: Strict M1 output frame parser and renderer (committed from drafts/fail-closed/frame.py).

Standard library only. All strings are byte strings (CakeML 8-bit chars).
"""
import re

TAG = b'refund-result-v1'
REJECTED_BYTES = b'(refund-result-v1 False 0 "" "" "" 0)'
AUTHORIZED_PREFIX = b'(refund-result-v1 True '
MAX_MONEY = 9223372036854775807
APPROVED_REASONS = [b'duplicate_charge', b'service_not_delivered', b'returned_item']


def is_space(b):
    return b == 32 or 9 <= b <= 13


def is_safe_char(b):
    return b not in b'()"\x00' and not is_space(b)


ESCAPES = {9: b'\\t', 10: b'\\n', 92: b'\\\\', 34: b'\\"'}


def make_str_safe(s):
    if s == b'':
        return b'""'
    if all(is_safe_char(b) for b in s):
        return s
    return b'"' + b''.join(ESCAPES.get(b, bytes([b])) for b in s) + b'"'


def int_to_string(i):
    return (b'~' if i < 0 else b'') + str(abs(i)).encode()


def bool_atom(v):
    return b'True' if v else b'False'


def render_fields(ok, amount, reason, charge, request, count):
    atoms = [TAG, bool_atom(ok), int_to_string(amount), make_str_safe(reason),
             make_str_safe(charge), make_str_safe(request), int_to_string(count)]
    return b'(' + b' '.join(atoms) + b')'


def render_request(charge, request, original, remaining, enabled, opened, candidate, amount, reason):
    atoms = [make_str_safe(charge), make_str_safe(request), int_to_string(original), int_to_string(remaining),
             bool_atom(enabled), bool_atom(opened), bool_atom(candidate), int_to_string(amount),
             make_str_safe(reason)]
    return b'(' + b' '.join(atoms) + b')'


class Err(Exception):
    pass


CANON_INT = re.compile(rb'(0|[1-9][0-9]*)\Z')


def _strict_atom(s, i):
    if i < len(s) and s[i] == 34:
        j, val = i + 1, bytearray()
        while True:
            if j >= len(s):
                raise Err('strict: unterminated quoted atom')
            c = s[j]
            if c == 34:
                j += 1
                break
            if c == 92:
                if j + 1 >= len(s) or s[j + 1] not in b'\\"tn':
                    raise Err('strict: escape not emitted by the printer')
                val.append({92: 92, 34: 34, 116: 9, 110: 10}[s[j + 1]])
                j += 2
                continue
            if c in (9, 10):
                raise Err('strict: raw tab or newline in quoted atom')
            val.append(c)
            j += 1
        val = bytes(val)
    else:
        j = i
        while j < len(s) and is_safe_char(s[j]):
            j += 1
        if j == i:
            raise Err('strict: empty bare atom')
        val = s[i:j]
    if make_str_safe(val) != s[i:j]:
        raise Err('strict: atom spelling is not canonical')
    return val, j


def strict_parse(s):
    if not isinstance(s, (bytes, bytearray)):
        raise Err('strict: not bytes')
    s = bytes(s)
    if s[:1] != b'(':
        raise Err('strict: no opening parenthesis')
    i, vals = 1, []
    for k in range(7):
        v, i = _strict_atom(s, i)
        vals.append(v)
        sep = b' ' if k < 6 else b')'
        if s[i:i + 1] != sep:
            raise Err('strict: separator %r missing after field %d' % (sep, k + 1))
        i += 1
    if i != len(s):
        raise Err('strict: bytes after the frame')
    tag, okb, amb, reason, charge, request, cnb = vals
    if tag != TAG:
        raise Err('strict: wrong tag')
    if okb not in (b'True', b'False'):
        raise Err('strict: not a boolean')
    for x in (amb, cnb):
        if not CANON_INT.match(x):
            raise Err('strict: integer not canonical')
    out = (okb == b'True', int(amb), reason, charge, request, int(cnb))
    if render_fields(*out) != s:
        raise Err('strict: re-render differs')
    return out


def strict_accepts(s):
    try:
        return strict_parse(s)
    except Err:
        return None
