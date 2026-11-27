# Scripts

- `apply_jp_mod.py`: Apply `jp_mod.awypatch` to vanilla `data.win` using Python 3 stdlib only (creates `data.win.pre-jp-bak`).
- `restore_vanilla.py`: Restore verified `data.win.pre-jp-bak` back to `data.win`.
- `build_jp_mod.py`: Build patched `data.win` directly from vanilla `data.win` + `translations/translations_wrapped.json` + Noto Sans JP (requires `Pillow`).
- `build_bytecode_patcher.py`: GML bytecode string-handling and box-width patcher.
- `wrap_and_audit.py`: Measure Noto Sans JP glyph widths, apply Japanese kinsoku line-breaking, and audit worst-case concatenated widths.
- `verify_final_mod.py`: Structural, bytecode, QOI texture decode, glyph non-overlap, and string verifier.
- `qoi_codec.py`: Exact GameMaker QOI / QOI+BZ2 decoder (`dec_exe_exact`).
- `create_patch.py`: Generate zero-vanilla-leakage `jp_mod.awypatch` and Release ZIP.
