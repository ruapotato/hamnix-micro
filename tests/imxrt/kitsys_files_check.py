#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""kitsys_files_check.py FRAMEDIR FONT_H SHELL_TXT

The checks of the Files app and the editor (lib/flick/files.ad,
lib/flick/edit.ad) in the kit system test: the frames and the transcript of
tests/imxrt/kitsys_files.sh, read as tests/imxrt/kitsys_check.py reads its
own (whose helpers this uses: text is read back from the pixels through the
font, cell by cell).  Positions are the apps' layout (docs/flick-micro.md,
section 6d).  Standard library only.  Exit status: the number of failed
checks.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kitsys_check as K  # noqa: E402

c565 = K.c565
BG, SURF, PRI, ACC, TXT, DIM = K.BG, K.SURF, K.PRI, K.ACC, K.TXT, K.DIM
BAR2 = c565(0x12121a)              # the editor's toolbar
ETXT = c565(0xd1d5db)              # the editor's text
YEL = c565(0xfacc15)               # the name of a file with unsaved changes
SEL = c565(0x24406a)
LNUM = c565(0x555566)
BOX = c565(0x24243a)
AUDIO_TILE = c565(0x3b2a5c)
check = K.check


def fpath(f):
    return K.read_cells(f, 46, 28, 38, BG)


def fnames(f, n=10):
    return [K.read_cells(f, 48, 70 + 40 * k, 44, BG) for k in range(n)]


def fmeta(f, k):
    return K.read_cells(f, 48, 86 + 40 * k, 44, BG)


def fmsg_is(f, s, col):
    return K.text_at(f, 46, 45, s, col)


def ink_cells(f, x, y, n, ink):
    """n cells from (x, y), read from the pixels of colour ink only (the
    cursor and the selection behind the text do not count)."""
    inv = {v: k for k, v in K.FONT.items()}
    s = ''
    for i in range(n):
        bits = tuple(sum(0x80 >> b for b in range(6) if f.at(x + i * 6 + b, y + r) == ink) for r in range(13))
        s += ' ' if not any(bits) else inv.get(bits, '?')
    return s.rstrip()


def erows(f, n, y0=48, x=1):
    return [ink_cells(f, x, y0 + 13 * r, 52 if x == 1 else 47, ETXT) for r in range(n)]


def etitle(f, s, col=TXT):
    return K.text_at(f, 6, 28, s, col)


def ebtn(f, labels):
    return all(K.text_at(f, K.textc_x(152 + i * 34, 32, l), 28, l, TXT) for i, l in enumerate(labels))


def main(fdir, font, shell):
    K.FONT = K.load_font(font)
    K.SMALL = K.load_font(os.path.join(os.path.dirname(font), 'font4x6.h'))
    txt = open(shell, errors='replace').read()
    lines = txt.splitlines()
    fr = {}

    def need(name):
        if name not in fr:
            try:
                fr[name] = K.Frame(f'{fdir}/{name}.rgb565')
            except OSError:
                fr[name] = None
        f = fr[name]
        check(f is not None and (f.w, f.h) == (320, 480), f'frame {name}: taken, 320 x 480')
        return f

    def before(marker, n):
        # the n lines before the line that is exactly marker
        for i, l in enumerate(lines):
            if l.strip() == marker:
                return [x.rstrip() for x in lines[max(0, i - n):i]]
        return []

    def after(marker, n):
        for i, l in enumerate(lines):
            if l.strip() == marker:
                return [x.rstrip() for x in lines[i + 1:i + 1 + n]]
        return []

    BTN_N = ['Paste', 'Sel', 'Find', '#', 'Save']
    BTN_S = ['Copy', 'Cut', 'Paste', 'All', 'Done']

    f = need('files')
    if f:
        check(K.title(f, 'Files') and fpath(f) == '/', f'files: the Files tile opens it at / (path "{fpath(f)}")')
        n = fnames(f, 10)
        check(n == ['bin', 'dev', 'etc', 'fd', 'home', 'mnt', 'proc', 'sd', 'srv', 'tmp'], f'files: the boot namespace listed, folders sorted ({n})')
        check(fmeta(f, 0) == 'folder' and f.at(14, 84) == c565(0x1e3a5f), 'files: an entry: a folder icon on its tile, "folder" below the name')
    f = need('apps-files')
    if f:
        pv = K.Preview(K.card_box(0, 0))
        names = [K.read_small(f, pv, 48, 50 + 40 * k, 6, BG).rstrip() for k in range(10)]
        check(K.title(f, 'Open apps') and K.text_at(f, 42, 51, 'Files', TXT) and names == ['bin', 'dev', 'etc', 'fd', 'home', 'mnt', 'proc', 'sd', 'srv', 'tmp'],
              f'files in the open apps: the switcher is drawn (its 16-pixel icons are known ones), the card lists the whole folder, all ten rows of the screen, in the small font ({names})')
        check(K.small_at(f, pv, 48, 66, 'folder', DIM) and K.small_at(f, pv, 46, 8, '/', TXT) and K.small_at(f, pv, 46, 25, '10 items', DIM),
              'files\' card: the path "/", "10 items", "folder" under a name, pixel for pixel')
        ix, iy = pv.px + 16 * pv.s // 1024 + (16 * pv.s // 1024 - 16) // 2, pv.py + 52 * pv.s // 1024 + (16 * pv.s // 1024 - 16) // 2
        ink = sum(f.at(ix + i, iy + j) == c565(0x4a9eff) for i in range(16) for j in range(16))
        check(ink >= 12, f'files\' card: the folder icon of the first entry ({ink} pixels of its colour in its 16 x 16 box)')
    f = need('files-back')
    if f:
        check(K.title(f, 'Files') and fpath(f) == '/' and fnames(f, 3) == ['bin', 'dev', 'etc'], 'files: a tap on its card: Files again, as it was')
    f = need('files-menu-dir')
    if f:
        check(f.at(60, 90) == BOX and K.text_at(f, 82, 131, 'New folder', TXT) and K.text_at(f, 82, 167, 'New file', TXT),
              'files: the menu button: the folder\'s menu (New folder, New file)')
    f = need('files-name')
    if f:
        check(K.text_at(f, 36, 84, 'New folder', TXT) and K.kb_shown(f), 'files: New folder: the name dialog, the on-screen keyboard up')
    f = need('files-newdir')
    if f:
        check(fpath(f) == '/tmp' and fnames(f, 1) == ['docs'] and fmsg_is(f, 'new folder docs', DIM) and not K.kb_shown(f),
              f'files: "docs" typed on the keyboard and OK: the folder made in /tmp, the keyboard gone ({fnames(f, 1)})')
    f = need('files-sd-nodir')
    if f:
        m = K.read_cells(f, 46, 45, 38, BG)
        check(fpath(f) == '/sd' and m == 'music exists' and K.text_at(f, 46, 45, m, ACC),
              f'files: a new folder on the card with the name of one that is there ("music") is refused ("{m}")')
    f = need('editor-new')
    if f:
        check(K.title(f, 'Editor') and etitle(f, 'note.txt') and K.kb_shown(f) and ebtn(f, BTN_N),
              'editor: New file "note.txt": made and opened in the editor, the keyboard up, the toolbar Paste Sel Find # Save')
    f = need('editor-typed')
    if f:
        r = erows(f, 3)
        check(r[:2] == ['hello flick', 'second line'] and r[2] == '', f'editor: text typed on the on-screen keyboard ({r[:3]})')
        check(etitle(f, '*note.txt', YEL), 'editor: the unsaved-changes marker: "*note.txt" in yellow')
    f = need('editor-saved')
    if f:
        check(K.text_at(f, 6, 28, 'saved, 23 bytes', DIM) and etitle(f, 'saved', DIM), 'editor: Save: "saved, 23 bytes"')
    check(before('note-end', 2) == ['hello flick', 'second line'], f'editor: the file on the card holds the text ({before("note-end", 2)})')
    f = need('files-saved')
    if f:
        check(fnames(f, 5) == ['books', 'home', 'mp3', 'music', 'note.txt'] and fmeta(f, 4) == '23 B', f'files: back in Files, /sd read again: note.txt, 23 B; home, the home directory the kernel made on the card at boot ({fnames(f, 5)}, {fmeta(f, 4)})')
    f = need('editor-reopen')
    if f:
        check(erows(f, 2) == ['hello flick', 'second line'] and etitle(f, 'note.txt'), 'editor: note.txt tapped in Files: reopened, the text as saved, no marker')
    f = need('files-menu')
    if f:
        items = ['Open', 'Rename', 'Delete', 'Copy', 'Cut', 'New folder', 'New file']
        ok = all(K.text_at(f, 82, 131 + 36 * i, s, ACC if s == 'Delete' else TXT) for i, s in enumerate(items))
        check(ok and K.text_at(f, 56, 94, 'note.txt', DIM), 'files: a long press on note.txt: its menu (Open Rename Delete Copy Cut New folder New file; Delete in red)')
    f = need('files-renamed')
    if f:
        check(fnames(f, 5)[4] == 'note.md' and fmsg_is(f, 'renamed to note.md', DIM), f'files: Rename, three backspaces and "md": note.md (FAT: by a copy) ({fnames(f, 5)})')
    f = need('files-pasted')
    if f:
        check(fpath(f) == '/sd/music' and 'note.md' in fnames(f) and fmsg_is(f, 'copied note.md', DIM), 'files: Copy, into music, Paste here: note.md in /sd/music')
    check(before('copy-end', 2) == ['hello flick', 'second line'], 'files: the copy holds the text')
    f = need('files-confirm')
    if f:
        check(K.text_at(f, 36, 86, 'Delete', TXT) and K.text_at(f, 36, 106, 'note.md', TXT) and f.at(240, 165) == ACC,
              'files: Delete asks first: "Delete note.md", a red Delete button')
    f = need('files-deleted')
    if f:
        check(fnames(f, 5) == ['books', 'home', 'mp3', 'music', ''] and fmsg_is(f, 'deleted note.md', DIM), 'files: Delete: note.md gone')
    ls = before('ls-end', 4)
    check('music' in ls and 'note.md' not in ls and 'note.txt' not in ls, f'files: ls /sd agrees ({ls})')
    f = need('files-bin')
    if f:
        st = K.read_cells(f, 46, 45, 38, BG)
        check(fpath(f) == '/bin' and re.fullmatch(r'\d+ items, read-only', st) is not None and fnames(f, 1) == ['cat'] and fmeta(f, 0).startswith('program'),
              f'files: /bin: programs (their icon, "program" and the size), the folder read-only ("{st}")')
    f = need('files-ro')
    if f:
        check(fmsg_is(f, '/bin is read-only', ACC), 'files: New folder in /bin: refused before it is tried')
    f = need('files-fling')
    if f:
        seen = {K.read_cells(f, 48, y, 6, BG) for y in range(64, 450)}
        check('wc' in seen and 'cat' not in seen, 'files: a fling scrolls /bin on to its end (wc shown, cat gone)')
    f = need('editor-ctl')
    if f:
        r = erows(f, 1)
        check(etitle(f, 'ctl') and r[0].startswith('uptime_ms:'), f'editor: /dev/power/ctl (a device\'s ctl file) opens in the editor ({r[0]})')
    f = need('files-music-dir')
    if f:
        check(fnames(f, 1) == ['A long tone.wav'] and f.at(12, 84) == AUDIO_TILE, 'files: /sd/music: the long names, the sound files\' violet icon')
    f = need('files-music')
    a = dict(l.split(' ', 1) for l in after('files-music', 8) if ' ' in l)
    if f:
        check(K.title(f, 'Music') and K.text_at(f, 100, 50, 'A long tone', TXT, 2), 'files: a .wav tapped: Music plays it')
    check(a.get('state') == 'playing' and a.get('title') == 'A long tone', f'files: /dev/audioctl: playing "A long tone" ({a.get("state")}, {a.get("title")})')
    f = need('files-run')
    if f:
        L = K.term_lines(f, 20)
        check(K.title(f, 'Terminal') and 'hamsh$ /bin/free' in L and any(l.startswith('Mem:') for l in L), f'files: a program tapped (/bin/free): run in the terminal ({[l for l in L if l][-4:]})')
    f = need('files-with-term')
    if f:
        check(fpath(f) == '/bin' and fnames(f, 1) == ['cat'], 'files: listed again while the terminal runs (the kernel heap is tight then)')
    f = need('editor-from-term')
    if f:
        check(etitle(f, 'note.md') and erows(f, 2) == ['hello flick', 'second line'], 'editor: `edit /sd/music/note.md` typed in the terminal opens it in the editor')
    f = need('editor-select')
    if f:
        check(ebtn(f, BTN_S) and f.at(2, 48) == SEL and f.at(40, 48) != SEL, 'editor: a long press on "hello": the word selected, the toolbar Copy Cut Paste All Done')
    f = need('editor-paste')
    if f:
        r = erows(f, 2)
        check(r == ['hello flick', 'second linehello'] and etitle(f, '*note.md', YEL), f'editor: Copy, a tap at the end, Paste ({r})')
    f = need('editor-find')
    if f:
        check(K.text_at(f, 4, 56, 'Find', DIM) and K.text_at(f, 39, 56, 'second', TXT), 'editor: the find bar, "second" typed')
        ln = [ink_cells(f, 1, 76 + 13 * r, 4, LNUM) for r in range(2)]
        rows = erows(f, 2, y0=76, x=31)
        check(ln == ['   1', '   2'] and rows == ['hello flick', 'second linehello'], f'editor: line numbers on, the text beside them ({ln}, {rows})')
        check(f.at(32, 89) == SEL and f.at(70, 89) != SEL, 'editor: Enter in the find field: "second" selected')
    f = need('editor-replace')
    if f:
        rows = erows(f, 2, y0=104, x=31)
        check(K.text_at(f, 4, 84, 'With', DIM) and K.text_at(f, 39, 84, '2nd', TXT) and rows == ['hello flick', '2nd linehello'],
              f'editor: Repl, "2nd" typed in its field, Repl: "second" replaced ({rows})')
    f = need('editor-ask')
    if f:
        check(K.text_at(f, 36, 86, 'Save the changes to', TXT) and f.at(40, 165) == PRI and f.at(130, 165) == ACC,
              'editor: swipe down with unsaved changes: Save / Discard / Cancel first')
    f = need('editor-discarded')
    if f:
        check(K.title(f, 'Home'), 'editor: Discard: closed, home')
    check(before('disc-end', 2) == ['hello flick', 'second line'], 'editor: discarded: the file as it was')
    f = need('editor-big')
    if f:
        m = K.read_cells(f, 6, 28, 24, BAR2)
        check(m == 'too big: 16 of 43 KB', f'editor: a file larger than it holds (part1.raw, 43 KB): its first 16 KB, read-only, said so ("{m}")')
    f = need('terminal-paste')
    if f:
        L = K.term_lines(f, 20)
        check(any(re.fullmatch(r'hamsh\$ hello\??', l) for l in L), f'terminal: a long press types the clipboard ("hello") ({[l for l in L if l][-2:]})')

    f = need('editor-long')
    g = need('editor-scroll')
    h = need('editor-arrow')
    if f and g and h:
        a, b, c = erows(f, 18), erows(g, 18), erows(h, 18)
        x0 = 31 if f.at(1, 48) == LNUM or any(f.at(x, y) == LNUM for x in range(1, 25) for y in range(48, 61)) else 1
        check(a[0].strip().startswith('MemTotal:') and b[0].strip() != '' and b[0] != a[0] and b != a,
              f'editor: a drag (and its fling) scrolls the text ("{a[0].strip()}" -> "{b[0].strip()}")')
        check(c[0] == a[1] and h.at(x0, 49) == PRI, f'editor: the down arrow moves the cursor to the second line: the view follows it back, the cursor on its top row ("{c[0].strip()}")')
    # memory: flick's block (the MEM-KB column of ps) at home, with Files, with the editor
    def flick_kb(marker):
        for l in after(marker, 16):
            m = re.match(r'\s*\d+\s+\d+\s+\S+\s+\d+\s+proc\s+(\d+)\s.*flick$', l)
            if m:
                return int(m.group(1))
        return None
    kf, ke, kz = flick_kb('fx-ps'), flick_kb('ed-ps'), flick_kb('files-end')
    print(f'flick\'s block: {kf} KB with Files open, {ke} KB with the editor too, {kz} KB after (the clipboard kept)')
    check(kf is not None and ke is not None and kz is not None and kf <= 48 and ke <= 64 and kz <= 48,
          f'memory: flick\'s block (40 KB at home) grows for Files ({kf} KB) and the editor ({ke} KB), within its 64 KB, and shrinks when they close ({kz} KB, the clipboard kept)')
    m = re.search(r'files-end\s*\n(?:.*\n){0,40}?ProgArenaFailed:\s+(\d+)', txt)
    check(m is not None and m.group(1) == '0', 'memory: no program arena allocation failed')

    # what a keystroke in the editor sends (/dev/draw's pixel counter)
    px = {}
    name = None
    for line in lines:
        mm = re.match(r'measure (\S+)', line)
        if mm:
            name = mm.group(1)
            continue
        mm = re.match(r'size 320 480 depth 16 gen (\d+) .* pixels (\d+) ', line)
        if mm and name:
            px[name] = (int(mm.group(2)), int(mm.group(1)))
            name = None

    def step(a, b, what, limit):
        if a not in px or b not in px:
            check(False, f'{what}: not measured')
            return
        d, g = px[b][0] - px[a][0], px[b][1] - px[a][1]
        print(f'    {what}: {d} px in {g} commits, {d * 16 / 15000:.1f} ms at 15 MHz')
        check(g >= 1 and 0 < d <= limit * g, f'{what}: {d} pixels in {g} commit(s), at most {limit} each')
    step('ed-key-0', 'ed-key-down', 'editor: a key of the on-screen keyboard pressed', 6000)
    step('ed-key-down', 'ed-key-up', 'editor: the key lifted: typed, one row and the cursor redrawn', 8000)
    print(f'{K.checks - K.fails} of {K.checks} checks passed')
    return K.fails


if __name__ == '__main__':
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
