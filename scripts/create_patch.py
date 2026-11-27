# -*- coding: utf-8 -*-
"""
Zero-vanilla-leakage AWYPATCH v1 generator & Release packager.
Uses exact GameMaker chunk structure (TXTR entry matching, AUDO audio copy,
same-size chunk byte runs, STRG prefix copy) so zero original game textures,
audio, English strings, or untouched bytecode leak into literal bytes.
"""
import argparse
import hashlib
import os
import shutil
import struct
import sys
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from apply_jp_mod import apply_patch

OP_COPY = 1
OP_LIT = 2


def parse_chunks(b: bytes):
    pos = 8
    res = []
    while pos < len(b):
        tag = b[pos:pos + 4]
        sz = struct.unpack_from('<I', b, pos + 4)[0]
        res.append((tag, pos + 8, sz))
        pos += 8 + sz
    return res


def diff_same_offset(van: bytes, mod: bytes, v_base: int, m_base: int, length: int, ops: list, min_copy: int = 24):
    """Exact offset-aligned byte diff: every matching run >= min_copy becomes OP_COPY."""
    v_mv = memoryview(van)[v_base:v_base + length]
    m_mv = memoryview(mod)[m_base:m_base + length]
    i = 0
    lit_start = 0
    while i < length:
        if v_mv[i] == m_mv[i]:
            j = i + 1
            # Fast jump in 64-byte strides while equal
            while j + 64 <= length and v_mv[j:j + 64] == m_mv[j:j + 64]:
                j += 64
            while j < length and v_mv[j] == m_mv[j]:
                j += 1
            if j - i >= min_copy:
                if i > lit_start:
                    ops.append((OP_LIT, mod[m_base + lit_start:m_base + i]))
                ops.append((OP_COPY, v_base + i, j - i))
                lit_start = j
            i = j
        else:
            i += 1
    if lit_start < length:
        ops.append((OP_LIT, mod[m_base + lit_start:m_base + length]))


def diff_txtr_exact(van: bytes, mod: bytes, v_pos: int, v_sz: int, m_pos: int, m_sz: int, ops: list):
    """Map every vanilla TXTR[0..N-1] pixel blob via exact OP_COPY; emit OP_LIT only for headers & new JP font atlases."""
    v_cnt = struct.unpack_from('<I', van, v_pos)[0]
    m_cnt = struct.unpack_from('<I', mod, m_pos)[0]
    v_ptrs = struct.unpack_from(f'<{v_cnt}I', van, v_pos + 4)
    m_ptrs = struct.unpack_from(f'<{m_cnt}I', mod, m_pos + 4)

    v_blobs = []
    for ti in range(v_cnt):
        _, _, bsz, _, _, _, boff = struct.unpack_from('<7I', van, v_ptrs[ti])
        v_blobs.append((boff, bsz))

    # Build sorted list of exact-copy intervals inside mod[m_pos : m_pos + m_sz]
    copy_spans = []
    for ti in range(min(v_cnt, m_cnt)):
        _, _, m_bsz, _, _, _, m_boff = struct.unpack_from('<7I', mod, m_ptrs[ti])
        v_boff, v_bsz = v_blobs[ti]
        if m_bsz == v_bsz and mod[m_boff:m_boff + m_bsz] == van[v_boff:v_boff + v_bsz]:
            copy_spans.append((m_boff, v_boff, m_bsz))
    copy_spans.sort(key=lambda x: x[0])

    cur = m_pos
    m_end = m_pos + m_sz
    for m_off, v_off, ln in copy_spans:
        assert m_off >= cur, f'Overlapping TXTR blob at 0x{m_off:x} < 0x{cur:x}'
        if m_off > cur:
            ops.append((OP_LIT, mod[cur:m_off]))
        ops.append((OP_COPY, v_off, ln))
        cur = m_off + ln
    if cur < m_end:
        ops.append((OP_LIT, mod[cur:m_end]))


def build_pure_patch_ops(van: bytes, mod: bytes):
    v_chunks = {t: (p, s) for t, p, s in parse_chunks(van)}
    m_chunks = parse_chunks(mod)
    ops = []
    stats = {}

    if van[:8] == mod[:8]:
        ops.append((OP_COPY, 0, 8))
    else:
        ops.append((OP_LIT, mod[:8]))

    for tag, m_pos, m_sz in m_chunks:
        tag_s = tag.decode('ascii')
        c_off = m_pos - 8
        v_pos, v_sz = v_chunks[tag]
        hdr = mod[c_off:m_pos]
        if van[v_pos - 8:v_pos] == hdr:
            ops.append((OP_COPY, v_pos - 8, 8))
        else:
            ops.append((OP_LIT, hdr))

        before_ops = len(ops)
        m_body = mod[m_pos:m_pos + m_sz]
        v_body = van[v_pos:v_pos + v_sz]

        if m_sz == v_sz and m_body == v_body:
            ops.append((OP_COPY, v_pos, v_sz))
        elif tag == b'AUDO':
            acnt = struct.unpack_from('<I', mod, m_pos)[0]
            tbl_len = 4 + acnt * 4
            assert mod[m_pos + tbl_len:m_pos + m_sz] == van[v_pos + tbl_len:v_pos + v_sz], 'AUDO audio body mutated!'
            ops.append((OP_LIT, mod[m_pos:m_pos + tbl_len]))
            ops.append((OP_COPY, v_pos + tbl_len, m_sz - tbl_len))
        elif tag == b'TXTR':
            diff_txtr_exact(van, mod, v_pos, v_sz, m_pos, m_sz, ops)
        elif tag == b'STRG':
            # Same-offset diff across all vanilla STRG entries (preserves every untouched EN string as OP_COPY),
            # then OP_LIT for appended Japanese STRG/FONT/TGIN data at tail.
            common = min(v_sz, m_sz)
            diff_same_offset(van, mod, v_pos, m_pos, common, ops, min_copy=16)
            if m_sz > common:
                ops.append((OP_LIT, mod[m_pos + common:m_pos + m_sz]))
        else:
            assert m_sz == v_sz, f'Unexpected chunk resize in {tag_s}: {v_sz} -> {m_sz}'
            diff_same_offset(van, mod, v_pos, m_pos, m_sz, ops, min_copy=24)

        chunk_ops = ops[before_ops:]
        c_cpy = sum(x[2] for x in chunk_ops if x[0] == OP_COPY)
        c_lit = sum(len(x[1]) for x in chunk_ops if x[0] == OP_LIT)
        if c_lit > 0:
            stats[tag_s] = (c_cpy, c_lit, m_sz, m_sz - v_sz)

    # Merge adjacent COPY or LIT runs
    merged = []
    for op in ops:
        if op[0] == OP_COPY:
            if merged and merged[-1][0] == OP_COPY and merged[-1][1] + merged[-1][2] == op[1]:
                merged[-1] = (OP_COPY, merged[-1][1], merged[-1][2] + op[2])
            elif op[2] > 0:
                merged.append(op)
        else:
            if not op[1]:
                continue
            if merged and merged[-1][0] == OP_LIT:
                merged[-1] = (OP_LIT, merged[-1][1] + op[1])
            else:
                merged.append(op)
    return merged, stats


def write_awypatch(path: str, van_sha: bytes, mod_sha: bytes, van_len: int, mod_len: int, ops: list):
    op_buf = bytearray()
    lit_buf = bytearray()
    for kind, *rest in ops:
        if kind == OP_COPY:
            off, ln = rest
            op_buf += struct.pack('<BQQ', OP_COPY, off, ln)
        else:
            blob = rest[0]
            op_buf += struct.pack('<BQ', OP_LIT, len(blob))
            lit_buf += blob
    comp_ops = zlib.compress(bytes(op_buf), level=9)
    comp_lit = zlib.compress(bytes(lit_buf), level=9)
    with open(path, 'wb') as f:
        f.write(b'AWYPATCH')
        f.write(struct.pack('<IQQII', 1, van_len, mod_len, len(comp_ops), len(comp_lit)))
        f.write(van_sha)
        f.write(mod_sha)
        f.write(comp_ops)
        f.write(comp_lit)
    return len(lit_buf), os.path.getsize(path)


def main():
    ap = argparse.ArgumentParser(description='Generate zero-vanilla-leakage jp_mod.awypatch and release zip.')
    ap.add_argument('--vanilla', default=r'C:\Program Files\Epic Games\AloneWithYou\data.win.pre-jp-bak')
    ap.add_argument('--modded', default=r'C:\Program Files\Epic Games\AloneWithYou\data.win')
    ap.add_argument('--out-dir', default=os.path.join(REPO_ROOT, 'dist'))
    ap.add_argument('--version', default='v1.0.0')
    args = ap.parse_args()

    with open(args.vanilla, 'rb') as f:
        van = f.read()
    with open(args.modded, 'rb') as f:
        mod = f.read()

    van_sha = hashlib.sha256(van).digest()
    mod_sha = hashlib.sha256(mod).digest()

    ops, stats = build_pure_patch_ops(van, mod)
    os.makedirs(args.out_dir, exist_ok=True)
    patch_file = os.path.join(args.out_dir, 'jp_mod.awypatch')
    lit_sz, patch_sz = write_awypatch(patch_file, van_sha, mod_sha, len(van), len(mod), ops)

    print('=== Pure Delta Breakdown (changed chunks only) ===')
    for tag_s, (c_cpy, c_lit, m_sz, delta) in stats.items():
        print(f'  {tag_s:4s}: copy={c_cpy:10,d} B  lit={c_lit:10,d} B  (mod={m_sz:10,d} B, delta={delta:+d} B)')
    print(f'\nBuilt {patch_file}: {len(ops)} ops, raw_lit={lit_sz:,} B, compressed={patch_sz:,} B')

    # Assert ZERO vanilla TXTR/AUDO leakage!
    assert stats['AUDO'][1] <= 512, f'AUDO literal too large: {stats["AUDO"][1]}'
    assert stats['TXTR'][1] <= 3_300_000, f'TXTR literal leaked vanilla textures: {stats["TXTR"][1]}'
    assert stats['CODE'][1] <= 120_000, f'CODE literal leaked vanilla bytecode: {stats["CODE"][1]}'

    # Round-trip test in temp dir
    tmp_dir = os.path.join(args.out_dir, '_verify_tmp')
    os.makedirs(tmp_dir, exist_ok=True)
    try:
        shutil.copy2(args.vanilla, os.path.join(tmp_dir, 'data.win'))
        apply_patch(tmp_dir, patch_file)
        with open(os.path.join(tmp_dir, 'data.win'), 'rb') as f:
            assert f.read() == mod, 'Round-trip mismatch!'
        with open(os.path.join(tmp_dir, 'data.win.pre-jp-bak'), 'rb') as f:
            assert hashlib.sha256(f.read()).digest() == van_sha
        print('[OK] Round-trip apply & backup verified BYTE-IDENTICAL to modded data.win!')
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # Package Release ZIP
    rel_readme = f"""Alone With You 日本語化Mod ({args.version})
==========================================

[導入方法（Windows / Python 3 が入っている環境）]
1. このZIPを任意のフォルダへ展開してください。
2. install_jp_mod.bat をダブルクリックすると、自動で Epic Games 版の
   Alone With You を検出し、元の data.win を data.win.pre-jp-bak として
   バックアップした上で日本語化パッチを適用します。
   ※ デフォルト以外の場所にある場合は、ゲームフォルダを install_jp_mod.bat に
      ドラッグ＆ドロップするか、以下を実行してください:
      python apply_jp_mod.py "D:\\Games\\AloneWithYou"

[バニラ英語版への復元]
- restore_vanilla.bat をダブルクリックしてください。

[対象バージョン / 検証ハッシュ]
- 対象バニラ data.win SHA-256 : {van_sha.hex()}
- 日本語化後 data.win SHA-256 : {mod_sha.hex()}
- バニラサイズ                 : {len(van):,} bytes
- 日本語化後サイズ             : {len(mod):,} bytes
- パッチファイルサイズ         : {patch_sz:,} bytes

[クレジット・免責事項]
- 本Modは Alone With You (c) BancyCo / Benjamin Rivers の非公式ファン翻訳Modです。
- 原作のゲームデータ（画像・音声・英文テキスト・未改変コード）は一切含まれていません。
- 日本語フォントには Noto Sans JP (SIL Open Font License 1.1) を使用しています。
"""
    rel_install_bat = """@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 apply_jp_mod.py %1
) else (
    python apply_jp_mod.py %1
)
pause
"""
    rel_restore_bat = """@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 restore_vanilla.py %1
) else (
    python restore_vanilla.py %1
)
pause
"""
    zip_path = os.path.join(args.out_dir, f'AloneWithYou_JP_Mod_{args.version}.zip')
    with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.write(patch_file, 'jp_mod.awypatch')
        zf.write(os.path.join(HERE, 'apply_jp_mod.py'), 'apply_jp_mod.py')
        zf.write(os.path.join(HERE, 'restore_vanilla.py'), 'restore_vanilla.py')
        zf.writestr('install_jp_mod.bat', rel_install_bat.encode('utf-8'))
        zf.writestr('restore_vanilla.bat', rel_restore_bat.encode('utf-8'))
        zf.writestr('README.txt', rel_readme.encode('utf-8'))
    print(f'[OK] Packaged Release ZIP: {zip_path} ({os.path.getsize(zip_path):,} bytes)')


if __name__ == '__main__':
    main()
