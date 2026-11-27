import struct, os

BAK = r"C:\Program Files\Epic Games\AloneWithYou\data.win.pre-jp-bak"
OUT_TEST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_test_bc.win")

def parse_chunks(data):
    chunks = {}
    pos = 8
    while pos < len(data):
        tag = data[pos:pos+4].decode("ascii")
        sz = struct.unpack_from("<I", data, pos+4)[0]
        chunks[tag] = (pos+8, sz)
        pos += 8 + sz
    return chunks

def instr_size(data, cur):
    op = struct.unpack_from("<I", data, cur)[0]
    opc = (op >> 24) & 0xFF
    t1 = (op >> 16) & 0x0F
    if opc == 0xC0:
        if t1 == 0x0F:
            return 4
        if t1 in (0, 3):
            return 12
        return 8
    if opc in (0xC1, 0xC2, 0xC3, 0x45, 0xD9):
        return 8
    return 4

def scan_vari_and_func(data, chunks):
    voff, vsz = chunks["VARI"]
    vari_entries = []  # list of (entry_off, name_ptr, itype, varid, name, tail_low27)
    var_by_name = {}
    var_occ_sets = []  # list of dict {addr: flags} per vidx
    addr_to_var = {}

    vpos = voff + 12
    vidx = 0
    while vpos + 20 <= voff + vsz:
        n_ptr, itype, varid, occ, first_occ = struct.unpack_from("<IiIII", data, vpos)
        e = data.index(b"\x00", n_ptr)
        name = data[n_ptr:e].decode("utf-8", "replace")
        occ_map = {}
        tail_low27 = varid & 0x07FFFFFF
        if occ > 0 and first_occ != 0xFFFFFFFF:
            cur = first_occ
            for idx in range(occ):
                w1 = struct.unpack_from("<I", data, cur + 4)[0]
                flags = w1 & 0xF8000000
                occ_map[cur] = flags
                addr_to_var[cur] = (vidx, flags)
                if idx == occ - 1:
                    tail_low27 = w1 & 0x07FFFFFF
                cur += (w1 & 0x07FFFFFF)
        vari_entries.append((vpos, n_ptr, itype, varid, name, tail_low27))
        var_by_name.setdefault(name, []).append((vidx, itype, varid))
        var_occ_sets.append(occ_map)
        vpos += 20
        vidx += 1

    foff, fsz = chunks["FUNC"]
    fcnt = struct.unpack_from("<I", data, foff)[0]
    func_entries = []  # (entry_off, n_ptr, name, tail_low27)
    func_by_name = {}
    func_occ_sets = []  # list of dict {operand_addr: flags} per fidx
    addr_to_func = {}

    fpos = foff + 4
    for fi in range(fcnt):
        n_ptr, occ, first_occ = struct.unpack_from("<III", data, fpos)
        e = data.index(b"\x00", n_ptr)
        name = data[n_ptr:e].decode("utf-8", "replace")
        occ_map = {}
        tail_low27 = 0
        if occ > 0 and first_occ != 0xFFFFFFFF:
            cur = first_occ
            for idx in range(occ):
                w = struct.unpack_from("<I", data, cur)[0]
                flags = w & 0xF8000000
                occ_map[cur] = flags
                addr_to_func[cur] = (fi, flags)
                if idx == occ - 1:
                    tail_low27 = w & 0x07FFFFFF
                cur += (w & 0x07FFFFFF)
        func_entries.append((fpos, n_ptr, name, tail_low27))
        func_by_name[name] = fi
        func_occ_sets.append(occ_map)
        fpos += 12

    return vari_entries, var_by_name, var_occ_sets, addr_to_var, func_entries, func_by_name, func_occ_sets, addr_to_func

def move_vari_occ(var_occ_sets, addr_to_var, old_addr, new_addr):
    vidx, flags = addr_to_var.pop(old_addr)
    del var_occ_sets[vidx][old_addr]
    var_occ_sets[vidx][new_addr] = flags
    addr_to_var[new_addr] = (vidx, flags)

def del_vari_occ(var_occ_sets, addr_to_var, addr):
    vidx, flags = addr_to_var.pop(addr)
    del var_occ_sets[vidx][addr]

def add_vari_occ(var_occ_sets, addr_to_var, vidx, addr, flags):
    var_occ_sets[vidx][addr] = flags
    addr_to_var[addr] = (vidx, flags)

def move_func_occ(func_occ_sets, addr_to_func, old_addr, new_addr):
    fi, flags = addr_to_func.pop(old_addr)
    del func_occ_sets[fi][old_addr]
    func_occ_sets[fi][new_addr] = flags
    addr_to_func[new_addr] = (fi, flags)

def del_func_occ(func_occ_sets, addr_to_func, addr):
    fi, flags = addr_to_func.pop(addr)
    del func_occ_sets[fi][addr]

def add_func_occ(func_occ_sets, addr_to_func, fi, addr, flags=0):
    func_occ_sets[fi][addr] = flags
    addr_to_func[addr] = (fi, flags)

def replace_func_call(func_occ_sets, addr_to_func, operand_addr, new_fi):
    old_fi, flags = addr_to_func[operand_addr]
    del func_occ_sets[old_fi][operand_addr]
    func_occ_sets[new_fi][operand_addr] = flags
    addr_to_func[operand_addr] = (new_fi, flags)

def encode_branch(opc, src_addr, tgt_addr):
    off = (tgt_addr - src_addr) // 4
    assert (tgt_addr - src_addr) % 4 == 0
    return (opc << 24) | (off & 0x007FFFFF)

def move_20b_font_set_earlier(data, dst_addr, src_addr, var_occ_sets, addr_to_var, func_occ_sets, addr_to_func):
    """
    Moves a 20-byte `PushGlb font; Call(1) draw_set_font; Popz` block at [src_addr .. src_addr+20)
    to dst_addr, shifting [dst_addr .. src_addr) forward by +20 bytes.
    Verifies NO branches cross dst_addr or [src_addr..src_addr+20).
    """
    assert src_addr > dst_addr
    # Check instructions in [dst_addr .. src_addr)
    cur = dst_addr
    while cur < src_addr:
        op = struct.unpack_from("<I", data, cur)[0]
        opc = (op >> 24) & 0xFF
        if opc in (0xB6, 0xB7, 0xB8, 0xB9, 0xBA, 0xBB):
            off23 = op & 0x007FFFFF
            if off23 & 0x00400000: off23 -= 0x00800000
            tgt = cur + off23 * 4
            assert dst_addr <= tgt <= src_addr, f"Branch 0x{cur:x} -> 0x{tgt:x} crosses [0x{dst_addr:x}..0x{src_addr:x})"
        cur += instr_size(data, cur)
    assert cur == src_addr, f"Instruction misalignment at 0x{src_addr:x} (cur=0x{cur:x})"

    font_block = bytes(data[src_addr : src_addr + 20])
    mid_block = bytes(data[dst_addr : src_addr])
    # Collect VARI & FUNC inside [dst_addr .. src_addr + 20)
    v_moves = []
    f_moves = []
    for a in range(dst_addr, src_addr, 4):
        if a in addr_to_var: v_moves.append((a, a + 20))
        if a in addr_to_func: f_moves.append((a, a + 20))
    delta_back = -(src_addr - dst_addr)
    for a in range(src_addr, src_addr + 20, 4):
        if a in addr_to_var: v_moves.append((a, a + delta_back))
        if a in addr_to_func: f_moves.append((a, a + delta_back))

    # First remove all old keys, then add new keys (avoids overlap collisions!)
    v_saved = [(new_a, addr_to_var[old_a][0], addr_to_var[old_a][1]) for old_a, new_a in v_moves]
    for old_a, _ in v_moves:
        del_vari_occ(var_occ_sets, addr_to_var, old_a)
    for new_a, vidx, flags in v_saved:
        add_vari_occ(var_occ_sets, addr_to_var, vidx, new_a, flags)

    f_saved = [(new_a, addr_to_func[old_a][0], addr_to_func[old_a][1]) for old_a, new_a in f_moves]
    for old_a, _ in f_moves:
        del_func_occ(func_occ_sets, addr_to_func, old_a)
    for new_a, fi, flags in f_saved:
        add_func_occ(func_occ_sets, addr_to_func, fi, new_a, flags)

    data[dst_addr : dst_addr + 20] = font_block
    data[dst_addr + 20 : src_addr + 20] = mid_block

def apply_bytecode_patches(data: bytearray):
    chunks = parse_chunks(data)
    vari_entries, var_by_name, var_occ_sets, addr_to_var, func_entries, func_by_name, func_occ_sets, addr_to_func = scan_vari_and_func(data, chunks)

    fi_strlen = func_by_name["string_length"]
    fi_strwidth = func_by_name["string_width"]
    fi_strcopy = func_by_name["string_copy"]
    fi_drawfont = func_by_name["draw_set_font"]

    # 1. Patch diag_split_text [0x4e4318..0x4e43bc) (160B)
    # Remove old VARI & FUNC in [0x4e4318..0x4e43bc)
    for a in range(0x4e4318, 0x4e43bc, 4):
        if a in addr_to_var:
            del_vari_occ(var_occ_sets, addr_to_var, a)
        if a in addr_to_func:
            del_func_occ(func_occ_sets, addr_to_func, a)

    # Identify exact vidx for lines (226), text_lines (227), tmp (229), pos (230) in diag_split_text
    v_lines = addr_to_var[0x4e421c][0]
    v_text_lines = addr_to_var[0x4e4228][0]
    v_tmp = addr_to_var[0x4e424c][0]
    v_pos = addr_to_var[0x4e42b0][0]
    assert vari_entries[v_lines][4] == "lines"
    assert vari_entries[v_text_lines][4] == "text_lines"
    assert vari_entries[v_tmp][4] == "tmp"
    assert vari_entries[v_pos][4] == "pos"

    # Assemble [0x4e4318..0x4e43bc)
    words = []
    new_vars = []  # (addr, vidx, flags)
    new_funcs = [] # (operand_addr, fi)
    base = 0x4e4318

    def emit(w):
        addr = base + len(words) * 4
        words.append(w)
        return addr

    def emit_var(op_word, vidx, flags):
        a = emit(op_word)
        emit(flags)
        new_vars.append((a, vidx, flags))

    def emit_call(argc, fi):
        emit(0xD9020000 | argc)
        fa = emit(0)
        new_funcs.append((fa, fi))

    # if (pos == 1)
    emit_var(0xC105FFF9, v_pos, 0xA0000000)   # PushLoc pos
    emit(0x840F0001)                          # PushI 1
    emit(0x15520300)                          # Cmp == (i vs v)
    bf_idx = len(words)
    emit(0xB8000000)                          # Bf -> else_lbl (patched below)
    #   pos = string_length(tmp) - 1;
    emit_var(0xC105FFF9, v_tmp, 0xA0000000)   # PushLoc tmp
    emit_call(1, fi_strlen)                   # Call(1) string_length
    emit(0x840F0001)                          # PushI 1
    emit(0x0D520000)                          # Sub
    emit_var(0x4555FFF9, v_pos, 0xA0000000)   # Pop pos
    emit(encode_branch(0xB6, base + len(words)*4, 0x4e43bc)) # B -> 0x4e43bc
    # else_lbl:
    else_addr = base + len(words) * 4
    words[bf_idx] = encode_branch(0xB8, base + bf_idx*4, else_addr)
    #   text_lines[lines] = string_copy(tmp, 1, pos - 1);
    emit_var(0xC105FFF9, v_pos, 0xA0000000)   # PushLoc pos
    emit(0x840F0001)                          # PushI 1
    emit(0x0D520000)                          # Sub (pos - 1)
    emit(0x840F0001)                          # PushI 1
    emit(0x07520000)                          # Conv.i.v
    emit_var(0xC105FFF9, v_tmp, 0xA0000000)   # PushLoc tmp
    emit_call(3, fi_strcopy)                  # Call(3) string_copy
    emit(0x840FFFFA)                          # PushI -6 (self)
    emit_var(0xC005FFFA, v_lines, 0xA0000000) # Push.v self.lines
    emit(0x07250000)                          # Conv.v.i
    emit_var(0x45550000, v_text_lines, 0x00000000) # Pop text_lines[lines]
    # fill rest up to 0x4e43bc with B -> 0x4e43bc
    while base + len(words) * 4 < 0x4e43bc:
        addr = base + len(words) * 4
        emit(encode_branch(0xB6, addr, 0x4e43bc))
    assert base + len(words) * 4 == 0x4e43bc

    for i, w in enumerate(words):
        struct.pack_into("<I", data, base + i*4, w)
    for a, vidx, flags in new_vars:
        add_vari_occ(var_occ_sets, addr_to_var, vidx, a, flags)
    for a, fi in new_funcs:
        add_func_occ(func_occ_sets, addr_to_func, fi, a, 0)

    # 2. scr_menuInit: replace 24B show_debug_message at 0x553edc and 0x554088 with draw_set_font(global.diag_font) + B->next
    v_diag_font = addr_to_var[0x4e4118][0]
    assert vari_entries[v_diag_font][4] == "diag_font"
    for dbg_addr in (0x553edc, 0x554088):
        # verify ends with Popz at +20, func at +16
        assert addr_to_func[dbg_addr + 16][0] == func_by_name["show_debug_message"]
        del_func_occ(func_occ_sets, addr_to_func, dbg_addr + 16)
        struct.pack_into("<IIIIII", data, dbg_addr,
                         0xC205FFFB, 0xA0000000,
                         0xD9020001, 0x00000000,
                         0x9E050000,
                         encode_branch(0xB6, dbg_addr + 20, dbg_addr + 24))
        add_vari_occ(var_occ_sets, addr_to_var, v_diag_font, dbg_addr, 0xA0000000)
        add_func_occ(func_occ_sets, addr_to_func, fi_drawfont, dbg_addr + 12, 0)

    # 3. Move draw_set_font(diag_font/diag_credits_font) BEFORE string_length checks in scripts where it ran later (+0B)
    font_moves = [
        (0x5ce20c, 0x5ce22c),  # objBriefing1_Draw_64 (diag_font)
        (0x652138, 0x6522ac),  # objIntro01_Draw_64 (diag_font)
        (0x6545dc, 0x6549f0),  # objItemLabel_Draw_64 (diag_font)
        (0x6a22e4, 0x6a248c),  # objTitleDate_Draw_64
        (0x6a2a68, 0x6a2c00),  # objTitleDate2_Draw_64
        (0x6a323c, 0x6a33d4),  # objTitleDateEnd_Draw_64
        (0x6a89a0, 0x6a8b38),  # objTitleNight1_Draw_64
        (0x6a906c, 0x6a9204),  # objTitleNight2_Draw_64
        (0x6a39f4, 0x6a3b8c),  # objTitleDemoEnd1_Draw_64
        (0x6a40ec, 0x6a41a0),  # objTitleEndCredits_Draw_64 (diag_credits_font)
    ]
    # Note: shifting [0x6545dc..0x6549f0) by +20 shifts 0x6545dc and 0x6545fc to +20!
    for dst, src in font_moves:
        move_20b_font_set_earlier(data, dst, src, var_occ_sets, addr_to_var, func_occ_sets, addr_to_func)

    # 4. Inside objItemLabel_Draw_64 (now at 0x6545dc+20 = 0x6545f0 and 0x6545fc+20 = 0x654610):
    # Replace global.labelMe -> _labelText and global.scanString -> _scanText so # converts cleanly before string_width!
    v_labelText = addr_to_var[0x6545bc][0]
    v_scanText = addr_to_var[0x6545d4][0]
    assert vari_entries[v_labelText][4] == "_labelText"
    assert vari_entries[v_scanText][4] == "_scanText"
    # Swap var 0x6545f0 -> _labelText (PushLoc 0xc105fff9) & 0x654610 -> _scanText (PushLoc 0xc105fff9)
    for addr_lbl, v_new in ((0x6545dc + 20, v_labelText), (0x6545fc + 20, v_scanText)):
        assert vari_entries[addr_to_var[addr_lbl][0]][4] in ("labelMe", "scanString")
        del_vari_occ(var_occ_sets, addr_to_var, addr_lbl)
        struct.pack_into("<I", data, addr_lbl, 0xC105FFF9)
        add_vari_occ(var_occ_sets, addr_to_var, v_new, addr_lbl, 0xA0000000)

    # 5. Patch UI string_length * K -> string_width * 1
    # Pairs: (strlen_call_instr_addr, pushI_addr_or_None, expected_old_K, new_K)
    ui_width_patches = [
        # scr_menuInit (did not move)
        (0x5543a0, 0x5543a8, 23, 1),
        (0x5543c8, 0x5543d0, 24, 1),
        # objBriefing1 (+20 shifted)
        (0x5ce214 + 20, 0x5ce21c + 20, 23, 1),
        # objDayCount (already had draw_set_font)
        (0x627c3c, 0x627c44, 48, 1),
        (0x627c5c, 0x627c64, 38, 1),
        # objGUISaveDelete (already had draw_set_font)
        (0x64eb8c, 0x64eb94, 23, 1),
        (0x64ebac, 0x64ebb4, 23, 1),
        (0x64ebcc, 0x64ebd4, 23, 1),
        # objIntro01 (+20 shifted)
        (0x652140 + 20, 0x652148 + 20, 23, 1),
        # objItemLabel (+20 shifted)
        (0x6545e4 + 20, 0x6545ec + 20, 23, 1),
        (0x654604 + 20, 0x65460c + 20, 23, 1),
        # objMissionUI (already had draw_set_font)
        (0x66e350, 0x66e358, 22, 1),
        # objSaveWarn (already had draw_set_font; ONLY box width sites, NOT typewriter!)
        (0x6810f4, 0x6810fc, 23, 1),
        (0x681144, 0x68114c, 24, 1),
        # objTitleCredits (already had draw_set_font)
        (0x6a17e4, 0x6a17ec, 23, 1),
        (0x6a1804, 0x6a180c, 23, 1),
        (0x6a1824, 0x6a182c, 33, 1),
        (0x6a1844, 0x6a184c, 23, 1),
        # objTitleDate (+20 shifted)
        (0x6a22ec + 20, 0x6a22f4 + 20, 23, 1),
        (0x6a230c + 20, 0x6a2314 + 20, 23, 1),
        # objTitleDate2 (+20 shifted)
        (0x6a2a70 + 20, 0x6a2a78 + 20, 23, 1),
        (0x6a2a90 + 20, 0x6a2a98 + 20, 23, 1),
        # objTitleDateEnd (+20 shifted)
        (0x6a3244 + 20, 0x6a324c + 20, 23, 1),
        (0x6a3264 + 20, 0x6a326c + 20, 23, 1),
        # objTitleDemoEnd1 (+20 shifted)
        (0x6a39fc + 20, 0x6a3a04 + 20, 23, 1),
        (0x6a3a1c + 20, 0x6a3a24 + 20, 23, 1),
        # objTitleEndCredits (+20 shifted)
        (0x6a40f4 + 20, 0x6a40fc + 20, 23, 1),
        (0x6a4114 + 20, 0x6a411c + 20, 23, 1),
        (0x6a4134 + 20, 0x6a413c + 20, 33, 1),
        (0x6a4154 + 20, 0x6a415c + 20, 23, 1),
        # objTitleNight1 (+20 shifted)
        (0x6a89a8 + 20, 0x6a89b0 + 20, 23, 1),
        (0x6a89c8 + 20, 0x6a89d0 + 20, 23, 1),
        # objTitleNight2 (+20 shifted)
        (0x6a9074 + 20, 0x6a907c + 20, 23, 1),
        (0x6a9094 + 20, 0x6a909c + 20, 23, 1),
        # objTitleMain (already had draw_set_font; char_w = 1, 3 string_length calls)
        (0x6a7360, 0x6a734c, 24, 1),
        (0x6a7384, None, None, None),
        (0x6a73a8, None, None, None),
        # objTitleTheEnd (already had draw_set_font)
        (0x6a9b0c, 0x6a9b14, 24, 1),
    ]
    for call_addr, pushi_addr, old_k, new_k in ui_width_patches:
        assert struct.unpack_from("<I", data, call_addr)[0] == 0xD9020001, f"Bad Call at 0x{call_addr:x}"
        assert addr_to_func[call_addr + 4][0] == fi_strlen, f"Not strlen at 0x{call_addr+4:x}"
        replace_func_call(func_occ_sets, addr_to_func, call_addr + 4, fi_strwidth)
        if pushi_addr is not None:
            w = struct.unpack_from("<I", data, pushi_addr)[0]
            assert w == (0x840F0000 | old_k), f"Expected PushI {old_k} at 0x{pushi_addr:x}, got 0x{w:08x}"
            struct.pack_into("<I", data, pushi_addr, 0x840F0000 | new_k)

    # 6. Safe monospace fullwidth bump (24 -> 32) on non-draw / unused write-only string_w / string_scan
    for pushi_addr in (0x651674, 0x677ac8, 0x6828a4):
        w = struct.unpack_from("<I", data, pushi_addr)[0]
        assert w == 0x840F0018, f"Expected PushI 24 at 0x{pushi_addr:x}"
        struct.pack_into("<I", data, pushi_addr, 0x840F0020)

    # 7. Rebuild ALL VARI linked lists in place
    for vi, (eoff, n_ptr, itype, varid, name, tail_low27) in enumerate(vari_entries):
        addrs = sorted(var_occ_sets[vi].keys())
        occ = len(addrs)
        if occ == 0:
            struct.pack_into("<II", data, eoff + 12, 0, 0xFFFFFFFF)
        else:
            struct.pack_into("<II", data, eoff + 12, occ, addrs[0])
            for idx, a in enumerate(addrs):
                flags = var_occ_sets[vi][a]
                if idx + 1 < occ:
                    delta = addrs[idx + 1] - a
                    assert 0 < delta < 0x08000000, f"VARI jump out of range for {name}: 0x{a:x} -> 0x{addrs[idx+1]:x}"
                    struct.pack_into("<I", data, a + 4, flags | delta)
                else:
                    struct.pack_into("<I", data, a + 4, flags | tail_low27)

    # 8. Rebuild ALL FUNC linked lists in place
    for fi, (eoff, n_ptr, name, tail_low27) in enumerate(func_entries):
        addrs = sorted(func_occ_sets[fi].keys())
        occ = len(addrs)
        if occ == 0:
            struct.pack_into("<II", data, eoff + 4, 0, 0xFFFFFFFF)
        else:
            struct.pack_into("<II", data, eoff + 4, occ, addrs[0])
            for idx, a in enumerate(addrs):
                flags = func_occ_sets[fi][a]
                if idx + 1 < occ:
                    delta = addrs[idx + 1] - a
                    assert 0 < delta < 0x08000000, f"FUNC jump out of range for {name}: 0x{a:x} -> 0x{addrs[idx+1]:x}"
                    struct.pack_into("<I", data, a, flags | delta)
                else:
                    struct.pack_into("<I", data, a, flags | tail_low27)

def verify_patched_bytecode(data, modified_ranges):
    chunks = parse_chunks(data)
    vari_entries, var_by_name, var_occ_sets, addr_to_var, func_entries, func_by_name, func_occ_sets, addr_to_func = scan_vari_and_func(data, chunks)
    # 1. Verify EVERY VARI chain count matches
    voff, vsz = chunks["VARI"]
    vpos = voff + 12
    vidx = 0
    total_vnodes = 0
    while vpos + 20 <= voff + vsz:
        _, itype, varid, occ, first_occ = struct.unpack_from("<IiIII", data, vpos)
        assert len(var_occ_sets[vidx]) == occ
        cur = first_occ
        for idx in range(occ):
            assert 0x4bf078 <= cur < 0x6d37f0, f"Bad VARI node 0x{cur:x} in vidx={vidx}"
            if idx + 1 < occ:
                cur += struct.unpack_from("<I", data, cur + 4)[0] & 0x07FFFFFF
        total_vnodes += occ
        vpos += 20; vidx += 1

    # 2. Verify EVERY FUNC chain
    foff, fsz = chunks["FUNC"]
    fcnt = struct.unpack_from("<I", data, foff)[0]
    fpos = foff + 4
    total_fnodes = 0
    for fi in range(fcnt):
        _, occ, first_occ = struct.unpack_from("<III", data, fpos)
        assert len(func_occ_sets[fi]) == occ
        cur = first_occ
        for idx in range(occ):
            assert 0x4bf078 <= cur < 0x6d37f0, f"Bad FUNC node 0x{cur:x} in fi={fi}"
            if idx + 1 < occ:
                cur += struct.unpack_from("<I", data, cur)[0] & 0x07FFFFFF
        total_fnodes += occ
        fpos += 12

    # 3. Disassemble ALL CODE entries intersecting modified_ranges and assert valid alignment + branch targets
    coff, _ = chunks["CODE"]
    ccnt = struct.unpack_from("<I", data, coff)[0]
    for ci in range(ccnt):
        p = struct.unpack_from("<I", data, coff + 4 + 4*ci)[0]
        w0, w1, w2, w3, w4 = struct.unpack_from("<IIIII", data, p)
        bs = p + 12 + (w3 if w3 < 0x80000000 else w3 - 0x100000000)
        be = bs + w1
        if any(not (be <= s or bs >= e) for s, e in modified_ranges):
            cur = bs
            inst_addrs = set()
            branches = []
            while cur < be:
                inst_addrs.add(cur)
                op = struct.unpack_from("<I", data, cur)[0]
                opc = (op >> 24) & 0xFF
                if opc in (0xB6, 0xB7, 0xB8, 0xB9, 0xBA, 0xBB):
                    off23 = op & 0x007FFFFF
                    if off23 & 0x00400000: off23 -= 0x00800000
                    branches.append((cur, cur + off23 * 4))
                cur += instr_size(data, cur)
            assert cur == be, f"CODE[{ci}] misalignment: 0x{cur:x} != 0x{be:x}"
            inst_addrs.add(be) # branch to end (Exit/Return target!) allowed
            for src, tgt in branches:
                assert tgt in inst_addrs, f"CODE[{ci}] bad branch 0x{src:x} -> 0x{tgt:x}"

    return vidx, total_vnodes, fcnt, total_fnodes

if __name__ == "__main__":
    # First check vanilla tail values of VARI & FUNC before modifying!
    raw = open(BAK, "rb").read()
    chunks = parse_chunks(raw)
    voff, vsz = chunks["VARI"]
    vpos = voff + 12
    tail_v = {"varid":0, "other":0}
    while vpos + 20 <= voff + vsz:
        _, itype, varid, occ, first_occ = struct.unpack_from("<IiIII", raw, vpos)
        if occ > 0 and first_occ != 0xFFFFFFFF:
            cur = first_occ
            for _ in range(occ - 1):
                cur += struct.unpack_from("<I", raw, cur + 4)[0] & 0x07FFFFFF
            low27 = struct.unpack_from("<I", raw, cur + 4)[0] & 0x07FFFFFF
            if low27 == (varid & 0x07FFFFFF): tail_v["varid"] += 1
            else: tail_v["other"] += 1
        vpos += 20
    foff, fsz = chunks["FUNC"]
    fcnt = struct.unpack_from("<I", raw, foff)[0]
    fpos = foff + 4
    tail_f = {"fi":0, "other":0}
    for fi in range(fcnt):
        _, occ, first_occ = struct.unpack_from("<III", raw, fpos)
        if occ > 0 and first_occ != 0xFFFFFFFF:
            cur = first_occ
            for _ in range(occ - 1):
                cur += struct.unpack_from("<I", raw, cur)[0] & 0x07FFFFFF
            low27 = struct.unpack_from("<I", raw, cur)[0] & 0x07FFFFFF
            if low27 == fi: tail_f["fi"] += 1
            else: tail_f["other"] += 1
        fpos += 12
    print("Vanilla tail check:", tail_v, tail_f)

    buf = bytearray(raw)
    apply_bytecode_patches(buf)
    open(OUT_TEST, "wb").write(buf)
    res = verify_patched_bytecode(bytes(buf), [
        (0x4e4114, 0x4e44d8), (0x553ec8, 0x554634), (0x5ce20c, 0x5ce30c),
        (0x627c20, 0x627ecc), (0x64eaa0, 0x64f49c), (0x651664, 0x651684),
        (0x652138, 0x6524c8), (0x65452c, 0x654dd4), (0x66e294, 0x66e670),
        (0x677ab8, 0x677ad8), (0x681064, 0x6816e4), (0x6824f0, 0x6834fc),
        (0x6a177c, 0x6a2094), (0x6a22e4, 0x6a2f88), (0x6a323c, 0x6a3da8),
        (0x6a40ec, 0x6a4cd8), (0x6a71e8, 0x6a868c), (0x6a89a0, 0x6a94d8),
        (0x6a9998, 0x6aa0e4),
    ])
    print("Verified test_bc.win! (v_entries, v_nodes, f_entries, f_nodes) =", res)
