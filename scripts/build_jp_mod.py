# -*- coding: utf-8 -*-
"""
Full Japanese localization mod builder for Alone With You (GMS2 data.win).
Reads untouched vanilla backup data.win.pre-jp-bak + translations_wrapped.json,
applies bytecode patches & collision remaps, injects 6 Noto Sans JP fonts onto
lossless GM-QOI 2048x2048 TXTR pages, updates STRG/UILR/TPAG/TGIN/TXTR/AUDO/FORM,
and writes patched data.win (with automatic vanilla backup).
"""
import bz2
import json
import os
import re
import shutil
import struct
import sys
from collections import Counter
from PIL import Image, ImageDraw, ImageFont

import argparse
import hashlib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from build_bytecode_patcher import parse_chunks, apply_bytecode_patches, verify_patched_bytecode

EXPECTED_VANILLA_SHA256 = '86b9cf50882634fe03b6675892e1bf5d36611875ca306e43681272d601353769'
DEFAULT_GAME_DIR = r'C:\Program Files\Epic Games\AloneWithYou'
WRAPPED_JSON = os.path.join(REPO_ROOT, 'translations', 'translations_wrapped.json')
FONT_NOTO = r'C:\Windows\Fonts\NotoSansJP-VF.ttf'

# (font_idx, name, font_path, ttc_idx, wght, px_size, cell_h, baseline_y)
FONT_SPECS = [
    (5,  'font_credits',   FONT_NOTO, 0, 500, 36, 55, 41),
    (8,  'font_dayTitle',  FONT_NOTO, 0, 700, 54, 77, 58),
    (12, 'font_diag_bold', FONT_NOTO, 0, 750, 32, 48, 36),
    (15, 'font_diag',      FONT_NOTO, 0, 500, 32, 47, 35),
    (18, 'font_menus',     FONT_NOTO, 0, 700, 32, 46, 35),
    (21, 'font_titles',    FONT_NOTO, 0, 600, 26, 37, 28),
]

# Exact verified UILR TextItem value offsets (vanilla sp+4 -> expected sidx)
UILR_TEXT_OFFSETS = {
    0x490d0c: 16176,  # Start Game
    0x490eb8: 6653,   # Continue
    0x491064: 13030,  # Start Over
    0x491210: 6585,   # Options -> remap to 11138
    0x4913bc: 21954,  # Quit Game
    0x491780: 6668,   # Yes, start over
    0x49192c: 6670,   # No, go back
    0x491ac4: 6593,   # Panel_StartOverConfirm warning (\n)
    0x491e44: 21965,  # Yes, quit game
    0x491ff0: 6670,   # No, go back
    0x492188: 6593,   # Panel_QuitToDesktopConfirm warning (\n)
    0x492b00: 21982,  # // PAUSE //
    0x492c6c: 11148,  # Resume
    0x492e18: 6585,   # Options -> remap to 11138
    0x492fc4: 21954,  # Quit Game
    0x49353c: 6601,   # // OPTIONS //
    0x4936a8: 21994,  # Music volume:
    0x493c8c: 22002,  # SFX volume:
    0x494270: 22005,  # Display mode:
    0x494854: 22007,  # Window preset:
    0x494e38: 22009,  # Force Input:
    0x49541c: 22011,  # Vibration:
    0x4959e8: 6599,   # Done
}

UILR_WARN_TEXT = '前回のセーブ以降の進行状況は\n失われます。本当に終了しますか？'

MOD_RANGES = [
    (0x4e4114, 0x4e44d8), (0x553ec8, 0x554634), (0x5ce20c, 0x5ce30c),
    (0x627c20, 0x627ecc), (0x64eaa0, 0x64f49c), (0x651664, 0x651684),
    (0x652138, 0x6524c8), (0x65452c, 0x654dd4), (0x66e294, 0x66e670),
    (0x677ab8, 0x677ad8), (0x681064, 0x6816e4), (0x6824f0, 0x6834fc),
    (0x6a177c, 0x6a2094), (0x6a22e4, 0x6a2f88), (0x6a323c, 0x6a3da8),
    (0x6a40ec, 0x6a4cd8), (0x6a71e8, 0x6a868c), (0x6a89a0, 0x6a94d8),
    (0x6a9998, 0x6aa0e4),
]


def enc_gm_qoi(im: Image.Image) -> bytes:
    w, h = im.size
    raw = im.tobytes('raw', 'RGBA')
    out = bytearray()
    idx = [(0, 0, 0, 0)] * 64
    # AloneWithYou.exe sub_14019E4C0 initializes prev = 0xFF000000 (RGBA 0,0,0,255)
    r = g = b = 0
    a = 255
    n = len(raw)
    i = 0
    run = 0

    def flush_run(run_len: int):
        while run_len > 0:
            if run_len >= 33:
                chunk = min(run_len, 8224)
                val = chunk - 33
                out.append(0x60 | ((val >> 8) & 0x1F))
                out.append(val & 0xFF)
                run_len -= chunk
            else:
                out.append(0x40 | (run_len - 1))
                run_len = 0

    while i < n:
        pr, pg, pb, pa = raw[i], raw[i + 1], raw[i + 2], raw[i + 3]
        i += 4
        if pr == r and pg == g and pb == b and pa == a:
            run += 1
            if run == 8224:
                flush_run(run)
                run = 0
            continue
        if run > 0:
            flush_run(run)
            run = 0
        hsh = (pr ^ pg ^ pb ^ pa) & 63
        if idx[hsh] == (pr, pg, pb, pa):
            out.append(hsh)
        else:
            mask = (8 if pr != r else 0) | (4 if pg != g else 0) | (2 if pb != b else 0) | (1 if pa != a else 0)
            out.append(0xF0 | mask)
            if mask & 8:
                out.append(pr)
            if mask & 4:
                out.append(pg)
            if mask & 2:
                out.append(pb)
            if mask & 1:
                out.append(pa)
            idx[hsh] = (pr, pg, pb, pa)
        r, g, b, a = pr, pg, pb, pa
    if run > 0:
        flush_run(run)

    body = bytes(out)
    fioq = b'fioq' + struct.pack('<HHI', w, h, len(body)) + body
    comp = bz2.compress(fioq)
    return b'2zoq' + struct.pack('<HHI', w, h, len(fioq)) + comp


def dec_gm_qoi_exact(blob: bytes) -> bytes:
    magic, w, h, qlen = struct.unpack_from('<4sHHI', blob, 0)
    assert magic == b'2zoq'
    qoi = bz2.decompress(blob[12:])
    assert len(qoi) == qlen
    qmagic, qw, qh, plen = struct.unpack_from('<4sHHI', qoi, 0)
    assert qmagic == b'fioq' and qw == w and qh == h and plen == qlen - 12
    out = bytearray(w * h * 4)
    idx = [(0, 0, 0, 0)] * 64
    r = g = b = 0
    a = 255
    pos = 12
    op = 0
    end = len(qoi)
    n = w * h * 4
    while pos < end:
        b1 = qoi[pos]
        pos += 1
        if (b1 & 0x80) == 0:
            if (b1 & 0x40) == 0:
                r, g, b, a = idx[b1 & 0x3F]
            elif (b1 & 0x20) == 0:
                run = (b1 & 0x1F) + 1
                out[op:op + 4 * run] = bytes((r, g, b, a)) * run
                op += 4 * run
                continue
            else:
                b2 = qoi[pos]
                pos += 1
                run = (((b1 & 0x1F) << 8) | b2) + 33
                out[op:op + 4 * run] = bytes((r, g, b, a)) * run
                op += 4 * run
                continue
        elif b1 >= 0xF0:
            if b1 & 8:
                r = qoi[pos]
                pos += 1
            if b1 & 4:
                g = qoi[pos]
                pos += 1
            if b1 & 2:
                b = qoi[pos]
                pos += 1
            if b1 & 1:
                a = qoi[pos]
                pos += 1
        else:
            raise ValueError(f'Unexpected tag {b1:#x}')
        idx[(r ^ g ^ b ^ a) & 63] = (r, g, b, a)
        out[op:op + 4] = bytes((r, g, b, a))
        op += 4
    assert pos == end and op == n
    return bytes(out)


def build_font_atlas_2048(font_path: str, ttc_idx: int, wght: int | None, px_size: int, cell_h: int, baseline_y: int,
                          prioritized_cps: list[int], required_cps: set[int]) -> tuple[Image.Image, list[tuple]]:
    ft = ImageFont.truetype(font_path, px_size, index=ttc_idx)
    if wght is not None:
        ft.set_variation_by_axes([wght])
    atlas = Image.new('RGBA', (2048, 2048), (255, 255, 255, 0))
    margin = 2
    cx, cy = margin, margin
    glyphs = []  # (cp, x, y, w, h, shift, off)
    pad = 16
    tmp = Image.new('L', (cell_h * 2 + pad * 2, cell_h + pad * 2), 0)
    tdraw = ImageDraw.Draw(tmp)

    packed_set = set()
    for cp in prioritized_cps:
        if cp in packed_set:
            continue
        ch = chr(cp)
        adv = max(1, round(ft.getlength(ch)))
        if ch.isspace():
            gw, off = max(1, adv), 0
            x0c = None
        else:
            tdraw.rectangle((0, 0, tmp.width, tmp.height), fill=0)
            tdraw.text((pad, baseline_y), ch, fill=255, font=ft, anchor='ls')
            bbox = tmp.getbbox()
            if bbox is None:
                gw, off = max(1, adv), 0
                x0c = None
            else:
                x0, y0, x1, y1 = bbox
                assert y0 >= 0 and y1 <= cell_h, f'Clipped glyph cp={cp} ({ch!r}) {y0}..{y1} vs {cell_h}'
                x0c = max(0, x0)
                x1c = min(tmp.width, x1)
                gw = max(1, x1c - x0c)
                off = x0c - pad

        if cx + gw + margin > 2048:
            cx = margin
            cy += cell_h + margin
        if cy + cell_h + margin > 2048:
            # Capacity reached on this 2048x2048 page
            break

        if x0c is not None:
            alpha_crop = tmp.crop((x0c, 0, x0c + gw, cell_h))
            white_patch = Image.new('RGBA', (gw, cell_h), (255, 255, 255, 0))
            white_patch.putalpha(alpha_crop)
            atlas.paste(white_patch, (cx, cy))

        glyphs.append((cp, cx, cy, gw, cell_h, adv, off))
        packed_set.add(cp)
        cx += gw + margin

    missing_req = required_cps - packed_set
    if missing_req:
        raise RuntimeError(f'Font {os.path.basename(font_path)} px={px_size} missed {len(missing_req)} required glyphs: {[chr(c) for c in sorted(missing_req)[:20]]}')

    # GameMaker FONT glyph list MUST be sorted by codepoint ascending for binary search!
    glyphs.sort(key=lambda g: g[0])
    return atlas, glyphs


def resolve_paths(argv=None):
    ap = argparse.ArgumentParser(description='Build Japanese data.win for Alone With You from source.')
    ap.add_argument('--game-dir', default=DEFAULT_GAME_DIR, help='Game install directory containing data.win')
    ap.add_argument('--vanilla', default=None, help='Explicit path to untouched vanilla data.win')
    ap.add_argument('--out', default=None, help='Explicit output path for patched data.win')
    ap.add_argument('--wrapped', default=WRAPPED_JSON, help='Path to translations_wrapped.json')
    ap.add_argument('--font', default=FONT_NOTO, help='Path to NotoSansJP-VF.ttf')
    args = ap.parse_args(argv)

    if args.vanilla:
        van_path = args.vanilla
    else:
        bak = os.path.join(args.game_dir, 'data.win.pre-jp-bak')
        cur = os.path.join(args.game_dir, 'data.win')
        if os.path.isfile(bak):
            van_path = bak
        elif os.path.isfile(cur):
            with open(cur, 'rb') as f:
                h = hashlib.sha256(f.read()).hexdigest()
            if h != EXPECTED_VANILLA_SHA256:
                raise RuntimeError(f'data.win SHA-256 ({h[:12]}...) != expected vanilla ({EXPECTED_VANILLA_SHA256[:12]}...) and no data.win.pre-jp-bak found.')
            shutil.copy2(cur, bak)
            print(f'[OK] Backed up vanilla data.win -> {bak}')
            van_path = bak
        else:
            raise FileNotFoundError(f'Could not find data.win in {args.game_dir}')
    out_path = args.out or os.path.join(args.game_dir, 'data.win')
    return van_path, out_path, args.wrapped, args.font


def main(argv=None):
    van_path, out_path, wrapped_path, font_path = resolve_paths(argv)
    if font_path != FONT_NOTO:
        for i in range(len(FONT_SPECS)):
            spec = list(FONT_SPECS[i])
            spec[2] = font_path
            FONT_SPECS[i] = tuple(spec)

    print(f'Loading vanilla ({van_path}) and wrapped translations ({wrapped_path})...')
    with open(van_path, 'rb') as f:
        orig = f.read()
    got_sha = hashlib.sha256(orig).hexdigest()
    if got_sha != EXPECTED_VANILLA_SHA256:
        raise RuntimeError(f'Vanilla SHA-256 mismatch: got {got_sha}, expected {EXPECTED_VANILLA_SHA256}')

    trans = {int(k): v for k, v in json.load(open(wrapped_path, 'r', encoding='utf-8')).items()}

    # 1. Compute prioritized codepoint list and per-font required sets
    char_freq = Counter()
    for v in trans.values():
        char_freq.update(v.replace('\\#', '#'))
    char_freq.update(UILR_WARN_TEXT.replace('\n', ''))

    all_used_cps = set(range(32, 127)) | {ord(c) for c in char_freq}

    def cp_priority(cp: int) -> tuple[int, int, int]:
        ch = chr(cp)
        if 32 <= cp < 127:
            return (0, cp, 0)
        if ch in 'DAY 第日目最終話プロローグエピローグ年月日・：！？「」『』（）、。…―':
            return (1, cp, 0)
        if 0x3040 <= cp <= 0x30FF or 0xFF01 <= cp <= 0xFF60 or 0x3000 <= cp <= 0x303F:
            return (2, cp, 0)
        return (3, -char_freq.get(ch, 0), cp)

    prioritized_cps = sorted(all_used_cps, key=cp_priority)

    # For FONT[8] (dayTitle 54x77, fits ~1013 glyphs), require DAY + digits + ASCII + all Kana + punct
    day_req = (
        set(range(32, 127))
        | {ord(c) for c in 'DAY 第日目最終話年月日・：！？「」（）、。…―'}
        | {ord(c) for c in trans.get(6519, '')}
        | {cp for cp in all_used_cps if 0x3040 <= cp <= 0x30FF or 0x3000 <= cp <= 0x303F or 0xFF01 <= cp <= 0xFF60}
    )

    # 2. Validate collision guards & apply CODE Push.s remaps on mutable full copy
    work = bytearray(orig)
    chunks_full = parse_chunks(work)

    # Assert collision-protected original slots exist as expected
    strg_d, strg_sz = chunks_full['STRG']
    txtr_d, txtr_sz = chunks_full['TXTR']
    audo_d, audo_sz = chunks_full['AUDO']
    strg_hdr = strg_d - 8
    txtr_hdr = txtr_d - 8
    audo_hdr = audo_d - 8
    assert strg_hdr < txtr_hdr < audo_hdr
    assert audo_d + audo_sz == len(orig)

    strg_cnt = struct.unpack_from('<I', orig, strg_d)[0]
    strg_ptrs = struct.unpack_from(f'<{strg_cnt}I', orig, strg_d + 4)

    def read_orig_str(sid: int) -> str:
        p = strg_ptrs[sid]
        ln = struct.unpack_from('<I', orig, p)[0]
        return orig[p + 4:p + 4 + ln].decode('utf-8', 'replace')

    assert read_orig_str(6566) == 'Back'
    assert read_orig_str(6585) == 'Options'
    assert read_orig_str(10655) == 'Switch'
    assert read_orig_str(2464) == 'she'
    assert read_orig_str(2468) == 'her'

    REMAP_PUSH_S = [
        (0x5189d0, 6566, 11137, 'scr_eng_general Back'),
        (0x518a70, 6585, 11138, 'scr_eng_general Options'),
        (0x6b671c, 6585, 11138, 'UILayerCC_inst_4CFED447_PreCreate Options'),
        (0x6b693c, 6585, 11138, 'UILayerCC_inst_33F450F_PreCreate Options'),
        (0x5376c8, 10655, 11139, 'scr_eng_triggers Switch'),
    ]
    for patch_off, old_si, new_si, desc in REMAP_PUSH_S:
        got = struct.unpack_from('<I', work, patch_off)[0]
        assert got == old_si, f'Mismatch at {hex(patch_off)} ({desc}): expected {old_si}, got {got}'
        struct.pack_into('<I', work, patch_off, new_si)
    print(f'Remapped {len(REMAP_PUSH_S)} collision Push.s operands -> 11137/11138/11139.')

    # 3. Apply bytecode string_hash_to_newline & length/copy patches
    print('Applying bytecode patches (apply_bytecode_patches)...')
    apply_bytecode_patches(work)
    v_res = verify_patched_bytecode(bytes(work), MOD_RANGES)
    assert v_res == (11529, 88209, 1116, 38109), f'Unexpected bytecode stats: {v_res}'
    print(f'Bytecode patch verified: {v_res}')

    # Confirm chunk boundaries up to TXTR didn't shift
    chunks_post = parse_chunks(work)
    assert chunks_post['STRG'] == (strg_d, strg_sz)
    assert chunks_post['TXTR'] == (txtr_d, txtr_sz)
    assert chunks_post['AUDO'] == (audo_d, audo_sz)

    prefix = bytearray(work[:txtr_hdr])
    extra = bytearray()
    base_ext = strg_d + strg_sz

    def append_ext(b: bytes, align: int = 4) -> int:
        pad = (-(base_ext + len(extra))) % align
        if pad:
            extra.extend(b'\x00' * pad)
        off = base_ext + len(extra)
        extra.extend(b)
        return off

    # 4. Append translated STRG strings to extended STRG area and update pointer table
    cstr_to_remap = {}
    written_strg = 0
    for sid, jp_txt in sorted(trans.items()):
        assert sid not in (6566, 6585, 10655, 2458, 3158, 3159, 3160, 2721), f'Forbidden key {sid}'
        if sid == 25 and jp_txt == '':
            continue
        jp_bytes = jp_txt.encode('utf-8')
        new_sp = append_ext(struct.pack('<I', len(jp_bytes)) + jp_bytes + b'\x00', align=4)
        old_sp = strg_ptrs[sid]
        struct.pack_into('<I', prefix, strg_d + 4 + sid * 4, new_sp)
        cstr_to_remap[old_sp + 4] = new_sp + 4
        written_strg += 1
    print(f'Appended {written_strg} translated STRG blobs at tail of STRG (base=0x{base_ext:x}).')

    # Dedicated UILR multi-line warning string (real \n instead of #)
    warn_bytes = UILR_WARN_TEXT.encode('utf-8')
    warn_sp = append_ext(struct.pack('<I', len(warn_bytes)) + warn_bytes + b'\x00', align=4)
    warn_cstr = warn_sp + 4

    # 5. Remap exact 23 UILR display string cstr pointers
    uilr_d, uilr_sz = chunks_post['UILR']
    # Build lookup of newly written cstrs by sidx
    new_cstr_for_sid = {}
    for sid in trans:
        if sid == 25 and trans[sid] == '':
            continue
        new_sp = struct.unpack_from('<I', prefix, strg_d + 4 + sid * 4)[0]
        new_cstr_for_sid[sid] = new_sp + 4

    uilr_updated = 0
    for off, expected_sid in sorted(UILR_TEXT_OFFSETS.items()):
        cur_val = struct.unpack_from('<I', prefix, off)[0]
        exp_orig = strg_ptrs[expected_sid] + 4
        assert cur_val == exp_orig, f'UILR 0x{off:x}: expected cstr 0x{exp_orig:x} (sidx={expected_sid}), got 0x{cur_val:x}'
        if expected_sid == 6593:
            target_cstr = warn_cstr
        elif expected_sid == 6585:
            target_cstr = new_cstr_for_sid[11138]
        else:
            target_cstr = new_cstr_for_sid[expected_sid]
        struct.pack_into('<I', prefix, off, target_cstr)
        uilr_updated += 1

    # Assert no accidental un-remapped UILR display pointers matching cstr_to_remap
    for off in range(uilr_d, uilr_d + uilr_sz - 3, 4):
        if off in UILR_TEXT_OFFSETS:
            continue
        val = struct.unpack_from('<I', prefix, off)[0]
        assert val not in cstr_to_remap, f'Unexpected leftover UILR ref at 0x{off:x} -> 0x{val:x}'
    print(f'Updated all {uilr_updated} UILR text pointers cleanly (6593 -> \\n version).')

    # 6. Render 6 font atlases onto dedicated 2048x2048 GM-QOI textures (TXTR[66..71])
    font_d, _ = chunks_post['FONT']
    font_cnt = struct.unpack_from('<I', orig, font_d)[0]
    font_ptrs = struct.unpack_from(f'<{font_cnt}I', orig, font_d + 4)

    new_tex_blobs = []  # list of (tex_id, blob, w5)
    orig_txtr_cnt = struct.unpack_from('<I', orig, txtr_d)[0]
    assert orig_txtr_cnt == 66

    # Check TGIN[1] ('default') texIds count (13 -> w5 starts at 13)
    tgin_d, _ = chunks_post['TGIN']
    tgin_ver, tgin_cnt = struct.unpack_from('<2I', orig, tgin_d)
    tgin_ptrs = struct.unpack_from(f'<{tgin_cnt}I', orig, tgin_d + 8)
    tp1 = tgin_ptrs[1]
    orig_tids_ptr = struct.unpack_from('<I', orig, tp1 + 16)[0]
    orig_tids_cnt = struct.unpack_from('<I', orig, orig_tids_ptr)[0]
    orig_tids = list(struct.unpack_from(f'<{orig_tids_cnt}I', orig, orig_tids_ptr + 4))
    assert orig_tids == list(range(1, 14)), f'Unexpected TGIN[1] texIds: {orig_tids}'

    for idx_f, (fi, fname, fpath, ttc_idx, wght, px, ch_h, base) in enumerate(FONT_SPECS):
        tex_id = orig_txtr_cnt + idx_f
        w5 = orig_tids_cnt + idx_f
        req_cps = day_req if fi == 8 else all_used_cps
        atlas, glyphs = build_font_atlas_2048(fpath, ttc_idx, wght, px, ch_h, base, prioritized_cps, req_cps)
        blob = enc_gm_qoi(atlas)
        dec = dec_gm_qoi_exact(blob)
        assert dec == atlas.tobytes('raw', 'RGBA'), f'Bit-exact GM-QOI mismatch on FONT[{fi}]'
        new_tex_blobs.append((tex_id, blob, w5))

        # Rebuild FONT[fi] struct in extra and update TPAG[fi] + FONT ptr
        fp = font_ptrs[fi]
        hdr = list(struct.unpack_from('<IIfiiHBBIIffiiiiI', orig, fp))
        tpag_p = hdr[9]
        struct.pack_into('<10HH', prefix, tpag_p, 0, 0, 2048, 2048, 0, 0, 2048, 2048, 2048, 2048, tex_id)

        hdr[5] = glyphs[0][0]   # rangeStart
        hdr[8] = glyphs[-1][0]  # rangeEnd
        hdr[16] = len(glyphs)   # gcnt

        new_font_off = append_ext(b'', align=16)
        header_bytes = struct.pack('<IIfiiHBBIIffiiiiI', *hdr)
        ptr_table_sz = 4 * len(glyphs)
        glyph_base = new_font_off + len(header_bytes) + ptr_table_sz
        ptrs_bytes = bytearray()
        glyph_blob = bytearray()
        for cp, gx, gy, gw, gh, shift, off in glyphs:
            ptrs_bytes.extend(struct.pack('<I', glyph_base + len(glyph_blob)))
            glyph_blob.extend(struct.pack('<5H2h2H', cp, gx, gy, gw, gh, shift, off, 0, 0))
        written = append_ext(header_bytes + bytes(ptrs_bytes) + bytes(glyph_blob), align=16)
        assert written == new_font_off
        struct.pack_into('<I', prefix, font_d + 4 + fi * 4, new_font_off)
        print(f'  FONT[{fi:2d}] {fname:15s}: {len(glyphs):4d} glyphs ({hdr[5]}..{hdr[8]}) -> TXTR[{tex_id}] w5={w5} ({len(blob)/1024:.1f} KB) @0x{new_font_off:x}')

    # 7. Update TGIN[1] ('default') texIds list: [1..13, 66..71]
    new_tids = orig_tids + [tid for tid, _, _ in new_tex_blobs]
    new_tids_off = append_ext(struct.pack('<I' + f'{len(new_tids)}I', len(new_tids), *new_tids), align=4)
    struct.pack_into('<I', prefix, tp1 + 16, new_tids_off)
    print(f'Updated TGIN[1] texIds ({len(orig_tids)} -> {len(new_tids)} entries) -> 0x{new_tids_off:x}')

    # Pad extended STRG chunk to 16 bytes
    pad_end = (-(base_ext + len(extra))) % 16
    if pad_end:
        extra.extend(b'\x00' * pad_end)
    new_txtr_hdr = base_ext + len(extra)
    new_strg_sz = new_txtr_hdr - strg_d
    struct.pack_into('<I', prefix, strg_hdr + 4, new_strg_sz)

    out = bytearray(prefix)
    out.extend(extra)
    assert len(out) == new_txtr_hdr and len(out) % 16 == 0

    # 8. Rebuild TXTR chunk (72 entries: 0..65 + 66..71)
    orig_txtr_ptrs = struct.unpack_from(f'<{orig_txtr_cnt}I', orig, txtr_d + 4)
    new_txtr_cnt = orig_txtr_cnt + len(new_tex_blobs)
    new_txtr_d = len(out) + 8
    hdrs_start = new_txtr_d + 4 + 4 * new_txtr_cnt
    blobs_start = (hdrs_start + 28 * new_txtr_cnt + 127) & ~127

    txtr_body = bytearray()
    txtr_body.extend(struct.pack('<I', new_txtr_cnt))
    txtr_body.extend(b'\x00' * (4 * new_txtr_cnt + 28 * new_txtr_cnt))
    while new_txtr_d + len(txtr_body) < blobs_start:
        txtr_body.append(0)

    hdrs_rel = 4 + 4 * new_txtr_cnt
    for ti in range(orig_txtr_cnt):
        u0, u1, bsz, tw, th, tg_idx, old_blob_off = struct.unpack_from('<7I', orig, orig_txtr_ptrs[ti])
        while (new_txtr_d + len(txtr_body)) % 128 != 0:
            txtr_body.append(0)
        new_blob_off = new_txtr_d + len(txtr_body)
        txtr_body.extend(orig[old_blob_off:old_blob_off + bsz])
        hp_rel = hdrs_rel + ti * 28
        struct.pack_into('<I', txtr_body, 4 + ti * 4, new_txtr_d + hp_rel)
        struct.pack_into('<7I', txtr_body, hp_rel, u0, u1, bsz, tw, th, tg_idx, new_blob_off)

    for tex_id, blob, w5 in new_tex_blobs:
        while (new_txtr_d + len(txtr_body)) % 128 != 0:
            txtr_body.append(0)
        blob_off = new_txtr_d + len(txtr_body)
        txtr_body.extend(blob)
        hp_rel = hdrs_rel + tex_id * 28
        struct.pack_into('<I', txtr_body, 4 + tex_id * 4, new_txtr_d + hp_rel)
        struct.pack_into('<7I', txtr_body, hp_rel, 0, 0, len(blob), 2048, 2048, w5, blob_off)

    while (new_txtr_d + len(txtr_body)) % 16 != 0:
        txtr_body.append(0)

    out.extend(b'TXTR')
    out.extend(struct.pack('<I', len(txtr_body)))
    out.extend(txtr_body)
    assert len(out) % 16 == 0

    # 9. Shift AUDO chunk (16B-aligned) and update every AUDO entry pointer
    new_audo_hdr = len(out)
    audo_delta = new_audo_hdr - audo_hdr
    audo_chunk = bytearray(orig[audo_hdr:audo_d + audo_sz])
    audo_cnt = struct.unpack_from('<I', audo_chunk, 8)[0]
    for ai in range(audo_cnt):
        old_ap = struct.unpack_from('<I', audo_chunk, 12 + ai * 4)[0]
        struct.pack_into('<I', audo_chunk, 12 + ai * 4, old_ap + audo_delta)
    out.extend(audo_chunk)

    # 10. Update FORM size
    struct.pack_into('<I', out, 4, len(out) - 8)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    tmp_out = out_path + '.jp-tmp'
    with open(tmp_out, 'wb') as f:
        f.write(out)
    os.replace(tmp_out, out_path)
    out_sha = hashlib.sha256(out).hexdigest()

    print(f'\nSUCCESS!')
    print(f'  Output:     {out_path} ({len(out):,} bytes)')
    print(f'  SHA-256:    {out_sha}')
    print(f'  AUDO delta: +{audo_delta:,} bytes')


if __name__ == '__main__':
    main()
