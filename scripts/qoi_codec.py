# -*- coding: utf-8 -*-
"""
Exact GameMaker QOI / QOI+BZ2 ('fioq' / '2zoq') decoder matching AloneWithYou.exe.
Used by verify_final_mod.py to verify every TXTR texture page in data.win.
"""
import bz2
import struct


def dec_exe_exact(blob: bytes):
    """Decode a GM-QOI ('fioq') or BZ2-wrapped GM-QOI ('2zoq') texture blob to RGBA bytes."""
    if blob[:4] == b'2zoq':
        _, _, _ = struct.unpack_from('<HHI', blob, 4)
        raw = bz2.decompress(blob[12:])
        assert raw[:4] == b'fioq'
        w2, h2, _ = struct.unpack_from('<HHI', raw, 4)
        body = raw[12:]
    else:
        assert blob[:4] == b'fioq'
        w2, h2, _ = struct.unpack_from('<HHI', blob, 4)
        body = blob[12:]

    total = w2 * h2
    out = bytearray(total * 4)
    idx = [(0, 0, 0, 0)] * 64
    r, g, b, a = 0, 0, 0, 255
    si = 0
    di = 0
    sext = lambda v, bits: v - (1 << bits) if (v & (1 << (bits - 1))) else v

    while di < total:
        op = body[si]
        si += 1
        if op & 0x80:
            if not (op & 0x40):
                dr = sext((op >> 4) & 3, 2)
                dg = sext((op >> 2) & 3, 2)
                db = sext(op & 3, 2)
                r = (r + dr) & 255
                g = (g + dg) & 255
                b = (b + db) & 255
            elif not (op & 0x20):
                b1 = body[si]
                si += 1
                w = (op << 8) | b1
                dr = sext((w >> 8) & 0x1F, 5)
                dg = sext((w >> 4) & 0xF, 4)
                db = sext(w & 0xF, 4)
                r = (r + dr) & 255
                g = (g + dg) & 255
                b = (b + db) & 255
            elif not (op & 0x10):
                b1 = body[si]
                b2 = body[si + 1]
                si += 2
                w = (op << 16) | (b1 << 8) | b2
                dr = sext((w >> 15) & 0x1F, 5)
                dg = sext((w >> 10) & 0x1F, 5)
                db = sext((w >> 5) & 0x1F, 5)
                da = sext(w & 0x1F, 5)
                r = (r + dr) & 255
                g = (g + dg) & 255
                b = (b + db) & 255
                a = (a + da) & 255
            else:
                if op & 8:
                    r = body[si]
                    si += 1
                if op & 4:
                    g = body[si]
                    si += 1
                if op & 2:
                    b = body[si]
                    si += 1
                if op & 1:
                    a = body[si]
                    si += 1
            hsh = (r ^ g ^ b ^ a) & 63
            idx[hsh] = (r, g, b, a)
            out[di * 4:(di + 1) * 4] = bytes((r, g, b, a))
            di += 1
        elif not (op & 0x40):
            r, g, b, a = idx[op]
            out[di * 4:(di + 1) * 4] = bytes((r, g, b, a))
            di += 1
        else:
            if op & 0x20:
                b1 = body[si]
                si += 1
                cnt = (((op & 0x1F) << 8) | b1) + 33
            else:
                cnt = (op & 0x1F) + 1
            px = bytes((r, g, b, a))
            end = min(di + cnt, total)
            out[di * 4:end * 4] = px * (end - di)
            di = end
    return w2, h2, bytes(out), si, len(body)
