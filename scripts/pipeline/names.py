"""Name retention (revision 2026-12-01): the printed names of the signatories stay readable.

A signature is usually written over the signatory's printed name. Until now the whole signature box
was blacked out, which also removed the name. Now the printed-name words found by the anchors are
cut out of every redaction box, so the black covers the signature around the name and the name
itself stays visible:

  names come from  - block anchors (anchors.py): the printed-name line and the official title under it
                     ('City Vice-Mayor and / Presiding Officer'), full signatures;
                   - staff-name anchors (marks.py): the small printed staff names (staff signatures).
                   Label anchors (CERTIFIED CORRECT / Attested / APPROVED) carry no name.
  name rectangles  - one per OCR word of that line. Signature ink crossing a word makes DocTR's box
                     taller, so every word of a line gets the line's MEDIAN top and bottom.
  redaction        - each padded signature box minus the name rectangles, as a few plain rectangles
                     (redact.redact_pdf is then called with pad_in=0, since the padding is already in).

The ink of the signature that lies on the printed letters stays visible with them: that part is not
redacted. verify() needs no change: the kept names lie outside every black rectangle, so they are
checked to be unchanged like the rest of the page.
"""
import numpy as np

import anchors as A

KEEP_NAMES = True
NAME_PAD_IN = 0.01         # small margin around each name word (anti-aliased letter edges)
NAME_MIN_LETTERS = 1       # a word needs at least this many letters to be kept (ink read as '|' or '-' is not)
KEEP_TITLES = True         # also keep the official title under a printed name ('City Mayor')
TITLE_EXTRA_LINES = 2      # title lines below the anchor's own title line that are kept too ...
TITLE_GAP_IN = 0.35        # ... when they start at most this far below it and read as an official title
NAME_FALLBACK = True       # also keep a printed-name line inside a full-signature box that has no block anchor ...
FALLBACK_TITLE_MAX_WORDS = 5   # ... and the short line right under it (its title) ...
FALLBACK_OVERLAP_IN = 0.15     # ... which may overlap the name line this much (ink makes OCR boxes taller)
TITLE_MIRROR = True        # widen a title line symmetrically about its name's centre (titles are centred)
CAPS_LINES = True          # also keep other all-caps printed lines (staff names missed as anchors), word by word:
CAPS_MIN_LETTERS = 8       #   at least this many letters,
CAPS_MIN_SHARE = 0.8       #   this share in capitals,
CAPS_MAX_WORDS = 10        #   at most this many words; not ending in ':' (labels)
CAPS_WORD_LETTERS = 3      #   words with at least this many letters


def _words_in(rec, box):
    cx = lambda w: (w['box'][0] + w['box'][2]) / 2
    cy = lambda w: (w['box'][1] + w['box'][3]) / 2
    return [w for ln in rec['lines'] for w in ln['words']
            if box[0] <= cx(w) <= box[2] and box[1] <= cy(w) <= box[3] and len(A.letters(w['text'])) >= NAME_MIN_LETTERS]


def _block_lines(rec, a, ppi):
    """OCR lines of a signatory block, top to bottom: the printed name, then its title line(s)
    ('City Vice-Mayor and' + 'Presiding Officer')."""
    reg = list(a['box'])
    cen = lambda b: ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    inside = lambda b, r: r[0] <= cen(b)[0] <= r[2] and r[1] <= cen(b)[1] <= r[3]
    pl = A.page_lines(rec)
    lines = [ln for ln in pl if inside(ln['box'], reg)]
    for _ in range(TITLE_EXTRA_LINES):        # a two-line title continues under the anchor's title line
        nxt = [ln for ln in pl if ln not in lines and 0 <= ln['box'][1] - reg[3] <= TITLE_GAP_IN * ppi
               and A.x_overlap(ln['box'], reg) > 0.3 and A.role_of(ln['text'])[0]]
        if not nxt:
            break
        ln = min(nxt, key=lambda l: l['box'][1])
        lines.append(ln)
        reg[3] = ln['box'][3]
    lines.sort(key=lambda l: (l['box'][1] + l['box'][3]) / 2)
    nb = a['name_box']
    name = [l for l in lines if inside(l['box'], nb)] or lines[:1]
    return ([dict(words=l['words'], kind='name') for l in name] +
            [dict(words=l['words'], kind='title', centre=(nb[0] + nb[2]) / 2) for l in lines if l not in name])


def _fallback_lines(rec, full_boxes, taken, ppi):
    """A printed-name line inside a full-signature box that no block anchor covers (its title was misread,
    e.g. 'City Mayor' -> '? Mayek', so only the APPROVED label anchored it), plus the one short line right
    under it (the title, however badly it was read)."""
    pl = A.page_lines(rec)
    cen = lambda b: ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    inside = lambda b, r: r[0] <= cen(b)[0] <= r[2] and r[1] <= cen(b)[1] <= r[3]
    out = []
    for fb in full_boxes:
        for j, ln in enumerate(pl):
            if not inside(ln['box'], fb) or any(inside(ln['box'], t) for t in taken):
                continue
            if not (A.is_name_line(ln) or A.is_name_line(A.row_join(pl, j, ppi))):
                continue
            nb = ln['box']
            out.append(dict(words=ln['words'], kind='name'))
            if KEEP_TITLES:
                under = [l for l in pl if l is not ln and -FALLBACK_OVERLAP_IN * ppi <= l['box'][1] - nb[3] <= TITLE_GAP_IN * ppi
                         and nb[0] <= cen(l['box'])[0] <= nb[2] and len(l['words']) <= FALLBACK_TITLE_MAX_WORDS
                         and len(A.letters(l['text'])) >= 4 and (l['box'][1] + l['box'][3]) > (nb[1] + nb[3])]
                if under:
                    out.append(dict(words=min(under, key=lambda l: l['box'][1])['words'], kind='title',
                                    centre=(nb[0] + nb[2]) / 2))
    return out


def _caps_lines(rec):
    """Other printed lines in capitals (staff names whose OCR box ink made too tall to be a staff-name anchor,
    'ROGER P. LAOLAWI  JONATHAN M. FONTANOS ...' read as one line). Kept word by word."""
    out = []
    for ln in A.page_lines(rec):
        lt = A.letters(ln['text'])
        if len(lt) < CAPS_MIN_LETTERS or len(ln['words']) > CAPS_MAX_WORDS or ln['text'].rstrip().endswith(':'):
            continue
        if sum(c.isupper() for c in lt) / len(lt) < CAPS_MIN_SHARE:
            continue
        ws = [w for w in ln['words'] if len(A.letters(w['text'])) >= CAPS_WORD_LETTERS]
        if ws:
            out.append(dict(words=ws, kind='words'))
    return out


def name_rects(rec, anchors, staff_anchors=(), full_boxes=(), labels=None):
    """Rectangles (image pixels) of the printed names (and official titles) to keep visible on one page.
    full_boxes: the full-signature boxes of the page (for names whose block anchor was not found).
    A name or title line is kept over its whole width (letters under heavy ink are often not read, so
    single word boxes leave gaps); a title line is also widened symmetrically about its name's centre
    (titles are centred under the name; the part that was read can be one side only). Height = the
    median top / bottom of the line's words (ink makes some word boxes taller).
    labels: a list that receives dict(rect, text, kind) for every kept rectangle (kind: name / title / words)."""
    ppi = rec['width'] / A.PAGE_WIDTH_IN
    pad = NAME_PAD_IN * ppi
    groups = []
    for a in anchors:
        if a.get('kind') == 'block' and a.get('name_box'):
            groups += (_block_lines(rec, a, ppi) if KEEP_TITLES else
                       [dict(words=_words_in(rec, a['name_box']), kind='name')])
    if NAME_FALLBACK and full_boxes:
        taken = [a['box'] for a in anchors if a.get('kind') == 'block']
        groups += _fallback_lines(rec, full_boxes, taken, ppi)
    groups += [dict(words=_words_in(rec, a['box']), kind='name') for a in staff_anchors]
    if CAPS_LINES:
        groups += _caps_lines(rec)
    out = []
    for g in groups:
        ws = g['words']
        lw = [w for w in ws if len(A.letters(w['text'])) >= NAME_MIN_LETTERS]
        if not lw:
            continue
        top = float(np.median([w['box'][1] for w in lw])) - pad
        bot = float(np.median([w['box'][3] for w in lw])) + pad
        if g['kind'] == 'words':
            spans = [(w['box'][0], w['box'][2]) for w in lw]
        else:
            x0, x1 = min(w['box'][0] for w in ws), max(w['box'][2] for w in ws)
            if g['kind'] == 'title' and TITLE_MIRROR:
                c = g['centre']
                x0, x1 = min(x0, 2 * c - x1), max(x1, 2 * c - x0)
            spans = [(x0, x1)]
        for x0, x1 in spans:
            r = [int(np.ceil(x0 - pad)), int(np.ceil(top)), int(np.floor(x1 + pad)), int(np.floor(bot))]
            if r[2] > r[0] and r[3] > r[1]:
                out.append(r)
                if labels is not None:
                    text = ' '.join(w['text'] for w in (lw if g['kind'] != 'words' else
                                                         [w for w in lw if w['box'][0] == x0]))
                    labels.append(dict(rect=r, text=text, kind=g['kind']))
    return out


def subtract(box, holes):
    """box minus the holes, as a list of integer rectangles (row strips merged where they line up)."""
    x0, y0, x1, y1 = box
    hs = [[max(x0, h[0]), max(y0, h[1]), min(x1, h[2]), min(y1, h[3])] for h in holes]
    hs = [h for h in hs if h[2] > h[0] and h[3] > h[1]]
    if not hs:
        return [list(box)]
    xs = sorted({x0, x1, *[v for h in hs for v in (h[0], h[2])]})
    ys = sorted({y0, y1, *[v for h in hs for v in (h[1], h[3])]})
    rows = []
    for ya, yb in zip(ys, ys[1:]):
        cy = (ya + yb) / 2
        runs, start = [], None
        for xa, xb in zip(xs, xs[1:]):
            cx = (xa + xb) / 2
            free = not any(h[0] <= cx <= h[2] and h[1] <= cy <= h[3] for h in hs)
            if free and start is None:
                start = xa
            if not free and start is not None:
                runs.append((start, xa))
                start = None
        if start is not None:
            runs.append((start, xs[-1]))
        rows.append((ya, yb, runs))
    # merge consecutive rows with the same runs into taller rectangles
    out, open_ = [], {}
    for ya, yb, runs in rows:
        nxt = {}
        for r in runs:
            nxt[r] = open_.pop(r, ya)
        for (rx0, rx1), ry0 in open_.items():
            out.append([rx0, ry0, rx1, ya])
        open_ = nxt
        last = yb
    for (rx0, rx1), ry0 in open_.items():
        out.append([rx0, ry0, rx1, last])
    return out


def plan_page(boxes, keeps, pad_px, w, h):
    """boxes: signature boxes (image px) of one page; keeps: name_rects of that page.
    -> (black rectangles, name rectangles actually kept inside a signature box,
        per box: True when a name was kept inside it)."""
    black, kept, named = [], [], []
    for b in boxes:
        pb = [int(np.floor(max(0, b[0] - pad_px))), int(np.floor(max(0, b[1] - pad_px))),
              int(np.ceil(min(w, b[2] + pad_px))), int(np.ceil(min(h, b[3] + pad_px)))]
        hs = [k for k in keeps if k[0] < pb[2] and pb[0] < k[2] and k[1] < pb[3] and pb[1] < k[3]] if KEEP_NAMES else []
        black += subtract(pb, hs)
        named.append(bool(hs))
        for k in hs:
            c = [max(pb[0], k[0]), max(pb[1], k[1]), min(pb[2], k[2]), min(pb[3], k[3])]
            if c not in kept:
                kept.append(c)
    # a name cut out of one box must not be blacked by another (overlapping) box
    if KEEP_NAMES and keeps:
        black = [r for b in black for r in subtract(b, keeps)]
    return black, kept, named
