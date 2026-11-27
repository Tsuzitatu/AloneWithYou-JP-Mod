# -*- coding: utf-8 -*-
"""
Alone With You 日本語化差分パッチ適用スクリプト (Python 3 標準ライブラリのみ)
- バニラ data.win を自動検出・SHA-256検証し、未バックアップ時のみ data.win.pre-jp-bak を作成
- 同梱の jp_mod.awypatch を適用し、日本語化済み data.win を生成して SHA-256 を検証
"""
import hashlib
import os
import shutil
import struct
import sys
import zlib

DEFAULT_DIRS = [
    r'C:\Program Files\Epic Games\AloneWithYou',
    r'C:\Program Files (x86)\Epic Games\AloneWithYou',
    r'C:\Program Files (x86)\Steam\steamapps\common\Alone With You',
    r'C:\Program Files (x86)\Steam\steamapps\common\AloneWithYou',
]


def sha256_bytes(b: bytes) -> bytes:
    return hashlib.sha256(b).digest()


def read_patch(patch_path: str):
    with open(patch_path, 'rb') as f:
        raw = f.read()
    magic = raw[:8]
    if magic != b'AWYPATCH':
        raise ValueError(f'Invalid patch header: {magic!r}')
    ver, van_len, mod_len, c_ops_len, c_lit_len = struct.unpack_from('<IQQII', raw, 8)
    van_sha = raw[36:68]
    mod_sha = raw[68:100]
    p = 100
    ops_raw = zlib.decompress(raw[p:p + c_ops_len])
    lit_raw = zlib.decompress(raw[p + c_ops_len:p + c_ops_len + c_lit_len])
    return ver, van_len, mod_len, van_sha, mod_sha, ops_raw, lit_raw


def find_game_dir(cli_arg=None):
    if cli_arg:
        cli_arg = cli_arg.strip('"').strip("'")
        if os.path.isfile(cli_arg) and os.path.basename(cli_arg).lower() == 'data.win':
            return os.path.dirname(cli_arg)
        if os.path.isfile(os.path.join(cli_arg, 'data.win')):
            return cli_arg
    for d in DEFAULT_DIRS:
        if os.path.isfile(os.path.join(d, 'data.win')):
            return d
    return None


def find_patch_file(cli_patch=None):
    if cli_patch and os.path.isfile(cli_patch):
        return cli_patch
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(here, 'jp_mod.awypatch'),
        os.path.join(os.path.dirname(here), 'jp_mod.awypatch'),
        os.path.join(os.path.dirname(here), 'dist', 'jp_mod.awypatch'),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


def apply_patch(game_dir: str, patch_path: str):
    target = os.path.join(game_dir, 'data.win')
    bak = os.path.join(game_dir, 'data.win.pre-jp-bak')
    _, van_len, mod_len, van_sha, mod_sha, ops_raw, lit_raw = read_patch(patch_path)

    with open(target, 'rb') as f:
        cur_bytes = f.read()
    cur_sha = sha256_bytes(cur_bytes)
    if cur_sha == van_sha:
        src_bytes = cur_bytes
        if not os.path.exists(bak):
            shutil.copy2(target, bak)
            print(f'[OK] バニラをバックアップしました: {bak}')
    elif cur_sha == mod_sha:
        print('[INFO] すでに最新の日本語化済み data.win が適用されています。')
        return True
    elif os.path.isfile(bak):
        with open(bak, 'rb') as f:
            bak_bytes = f.read()
        if sha256_bytes(bak_bytes) == van_sha:
            src_bytes = bak_bytes
            print(f'[INFO] 既存のバックアップから日本語化を再生成します: {bak}')
        else:
            raise RuntimeError('data.win も data.win.pre-jp-bak も対象バニラの SHA-256 と一致しません。')
    else:
        raise RuntimeError(
            f'data.win の SHA-256 が対象バニラ ({van_sha.hex()[:12]}...) と一致せず、'
            f'data.win.pre-jp-bak も見つかりません。'
        )

    assert len(src_bytes) == van_len
    out = bytearray()
    op_pos = 0
    lit_pos = 0
    while op_pos < len(ops_raw):
        kind = ops_raw[op_pos]
        op_pos += 1
        if kind == 1:
            off, ln = struct.unpack_from('<QQ', ops_raw, op_pos)
            op_pos += 16
            out += src_bytes[off:off + ln]
        elif kind == 2:
            ln, = struct.unpack_from('<Q', ops_raw, op_pos)
            op_pos += 8
            out += lit_raw[lit_pos:lit_pos + ln]
            lit_pos += ln
        else:
            raise ValueError(f'Unknown op {kind}')

    if len(out) != mod_len or sha256_bytes(bytes(out)) != mod_sha:
        raise RuntimeError('パッチ適用後の検証 (SHA-256 / サイズ) に失敗しました。')

    tmp = target + '.jp-tmp'
    with open(tmp, 'wb') as f:
        f.write(out)
    os.replace(tmp, target)
    print(f'[OK] 日本語化 data.win を適用しました: {target} ({len(out):,} bytes)')
    print(f'[OK] SHA-256: {mod_sha.hex()}')
    return True


def main():
    cli_dir = sys.argv[1] if len(sys.argv) > 1 else None
    cli_patch = sys.argv[2] if len(sys.argv) > 2 else None
    patch_path = find_patch_file(cli_patch)
    if not patch_path:
        print('jp_mod.awypatch が見つかりません。')
        print('Release版ZIPを使用するか、scripts/build_jp_mod.py でソースからビルドしてください。')
        sys.exit(1)
    gdir = find_game_dir(cli_dir)
    if not gdir:
        print('ゲームのインストールフォルダ (data.win があるフォルダ) が見つかりませんでした。')
        print('使い方: python apply_jp_mod.py "C:\\Program Files\\Epic Games\\AloneWithYou"')
        sys.exit(1)
    apply_patch(gdir, patch_path)


if __name__ == '__main__':
    main()
