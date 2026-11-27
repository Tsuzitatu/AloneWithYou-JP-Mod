# -*- coding: utf-8 -*-
import json, os, re, struct, sys
from PIL import ImageFont

import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from build_bytecode_patcher import parse_chunks, instr_size, scan_vari_and_func

BAK = r'C:\Program Files\Epic Games\AloneWithYou\data.win.pre-jp-bak'
IN_PATH = os.path.join(REPO_ROOT, 'translations', 'translations.json')
OUT_PATH = os.path.join(REPO_ROOT, 'translations', 'translations_wrapped.json')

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


def load_font(fpath, ttc_idx, wght, px):
    ft = ImageFont.truetype(fpath, px, index=ttc_idx)
    if wght is not None:
        ft.set_variation_by_axes([wght])
    return ft

NO_LINE_START = set(
    "、。，．・：；？！゛゜ゝゞー―—‐／＼〜…‥’”）〕］｝〉》」』】°′″℃％.,:;!?)]}\"'"
    "ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ"
)
NO_LINE_END = set("‘“（〔［｛〈《「『【([{\"'")

# Fixed draw_text_ext / box widths discovered in CODE
# Note: 6946 (ui_trm_fla1) & 6948 (ui_trm_fla2) keep vanilla exact newlines and wrap naturally in draw_text_ext(..., w=435).
FIXED_SIDX_BOX = {
    6918: (300, 15), 6920: (300, 15), 6522: (300, 15), 6843: (300, 15),
    6720: (420, 15), 6722: (420, 15), 6724: (420, 15),
    6704: (420, 15), 6706: (420, 15), 6712: (420, 15), 6714: (420, 15),
    6698: (420, 15), 6700: (420, 15),
    6924: (435, 15),
    6726: (520, 15), 6708: (520, 15), 6710: (520, 15), 6716: (520, 15), 6718: (520, 15),
    6685: (520, 15), 6696: (520, 15), 6702: (520, 15),
    6593: (520, 15), 6666: (520, 15),
    6687: (768, 15), 6689: (768, 15), 6691: (768, 15), 6693: (768, 15),
    6406: (600, 5),
    6557: (800, 15), 6728: (800, 15),
    6517: (800, 5),
}

UNBREAKABLE_RE = re.compile(
    r'(\{[0-9]+\}|@yosp|\\#AWYgame|\\#\d+|JLUM\d{4}|AF4B/3B|……+|――+|！？|？！|[!?]{2,}|この（THIS）|（[A-Za-z0-9/\\\-.: ]{1,20}）|（複数形）|[A-Za-z0-9]+(?:[._/\-\':][A-Za-z0-9]+)*|[ ]+)'
)

def split_hash_unescaped(s):
    return re.split(r'(?<!\\)#', s)

def render_width(seg, widths):
    # GameMaker string_hash_to_newline unescapes \# -> #
    disp = seg.replace('\\#', '#')
    return sum(widths[c] for c in disp)

def tokenize_for_wrap(line):
    tokens = []
    pos = 0
    for m in UNBREAKABLE_RE.finditer(line):
        if m.start() > pos:
            tokens.extend(list(line[pos:m.start()]))
        tokens.append(m.group(0))
        pos = m.end()
    if pos < len(line):
        tokens.extend(list(line[pos:]))
    return tokens

def _can_break(left_toks, right_toks):
    if not left_toks or not right_toks:
        return True
    lt = left_toks[-1]
    rt = right_toks[0]
    if not lt or not rt:
        return True
    if rt[0] in NO_LINE_START:
        return False
    if lt[-1] in NO_LINE_END:
        return False
    return True

def _rebalance_last_line(lines, max_w, widths, min_tail_chars=3, last_line_max_w=None):
    # Avoid leaving a tiny dangling tail like '。」' / '！？' / '……' at the end of a wrapped paragraph
    tail_cap = last_line_max_w if last_line_max_w is not None else max_w
    while len(lines) >= 2:
        prev = lines[-2]
        tail = lines[-1]
        if len(tail) >= min_tail_chars and not (tail and tail[0] in NO_LINE_START):
            break
        ptoks = tokenize_for_wrap(prev)
        ttoks = tokenize_for_wrap(tail)
        moved_any = False
        for k in range(1, min(6, len(ptoks))):
            cand_prev = ptoks[:-k]
            cand_tail = ptoks[-k:] + ttoks
            if not _can_break(cand_prev, cand_tail):
                continue
            cand_tail_s = ''.join(cand_tail).lstrip()
            cand_prev_s = ''.join(cand_prev).rstrip()
            if not cand_prev_s:
                break
            if render_width(cand_tail_s, widths) <= tail_cap and len(cand_tail_s) >= min_tail_chars:
                lines[-2] = cand_prev_s
                lines[-1] = cand_tail_s
                moved_any = True
                break
        if not moved_any:
            break

def _enforce_last_line_max(lines, max_w, widths, last_line_max_w):
    if not last_line_max_w or not lines:
        return
    while render_width(lines[-1], widths) > last_line_max_w:
        toks = tokenize_for_wrap(lines[-1])
        if len(toks) <= 1:
            break
        # Find split index k (1..len(toks)-1) making suffix <= last_line_max_w, preferring punctuation boundaries
        best_punct = None
        best_any = None
        for k in range(1, len(toks)):
            left = toks[:k]
            right = toks[k:]
            if not _can_break(left, right):
                continue
            ls = ''.join(left).rstrip()
            rs = ''.join(right).lstrip()
            if not ls or not rs:
                continue
            lw = render_width(ls, widths)
            rw = render_width(rs, widths)
            if lw <= max_w and rw <= last_line_max_w:
                if ls[-1] in '、。！？…―」』） ':
                    best_punct = (k, ls, rs)
                if best_any is None:
                    best_any = (k, ls, rs)
                elif best_punct is not None:
                    break
        choice = best_punct or best_any
        if choice is None:
            break
        _, ls, rs = choice
        lines[-1] = ls
        lines.append(rs)

def wrap_paragraph(para, max_w, widths, first_line_max_w=None, last_line_max_w=None):
    if not para:
        return ['']
    eff_first = first_line_max_w if first_line_max_w is not None else max_w
    if render_width(para, widths) <= eff_first and (last_line_max_w is None or render_width(para, widths) <= last_line_max_w):
        return [para]
    tokens = tokenize_for_wrap(para)
    lines = []
    cur = []
    cur_w = 0
    limit = eff_first
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        tw = render_width(tok, widths)
        # Trim leading spaces at start of wrapped continuation line
        if not cur and tok.isspace() and lines:
            i += 1
            continue
        if cur_w + tw <= limit or not cur:
            cur.append(tok)
            cur_w += tw
            i += 1
            continue
        # Iterative Kinsoku check: pull tokens back until neither next-line col-0 nor prev-line col-end violates rules
        pull = 0
        while pull < len(cur) - 1:
            next_t = cur[len(cur) - pull] if pull > 0 else tok
            prev_t = cur[len(cur) - 1 - pull]
            if _can_break([prev_t], [next_t]):
                break
            pull += 1
        # If Kinsoku couldn't find a valid split cleanly, prefer breaking without moving cur to empty
        if pull > 0 and len(cur) - pull >= 1 and _can_break([cur[len(cur) - 1 - pull]], [cur[len(cur) - pull] if pull > 0 else tok]):
            moved = cur[len(cur) - pull:]
            cur = cur[:len(cur) - pull]
            while cur and cur[-1].isspace():
                cur.pop()
            lines.append(''.join(cur))
            cur = [t for t in moved if not (not cur and t.isspace())]
            cur_w = sum(render_width(t, widths) for t in cur)
        else:
            while cur and cur[-1].isspace():
                cur.pop()
            lines.append(''.join(cur))
            cur = []
            cur_w = 0
        limit = max_w
    if cur:
        while cur and cur[-1].isspace():
            cur.pop()
        lines.append(''.join(cur))
    _rebalance_last_line(lines, max_w, widths, min_tail_chars=3, last_line_max_w=last_line_max_w)
    if last_line_max_w is not None and len(lines) == 1 and render_width(lines[-1], widths) > last_line_max_w:
        _enforce_last_line_max(lines, max_w, widths, last_line_max_w)
    elif last_line_max_w is not None and render_width(lines[-1], widths) > last_line_max_w:
        _enforce_last_line_max(lines, max_w, widths, last_line_max_w)
    return lines

def wrap_string(text, max_w, widths, first_line_max_w=None, last_line_max_w=None):
    paras = split_hash_unescaped(text)
    out_lines = []
    for pi, p in enumerate(paras):
        flw = first_line_max_w if pi == 0 else None
        llw = last_line_max_w if pi == len(paras) - 1 else None
        out_lines.extend(wrap_paragraph(p, max_w, widths, first_line_max_w=flw, last_line_max_w=llw))
    return '#'.join(out_lines)

def analyze_code_targets():
    d = open(BAK, 'rb').read()
    ch = parse_chunks(d)
    vari_entries, _, _, addr_to_var, _, _, _, _ = scan_vari_and_func(d, ch)
    coff, _ = ch['CODE']
    cc = struct.unpack_from('<I', d, coff)[0]
    coffs = struct.unpack_from(f'<{cc}I', d, coff + 4)
    key_to_sids = {}
    credits_sids = set()
    seen = set()
    concats = []
    for p in coffs:
        w0 = struct.unpack_from('<I', d, p)[0]
        nm = d[w0:d.find(b'\x00', w0)].decode('ascii', 'replace')
        if 'scr_eng' not in nm and 'scr_questItems' not in nm:
            continue
        bs = p + 12 + struct.unpack_from('<i', d, p + 12)[0]
        ln = struct.unpack_from('<I', d, p + 4)[0]
        if (bs, ln) in seen:
            continue
        seen.add((bs, ln))
        cur = bs
        insns = []
        while cur < bs + ln:
            w = struct.unpack_from('<I', d, cur)[0]
            insns.append((cur, w, (w >> 24) & 0xFF, (w >> 16) & 0xF))
            cur += instr_size(d, cur)
        stmt_items = []  # (addr, kind, val)
        for idx_i, (ca, w, op, t1) in enumerate(insns):
            if w == 0xff0ffffd:
                if idx_i >= 4 and insns[idx_i - 2][0] in addr_to_var:
                    vn = vari_entries[addr_to_var[insns[idx_i - 2][0]][0]][4]
                    d2 = struct.unpack_from('<h', d, insns[idx_i - 1][0])[0] if insns[idx_i - 1][2] == 0x84 else None
                    d1 = struct.unpack_from('<h', d, insns[idx_i - 3][0])[0] if insns[idx_i - 3][2] == 0x84 else None
                    rhs = [(k, v) for (a, k, v) in stmt_items if a < insns[idx_i - 3][0]]
                    sids_in_rhs = [v for k, v in rhs if k == 'S']
                    if d1 is not None and d2 is not None:
                        key_to_sids[(vn, d1, d2)] = sids_in_rhs
                    key_to_sids.setdefault(vn, []).extend(sids_in_rhs)
                    if len(rhs) >= 2 and any(k == 'V' for k, _ in rhs) and sids_in_rhs:
                        concats.append((vn, rhs))
                stmt_items = []
            elif op == 0x45 and ca in addr_to_var:
                vn = vari_entries[addr_to_var[ca][0]][4]
                rhs = [(k, v) for (_, k, v) in stmt_items]
                sids_in_rhs = [v for k, v in rhs if k == 'S']
                key_to_sids[vn] = sids_in_rhs
                if vn.startswith('ui_txt_cr') or vn.startswith('ui_txt_end_cr') or vn == 'ui_txt_theEnd':
                    credits_sids.update(sids_in_rhs)
                if len(rhs) >= 2 and any(k == 'V' for k, _ in rhs) and sids_in_rhs:
                    concats.append((vn, rhs))
                stmt_items = []
            elif op == 0xC0 and t1 == 6:
                stmt_items.append((ca, 'S', struct.unpack_from('<I', d, ca + 4)[0]))
            elif ca in addr_to_var:
                stmt_items.append((ca, 'V', vari_entries[addr_to_var[ca][0]][4]))
            elif op == 0x9E:
                stmt_items = []

    ans_sids = set()
    seen_all = set()
    for p in coffs:
        bs = p + 12 + struct.unpack_from('<i', d, p + 12)[0]
        ln = struct.unpack_from('<I', d, p + 4)[0]
        if (bs, ln) in seen_all:
            continue
        seen_all.add((bs, ln))
        cur = bs
        insns = []
        while cur < bs + ln:
            w = struct.unpack_from('<I', d, cur)[0]
            insns.append((cur, w, (w >> 24) & 0xFF, (w >> 16) & 0xF))
            cur += instr_size(d, cur)
        for i, (ca, w, op, t1) in enumerate(insns):
            if op == 0x45 and ca in addr_to_var:
                vn = vari_entries[addr_to_var[ca][0]][4]
                if vn in ('ans1', 'ans2', 'ans3') and i >= 1:
                    pa, pw, pop, pt1 = insns[i - 1]
                    if pop == 0xC0 and pt1 == 6:
                        ans_sids.add(struct.unpack_from('<I', d, pa + 4)[0])
                    elif pa in addr_to_var:
                        sv = vari_entries[addr_to_var[pa][0]][4]
                        ans_sids.update(key_to_sids.get(sv, ()))
                    elif pw == 0xff0ffffe and i >= 4 and insns[i - 3][0] in addr_to_var:
                        av = vari_entries[addr_to_var[insns[i - 3][0]][0]][4]
                        d2 = struct.unpack_from('<h', d, insns[i - 2][0])[0] if insns[i - 2][2] == 0x84 else None
                        d1 = struct.unpack_from('<h', d, insns[i - 4][0])[0] if insns[i - 4][2] == 0x84 else None
                        ans_sids.update(key_to_sids.get((av, d1, d2), ()))
                    elif pop == 0x07 and i >= 2 and insns[i - 2][2] == 0xC0 and insns[i - 2][3] == 6:
                        ans_sids.add(struct.unpack_from('<I', d, insns[i - 2][0] + 4)[0])
    ans_sids = {s for s in ans_sids if s >= 4324}
    return ans_sids, credits_sids, concats

def main():
    global BAK, IN_PATH, OUT_PATH
    ap = argparse.ArgumentParser(description='Wrap and audit Japanese translations for Alone With You.')
    ap.add_argument('--vanilla', default=BAK)
    ap.add_argument('--input', default=IN_PATH)
    ap.add_argument('--output', default=OUT_PATH)
    args = ap.parse_args()
    BAK, IN_PATH, OUT_PATH = args.vanilla, args.input, args.output
    trans = {int(k): v for k, v in json.load(open(IN_PATH, 'r', encoding='utf-8')).items()}
    chars = set(chr(c) for c in range(32, 127))
    for v in trans.values():
        chars.update(v.replace('\\#', '#'))
    chars.discard('#')
    chars.add('#')

    # Measure all 6 fonts and assert zero vertical clipping
    widths_by_font = {}
    for fi, fname, fpath, ttc_idx, wght, px, cell_h, base in FONT_SPECS:
        ft = load_font(fpath, ttc_idx, wght, px)
        wmap = {}
        clipped = []
        for ch in chars:
            wmap[ch] = max(round(ft.getlength(ch)), 1)
            if ch != ' ':
                bb = ft.getbbox(ch, anchor='ls')
                if bb is not None:
                    _, t, _, b = bb
                    if base + t < 0 or base + b > cell_h:
                        clipped.append((ch, base + t, base + b, cell_h))
        widths_by_font[fi] = wmap
        print(f'FONT[{fi:2d}] {fname:15s} px={px} cell_h={cell_h} base={base}: chars={len(chars)} clipped={len(clipped)} {clipped[:5]}')
        if clipped:
            raise RuntimeError(f'Clipped glyphs in FONT[{fi}]: {clipped[:10]}')

    ans_sids, credits_sids, concats = analyze_code_targets()
    print(f'Discovered ans_sids={len(ans_sids)}, credits_sids={len(credits_sids)}, concats={len(concats)}')

    w15 = widths_by_font[15]
    w5 = widths_by_font[5]

    # Exact upper-bound pixel widths for concatenated runtime variables in FONT[15]
    VAR_MAX_W = {
        'playerName': 224,       # up to 12 chars (~222px in NotoSansJP 32px)
        'curDateFirst': 128,     # ウィニー/ピエール/レスリー/ジャン
        'curDatePro1': 64,       # 彼女/彼
        'curDatePro2': 96,       # 彼女の/彼の
        'clb2pass02': 155,       # MEDFILES
        'cav2pass02': 160,       # JLUM2956 / serial
        'cav2pass01': 120,       # numeric code
        'agPass01a': 40, 'agPass01b': 40,
        'agPass02a': 40, 'agPass02b': 40,
        'agPass03a': 40, 'agPass03b': 40,
        'countMe': 40,
        'area1counter': 96,      # パーツ
    }
    def var_w(vn):
        if vn in VAR_MAX_W:
            return VAR_MAX_W[vn]
        if vn.startswith('txt_mis'):
            return 145
        return 140

    # Iterative concat convergence so NEITHER prefix last lines NOR suffix first lines push any line over 1036px
    first_line_res = {}   # sid -> first_line_max_w
    last_line_res = {}    # sid -> last_line_max_w
    INDIVISIBLE_SUFFIX = ('を使ってくれ', '」', 'つです', 'つ必要', 'にしよう')
    skip_wrap = set(range(11137, 11150)) | {13030, 16176, 16181, 21954, 21965, 21982, 21994, 22002, 22005, 22007, 22009, 22011}

    def wrap_all():
        res_map = {}
        chg = 0
        for sidx, txt in sorted(trans.items()):
            if sidx in FIXED_SIDX_BOX:
                box_w, fid = FIXED_SIDX_BOX[sidx]
                new_t = wrap_string(txt, box_w - 14, widths_by_font[fid])
            elif sidx in ans_sids:
                new_t = wrap_string(txt, 380, w15)
            elif sidx in credits_sids or sidx in (6946, 6948):
                new_t = txt if sidx in (6946, 6948) else wrap_string(txt, 1180, w5)
            elif sidx in skip_wrap or sidx in (2464, 2468, 25):
                new_t = txt
            else:
                flw = first_line_res.get(sidx)
                llw = last_line_res.get(sidx)
                new_t = wrap_string(txt, 1036, w15, first_line_max_w=flw, last_line_max_w=llw)
            if new_t != txt:
                chg += 1
            res_map[sidx] = new_t
        return res_map, chg

    wrapped, changes = wrap_all()
    for _iter in range(6):
        adjusted = False
        for target_vn, items in concats:
            if target_vn.startswith('txt_mis') or target_vn == 'areaCounter':
                continue
            # Build runtime chains using CURRENT wrapped strings
            chains = [[]]
            for k, val in items:
                if k == 'V':
                    chains[-1].append(('V', var_w(val), val))
                else:
                    parts = split_hash_unescaped(wrapped.get(val, trans.get(val, '')))
                    for pi, p in enumerate(parts):
                        chains[-1].append(('S', render_width(p, w15), (val, pi, len(parts), p)))
                        if pi + 1 < len(parts):
                            chains.append([])
            for chain in chains:
                cw = sum(x[1] for x in chain)
                if cw <= 1036:
                    continue
                excess = cw - 1036
                # Strategy: first try wrapping a long suffix after a var cleanly; if still needed (or suffix indivisible/prefix huge), shrink prefix's last line
                done_this = False
                for idx_e in range(len(chain) - 1, -1, -1):
                    ek, ew, ev = chain[idx_e]
                    if ek != 'S':
                        continue
                    sid, pi, nparts, ptxt = ev
                    if sid in skip_wrap or sid in FIXED_SIDX_BOX:
                        continue
                    before_w = sum(x[1] for x in chain[:idx_e])
                    after_w = sum(x[1] for x in chain[idx_e + 1:])
                    has_v_before = any(x[0] == 'V' for x in chain[:idx_e])
                    has_v_after = any(x[0] == 'V' for x in chain[idx_e + 1:])
                    # Can we split the start of suffix S (if not indivisible)?
                    if has_v_before and pi == 0 and ew >= 220 and not ptxt.startswith(INDIVISIBLE_SUFFIX):
                        target_flw = max(96, ew - excess)
                        if before_w + target_flw <= 1036 and target_flw < first_line_res.get(sid, 1036):
                            first_line_res[sid] = target_flw
                            adjusted = True
                            done_this = True
                            break
                    # Or can we shorten prefix tail S before var?
                    if has_v_after and pi == nparts - 1 and ew >= 160 and ew - excess >= 96:
                        target_llw = max(96, ew - excess)
                        if target_llw < last_line_res.get(sid, 1036):
                            last_line_res[sid] = target_llw
                            adjusted = True
                            done_this = True
                            break
                if not done_this:
                    # Fallback: split ANY tail or prefix S in chain even if slightly smaller margin needed
                    for idx_e, (ek, ew, ev) in enumerate(chain):
                        if ek != 'S' or ew < 192:
                            continue
                        sid, pi, nparts, ptxt = ev
                        if sid in skip_wrap or sid in FIXED_SIDX_BOX:
                            continue
                        after_w = sum(x[1] for x in chain[idx_e + 1:])
                        if pi == 0 and ew >= 220 and after_w == 0:
                            first_line_res[sid] = min(first_line_res.get(sid, 1036), max(96, ew - excess))
                            adjusted = True
                        elif pi == nparts - 1 and ew >= 192:
                            last_line_res[sid] = min(last_line_res.get(sid, 1036), max(96, ew - excess))
                            adjusted = True
        if not adjusted:
            break
        wrapped, changes = wrap_all()

    overflows = []
    tall_warnings = []
    for sidx, new_t in sorted(wrapped.items()):
        if sidx in FIXED_SIDX_BOX:
            box_w, fid = FIXED_SIDX_BOX[sidx]
            wmap = widths_by_font[fid]
            limit = box_w - 4
        elif sidx in ans_sids:
            wmap = w15
            limit = 415
        elif sidx in credits_sids:
            wmap = w5
            limit = 1220
        else:
            wmap = w15
            limit = 1044

        segs = split_hash_unescaped(new_t)
        for seg in segs:
            if sidx not in (6946, 6948):
                rw = render_width(seg, wmap)
                if rw > limit:
                    overflows.append((sidx, rw, limit, seg))
        if sidx in ans_sids and len(segs) > 2:
            tall_warnings.append(('ans>2lines', sidx, len(segs), new_t))
        elif sidx not in credits_sids and sidx not in (6517, 6946, 6948) and len(segs) > 5:
            tall_warnings.append(('>5lines', sidx, len(segs), new_t))

    # Runtime concatenation worst-case width audit
    concat_overflows = []
    for vn, items in concats:
        if vn.startswith('txt_mis') or vn == 'areaCounter':
            continue
        cur_w = 0
        line_desc = []
        for k, val in items:
            if k == 'V':
                vw = var_w(val)
                cur_w += vw
                line_desc.append(f'<{val}:{vw}>')
            else:
                parts = split_hash_unescaped(wrapped.get(val, trans.get(val, '')))
                for pi, p in enumerate(parts):
                    pw = render_width(p, w15)
                    if pi == 0:
                        cur_w += pw
                        line_desc.append(p)
                    else:
                        if cur_w > 1044:
                            concat_overflows.append((cur_w, vn, ''.join(line_desc)))
                        cur_w = pw
                        line_desc = [p]
        if cur_w > 1044:
            concat_overflows.append((cur_w, vn, ''.join(line_desc)))

    # Auto-wrap Kinsoku col-0 & col-end check
    kinsoku_errs = []
    for sidx, wr in sorted(wrapped.items()):
        if sidx in (6946, 6948):
            continue
        segs = split_hash_unescaped(wr)
        # Flag any manual->auto col-0 punctuation OR line-end opening bracket (ignore seg#0 of suffix-only concat strings!)
        is_concat_cont = any(any(k == 'V' for k, _ in items[:i]) for _, items in concats for i, (k, v) in enumerate(items) if k == 'S' and v == sidx and i > 0)
        for li, seg in enumerate(segs):
            if li > 0 and seg and seg[0] in NO_LINE_START:
                kinsoku_errs.append(('col0', sidx, li, seg[0], wr))
            if li + 1 < len(segs) and seg and seg[-1] in NO_LINE_END:
                kinsoku_errs.append(('end', sidx, li, seg[-1], wr))

    print(f'Wrapped {changes}/{len(trans)} strings.')
    print(f'Width overflows: {len(overflows)}')
    for row in overflows[:20]:
        print('  OVERFLOW:', row)
    print(f'Concat worst-case overflows (>1044px): {len(concat_overflows)}')
    for row in sorted(concat_overflows, reverse=True)[:25]:
        print('  CONCAT_OVF:', row)
    print(f'Kinsoku violations: {len(kinsoku_errs)}')
    for row in kinsoku_errs[:25]:
        print('  KINSOKU:', row)
    print(f'Tall box warnings (>5 lines or ans>2 lines): {len(tall_warnings)}')
    for row in tall_warnings[:25]:
        print('  TALL:', row)
    if overflows or concat_overflows or kinsoku_errs:
        sys.exit(1)

    out_obj = {str(k): wrapped[k] for k in sorted(wrapped.keys())}
    json.dump(out_obj, open(OUT_PATH, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print(f'Wrote {len(out_obj)} wrapped entries to {OUT_PATH}')

if __name__ == '__main__':
    main()
