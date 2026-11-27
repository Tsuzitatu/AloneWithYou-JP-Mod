# -*- coding: utf-8 -*-
"""
Alone With You 日本語化解除・バニラ復元スクリプト
data.win.pre-jp-bak を data.win に復元します。
"""
import hashlib
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from apply_jp_mod import find_game_dir, find_patch_file, read_patch

EXPECTED_VANILLA_SHA256 = '86b9cf50882634fe03b6675892e1bf5d36611875ca306e43681272d601353769'


def main():
    cli = sys.argv[1] if len(sys.argv) > 1 else None
    gdir = find_game_dir(cli)
    if not gdir:
        print('ゲームフォルダが見つかりませんでした。引数にパスを指定してください。')
        sys.exit(1)
    target = os.path.join(gdir, 'data.win')
    bak = os.path.join(gdir, 'data.win.pre-jp-bak')
    if not os.path.isfile(bak):
        print(f'バックアップが見つかりません: {bak}')
        sys.exit(1)
    with open(bak, 'rb') as f:
        b = f.read()

    patch_path = find_patch_file()
    if patch_path:
        _, van_len, _, van_sha, _, _, _ = read_patch(patch_path)
        exp_hex = van_sha.hex()
    else:
        van_len = None
        exp_hex = EXPECTED_VANILLA_SHA256

    got_hex = hashlib.sha256(b).hexdigest()
    if got_hex != exp_hex or (van_len is not None and len(b) != van_len):
        print(f'バックアップの SHA-256 ({got_hex[:12]}...) が想定バニラ ({exp_hex[:12]}...) と一致しません。中止しました。')
        sys.exit(1)

    shutil.copy2(bak, target)
    print(f'[OK] バニラ data.win を復元しました: {target}')


if __name__ == '__main__':
    main()
