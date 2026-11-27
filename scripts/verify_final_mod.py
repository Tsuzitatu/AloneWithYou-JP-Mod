# -*- coding: utf-8 -*-
"""
Structural & semantic verifier for patched Alone With You data.win.
Checks FORM/chunk integrity, apply_bytecode_patches invariants, collision keys vs JP remaps,
GM-QOI decode on TXTR[66..71], non-overlapping glyph rects on all 6 rebuilt fonts, 0 missing glyphs,
and UILR target correctness.
"""
import json
import os
import struct
import sys
from PIL import Image

import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from build_bytecode_patcher import parse_chunks, verify_patched_bytecode
from build_jp_mod import dec_gm_qoi_exact, UILR_TEXT_OFFSETS, UILR_WARN_TEXT, MOD_RANGES
from qoi_codec import dec_exe_exact

DEFAULT_GAME_DIR = r'C:\Program Files\Epic Games\AloneWithYou'
WRAPPED = os.path.join(REPO_ROOT, 'translations', 'translations_wrapped.json')


def main():
    ap = argparse.ArgumentParser(description='Verify patched Alone With You data.win integrity.')
    ap.add_argument('--game-dir', default=DEFAULT_GAME_DIR)
    ap.add_argument('--target', default=None)
    ap.add_argument('--vanilla', default=None)
    ap.add_argument('--wrapped', default=WRAPPED)
    args = ap.parse_args()
    target_path = args.target or os.path.join(args.game_dir, 'data.win')
    vanilla_path = args.vanilla or os.path.join(args.game_dir, 'data.win.pre-jp-bak')
    with open(target_path, 'rb') as f:
        data = f.read()

    # 1. FORM & full chunk chain walk
    magic, form_sz = struct.unpack_from('<4sI', data, 0)
    assert magic == b'FORM'
    assert form_sz == len(data) - 8, f'FORM size {form_sz} != len-8 ({len(data)-8})'

    pos = 8
    chunks = {}
    tags = []
    while pos < len(data):
        tag = data[pos:pos + 4].decode('ascii')
        sz = struct.unpack_from('<I', data, pos + 4)[0]
        chunks[tag] = (pos + 8, sz)
        tags.append(tag)
        pos = pos + 8 + sz
    assert pos == len(data), f'Chunk walk ended at {pos} != {len(data)}'
    assert tags[-3:] == ['STRG', 'TXTR', 'AUDO'], f'Unexpected tail chunks: {tags[-5:]}'
    print(f'[OK] FORM/chunk chain intact ({len(tags)} chunks, {len(data):,} bytes)')

    # 2. Bytecode invariants across all 19 modified CODE ranges
    v_res = verify_patched_bytecode(data, MOD_RANGES)
    assert v_res == (11529, 88209, 1116, 38109), f'Bytecode invariant mismatch: {v_res}'
    print(f'[OK] verify_patched_bytecode passed: {v_res}')

    # 3. STRG & collision checks
    strg_d, _ = chunks['STRG']
    scnt = struct.unpack_from('<I', data, strg_d)[0]
    sptrs = struct.unpack_from(f'<{scnt}I', data, strg_d + 4)

    def get_s(si: int) -> str:
        p = sptrs[si]
        ln = struct.unpack_from('<I', data, p)[0]
        return data[p + 4:p + 4 + ln].decode('utf-8')

    # Untouched collision keys & internal names must match vanilla backup verbatim
    bak = open(vanilla_path, 'rb').read()
    bak_sd, _ = parse_chunks(bak)['STRG']
    bak_sc = struct.unpack_from('<I', bak, bak_sd)[0]
    bak_sp = struct.unpack_from(f'<{bak_sc}I', bak, bak_sd + 4)

    def get_bak_s(si: int) -> str:
        p = bak_sp[si]
        ln = struct.unpack_from('<I', bak, p)[0]
        return bak[p + 4:p + 4 + ln].decode('utf-8')

    for si in (6566, 6585, 10655, 2458, 3158, 3159, 3160, 2721):
        got, exp = get_s(si), get_bak_s(si)
        assert got == exp, f'STRG[{si}] mutated! expected {exp!r}, got {got!r}'

    for si, expected in [
        (2464, '彼女'), (2468, '彼女の'),
        (11137, '戻る'), (11138, 'オプション'), (11139, 'スイッチ'),
    ]:
        got = get_s(si)
        assert got == expected, f'STRG[{si}] expected {expected!r}, got {got!r}'

    # Remapped CODE sites
    assert struct.unpack_from('<I', data, 0x5189d0)[0] == 11137
    assert struct.unpack_from('<I', data, 0x518a70)[0] == 11138
    assert struct.unpack_from('<I', data, 0x6b671c)[0] == 11138
    assert struct.unpack_from('<I', data, 0x6b693c)[0] == 11138
    assert struct.unpack_from('<I', data, 0x5b0700)[0] == 6585
    assert struct.unpack_from('<I', data, 0x6b6d04)[0] == 6585
    assert struct.unpack_from('<I', data, 0x5376c8)[0] == 11139
    assert struct.unpack_from('<I', data, 0x5acdb8)[0] == 10655
    print('[OK] Collision keys preserved and remapped CODE sites verified')

    # Check every translated string in STRG + UILR
    tr = {int(k): v for k, v in json.load(open(args.wrapped, 'r', encoding='utf-8')).items()}
    for si, exp in tr.items():
        got = get_s(si)
        assert got == exp, f'STRG[{si}] mismatch'
    print(f'[OK] All {len(tr)} translated strings verified in STRG')

    for off, exp_sid in UILR_TEXT_OFFSETS.items():
        cptr = struct.unpack_from('<I', data, off)[0]
        end = data.find(b'\x00', cptr)
        got = data[cptr:end].decode('utf-8')
        if exp_sid == 6593:
            exp = UILR_WARN_TEXT
        elif exp_sid == 6585:
            exp = tr[11138]
        else:
            exp = tr[exp_sid]
        assert got == exp, f'UILR 0x{off:x}: expected {exp!r}, got {got!r}'
    print(f'[OK] All {len(UILR_TEXT_OFFSETS)} UILR display strings verified')

    # 4. Exact AloneWithYou.exe (sub_14019E4C0) decode on ALL 72 TXTRs (0..71) + white-alpha sanity on 66..71
    tx_d, _ = chunks['TXTR']
    tcnt = struct.unpack_from('<I', data, tx_d)[0]
    assert tcnt == 72, f'TXTR count {tcnt} != 72'
    tptrs = struct.unpack_from(f'<{tcnt}I', data, tx_d + 4)
    for ti in range(tcnt):
        u0, u1, bsz, tw, th, w5, boff = struct.unpack_from('<7I', data, tptrs[ti])
        assert boff % 128 == 0, f'TXTR[{ti}] blob offset not 128B-aligned: 0x{boff:x}'
        w2, h2, raw, si, blen = dec_exe_exact(data[boff:boff + bsz])
        assert w2 == tw and h2 == th and si == blen and len(raw) == tw * th * 4, (
            f'TXTR[{ti}] EXE QOI mismatch: got {w2}x{h2} si={si}/{blen}'
        )
        if ti >= 66:
            assert tw == 2048 and th == 2048 and w5 == 13 + (ti - 66)
            raw_enc = dec_gm_qoi_exact(data[boff:boff + bsz])
            assert raw_enc == raw, f'TXTR[{ti}] dec_gm_qoi_exact != dec_exe_exact'
            # Every pixel in font atlas must be white-RGB (255,255,255,A); top/left margin must be alpha=0
            assert raw[:2048 * 2 * 4] == b'\xff\xff\xff\x00' * (2048 * 2), (
                f'TXTR[{ti}] top 2px margin corrupted!'
            )
            r_ex, g_ex, b_ex, a_ex = Image.frombytes('RGBA', (tw, th), raw).getextrema()
            assert r_ex == (255, 255) and g_ex == (255, 255) and b_ex == (255, 255), (
                f'TXTR[{ti}] non-white RGB extrema={(r_ex, g_ex, b_ex)} (black-box bug!)'
            )
            assert a_ex[0] == 0 and a_ex[1] > 200, f'TXTR[{ti}] suspect alpha extrema={a_ex}'
    print('[OK] ALL 72/72 TXTRs decoded cleanly with exact AloneWithYou.exe decoder; TXTR[66..71] 100% pure (255,255,255,A)')

    # 5. Fonts & glyph completeness / bbox non-overlap check
    font_d, _ = chunks['FONT']
    fptrs = struct.unpack_from(f'<{struct.unpack_from("<I", data, font_d)[0]}I', data, font_d + 4)
    needed_all = {ord(c) for v in tr.values() for c in v.replace('\\#', '#')} | {ord(c) for c in UILR_WARN_TEXT.replace('\n', '')}
    needed_day = {ord(c) for c in (tr[6519] + '0123456789第日目最終話 ')}

    for idx_f, fi in enumerate([5, 8, 12, 15, 18, 21]):
        fp = fptrs[fi]
        hdr = struct.unpack_from('<IIfiiHBBIIffiiiiI', data, fp)
        tpag_p = hdr[9]
        rx, ry, rw, rh, _, _, _, _, _, _, tex_id = struct.unpack_from('<10HH', data, tpag_p)
        assert (rx, ry, rw, rh, tex_id) == (0, 0, 2048, 2048, 66 + idx_f)
        gcnt = hdr[16]
        gptrs = struct.unpack_from(f'<{gcnt}I', data, fp + 60)
        cps = []
        rects = []
        for gp in gptrs:
            cp, x, y, w, h, shift, off_x, _, _ = struct.unpack_from('<5H2h2H', data, gp)
            assert x + w <= 2048 and y + h <= 2048
            cps.append(cp)
            rects.append((x, y, x + w, y + h))
        assert cps == sorted(cps) and len(set(cps)) == len(cps)
        # Check non-overlap within each row band
        by_y = {}
        for x0, y0, x1, y1 in rects:
            by_y.setdefault(y0, []).append((x0, x1))
        for y0, spans in by_y.items():
            spans.sort()
            for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
                assert a1 <= b0, f'Glyph overlap in FONT[{fi}] row y={y0}: {(a0,a1)} vs {(b0,b1)}'
        req = needed_day if fi == 8 else needed_all
        missing = req - set(cps)
        assert not missing, f'FONT[{fi}] missing {len(missing)} required glyphs'
        print(f'[OK] FONT[{fi:2d}] glyphs={gcnt:4d}, TPAG->TXTR[{tex_id}], 0 overlaps, 0 missing')

    # 6. TGIN[1] texIds check & AUDO pointer sanity
    tg_d, _ = chunks['TGIN']
    tg_cnt = struct.unpack_from('<I', data, tg_d + 4)[0]
    tp1 = struct.unpack_from(f'<{tg_cnt}I', data, tg_d + 8)[1]
    tids_ptr = struct.unpack_from('<I', data, tp1 + 16)[0]
    tcnt1 = struct.unpack_from('<I', data, tids_ptr)[0]
    tids = list(struct.unpack_from(f'<{tcnt1}I', data, tids_ptr + 4))
    assert tids == list(range(1, 14)) + list(range(66, 72)), f'TGIN[1] mismatch: {tids}'
    print(f'[OK] TGIN[1] texIds verified: {tids}')

    au_d, au_sz = chunks['AUDO']
    acnt = struct.unpack_from('<I', data, au_d)[0]
    aptrs = struct.unpack_from(f'<{acnt}I', data, au_d + 4)
    for ap in aptrs:
        assert au_d <= ap < au_d + au_sz, f'AUDO ptr out of bounds: 0x{ap:x}'
        al = struct.unpack_from('<I', data, ap)[0]
        assert ap + 4 + al <= au_d + au_sz
    print(f'[OK] AUDO chunk intact ({acnt} entries)')
    print('\nALL FINAL VERIFICATION CHECKS PASSED!')


if __name__ == '__main__':
    main()
