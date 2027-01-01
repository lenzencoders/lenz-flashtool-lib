"""
Generate the FlashTool wiring diagrams and socket pinout used in the documentation.

Edit the tables below, then run from anywhere:

    python assets/generate_diagrams.py
    python setup_sphinx_docs.py

The SVG files are written to docs/images. Colors use the CSS variables of the docs theme
(custom.css), so the diagrams follow its light/dark switch when they are inlined in a page.
"""
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent.parent / 'docs' / 'images'

# FlashTool socket: pin -> (signal, channel). Pins that are not listed are drawn as unused.
FLASHTOOL_PINS = {
    1: ('MAN2', 2), 2: ('SLON2', 2), 3: ('MAN1', 1), 4: ('SLON1', 1), 5: ('VENC1', 1),
    6: ('VENC2', 2), 7: ('MAP2', 2), 8: ('SLOP2', 2), 9: ('MAP1', 1), 10: ('SLOP1', 1),
    11: ('GND2', 2), 15: ('GND1', 1),
}

# Encoder connectors: signals in pin order, starting from pin 1.
SIX_PIN = ['VCC', 'GND', 'MA+', 'MA-', 'SLO+', 'SLO-']
EIGHT_PIN = ['VCC', 'GND', 'T+', 'T-', 'MA+', 'MA-', 'SLO+', 'SLO-']

# One wiring diagram per entry. wires: (color code, FlashTool pin, encoder signal), top to bottom.
DIAGRAMS = [
    {
        'file': 'channel2_irs_mrs.svg', 'id': 'w-irs', 'title': 'IRS/MRS series encoder', 'channel': 2,
        'encoder': SIX_PIN, 'show_encoder_pins': True,
        'wires': [('RD', 6, 'VCC'), ('BK', 11, 'GND'), ('YE', 7, 'MA+'),
                  ('GN', 1, 'MA-'), ('BU', 8, 'SLO+'), ('WH', 2, 'SLO-')],
    },
    {
        'file': 'channel2_sab.svg', 'id': 'w-sab', 'title': 'SAB series encoder', 'channel': 2,
        'encoder': EIGHT_PIN, 'show_encoder_pins': True,
        'wires': [('RD', 6, 'VCC'), ('BK', 11, 'GND'), ('BU', 7, 'MA+'),
                  ('WH', 1, 'MA-'), ('BN', 8, 'SLO+'), ('OG', 2, 'SLO-')],
    },
    {
        # Pin numbers of a reference encoder depend on its model, so only signals are shown.
        'file': 'channel1_reference.svg', 'id': 'w-ref', 'title': 'Reference encoder', 'channel': 1,
        'encoder': SIX_PIN, 'show_encoder_pins': False,
        'wires': [('RD', 5, 'VCC'), ('BK', 15, 'GND'), ('YE', 9, 'MA+'),
                  ('GN', 3, 'MA-'), ('BU', 10, 'SLO+'), ('WH', 4, 'SLO-')],
    },
]

# Wire color code -> (name, fill)
COLORS = {
    'RD': ('Red', '#dc2626'), 'BK': ('Black', '#1a1d21'), 'BU': ('Blue', '#2563eb'), 'WH': ('White', '#ffffff'),
    'BN': ('Brown', '#8b5a2b'), 'OG': ('Orange', '#f28c1b'), 'YE': ('Yellow', '#facc15'), 'GN': ('Green', '#16a34a'),
}
OUTLINED = ('BK', 'WH')  # would vanish on a dark or a light page without an outline

SANS = 'Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif'
MONO = '"JetBrains Mono",ui-monospace,Menlo,Consolas,monospace'

WIRING_CSS = f'''<style>
.lenz-wiring{{font-family:{SANS};font-size:14px}}
.lenz-wiring text{{fill:var(--lenz-text,#1a1d21)}}
.lenz-wiring .t{{font-size:15px;font-weight:600}}
.lenz-wiring .h{{font-size:12.5px;font-weight:500;fill:var(--lenz-text-muted,#6b7280)}}
.lenz-wiring .c{{fill:var(--lenz-text-muted,#6b7280)}}
.lenz-wiring .p{{font-family:{MONO};font-weight:600;text-anchor:middle}}
.lenz-wiring .h.p{{font-family:inherit;font-weight:500}}
.lenz-wiring .s{{font-family:{MONO};font-size:13.5px}}
.lenz-wiring .nc{{fill:var(--lenz-text-muted,#6b7280);font-weight:400}}
.lenz-wiring .box{{fill:var(--lenz-bg,#fff);stroke:var(--lenz-border-strong,#d8dadd)}}
.lenz-wiring .hd{{fill:var(--lenz-code-bg,#f6f7f9)}}
.lenz-wiring .ln{{stroke:var(--lenz-border-strong,#d8dadd);fill:none}}
.lenz-wiring .e{{stroke:var(--lenz-text-muted,#6b7280);stroke-width:5;fill:none;stroke-linejoin:round}}
.lenz-wiring .w{{stroke-width:3;fill:none;stroke-linejoin:round}}
.lenz-wiring .sw{{stroke:var(--lenz-text-muted,#6b7280)}}
</style>'''

PINOUT_CSS = f'''<style>
.lenz-pinout{{font-family:{SANS};font-size:13.5px}}
.lenz-pinout text{{fill:var(--lenz-text,#1a1d21);text-anchor:middle}}
.lenz-pinout .n,.lenz-pinout .s{{font-family:{MONO}}}
.lenz-pinout .n{{font-weight:600}}
.lenz-pinout .face{{fill:var(--lenz-surface,#fafbfc);stroke:var(--lenz-border-strong,#d8dadd)}}
.lenz-pinout circle{{stroke:var(--lenz-accent,#0066cc);stroke-width:1.5}}
.lenz-pinout .c2{{fill:var(--lenz-accent,#0066cc)}}
.lenz-pinout .c1{{fill:var(--lenz-bg,#fff)}}
.lenz-pinout .c0{{fill:none;stroke:var(--lenz-text-faint,#9ca3af);stroke-dasharray:3 3}}
.lenz-pinout text.n2{{fill:var(--lenz-bg,#fff)}}
.lenz-pinout text.n1{{fill:var(--lenz-accent,#0066cc)}}
.lenz-pinout text.n0{{fill:var(--lenz-text-muted,#6b7280);font-weight:400}}
.lenz-pinout text.k{{text-anchor:start;fill:var(--lenz-text-muted,#6b7280);font-size:13px}}
</style>'''

# Wiring diagram geometry
WIDTH, ROW, HEAD, TOP = 720, 38, 38, 44
FLASHTOOL_X = [1, 129, 225, 281]  # column borders: wire | signal | pin
ENCODER_X = [509, 565, 719]       # column borders: pin | signal
LANE_STEP, BEND = 34, 6           # spacing and corner radius of wires that change rows


def text(x, y, content, cls):
    """SVG text, vertically centered on y."""
    return f'<text dy=".35em" class="{cls}" x="{x:g}" y="{y:g}">{content}</text>'


def svg_open(cls, height, uid, title, desc):
    """Opening svg tag with an accessible title and description."""
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="{cls}" viewBox="0 0 {WIDTH} {height}" '
        f'role="img" aria-labelledby="{uid}-t {uid}-d">',
        f'<title id="{uid}-t">{title}</title>',
        f'<desc id="{uid}-d">{desc}.</desc>',
    ]


def row_y(index):
    """Center of a table row."""
    return TOP + HEAD + index * ROW + ROW / 2


def table(borders, rows, title, headers):
    """Empty table: title, frame, header and grid lines."""
    x0, x1, head_y, bottom = borders[0], borders[-1], TOP + HEAD, TOP + HEAD + rows * ROW
    grid = ''.join(f'M{x0} {head_y + k * ROW}H{x1}' for k in range(rows))
    grid += ''.join(f'M{x} {TOP}V{bottom}' for x in borders[1:-1])
    out = [
        f'<text dy=".35em" class="t" x="{x0}" y="20">{title}</text>',
        f'<rect class="box" x="{x0}" y="{TOP}" width="{x1 - x0}" height="{bottom - TOP}" rx="6"/>',
        f'<path class="hd" d="M{x0 + .5} {head_y}V{TOP + 6}a5.5 5.5 0 0 1 5.5-5.5H{x1 - 6}a5.5 5.5 0 0 1 5.5 5.5V{head_y}z"/>',
        f'<path class="ln" d="{grid}"/>',
    ]
    for k, header in enumerate(headers):
        if header == 'Pin':
            out.append(text((borders[k] + borders[k + 1]) / 2, TOP + HEAD / 2, header, 'h p'))
        else:
            out.append(text(borders[k] + 14, TOP + HEAD / 2, header, 'h'))
    return out


def wiring_svg(diagram):
    """Wiring diagram: FlashTool table, colored wires, encoder table."""
    wires, encoder, channel = diagram['wires'], diagram['encoder'], diagram['channel']
    show_pins = diagram['show_encoder_pins']
    for _, pin, _ in wires:
        if FLASHTOOL_PINS[pin][1] != channel:
            raise ValueError(f"{diagram['file']}: FlashTool pin {pin} is not on channel {channel}")

    ends = []
    for color, pin, signal in wires:
        end = f'pin {encoder.index(signal) + 1} ({signal})' if show_pins else signal
        ends.append(f'FlashTool pin {pin} ({FLASHTOOL_PINS[pin][0]}, {COLORS[color][0].lower()}) to encoder {end}')
    height = TOP + HEAD + ROW * max(len(wires), len(encoder)) + 1
    out = svg_open('lenz-wiring', height, diagram['id'],
                   f"{diagram['title']} to FlashTool channel {channel} wiring", '; '.join(ends))
    out.append(WIRING_CSS)

    encoder_x = ENCODER_X if show_pins else [ENCODER_X[0], ENCODER_X[-1]]
    out += table(FLASHTOOL_X, len(wires), f'FlashTool · Channel {channel}', ['Wire', 'Signal', 'Pin'])
    out += table(encoder_x, len(encoder), diagram['title'], ['Pin', 'Signal'] if show_pins else ['Signal'])

    # Wires that change rows get their own vertical lane, the topmost wire nearest to the encoder.
    x0, x1 = FLASHTOOL_X[-1], encoder_x[0]
    bent = [k for k, (_, _, signal) in enumerate(wires) if encoder.index(signal) != k]
    for k, (color, pin, signal) in enumerate(wires):
        y0, y1 = row_y(k), row_y(encoder.index(signal))
        path = f'M{x0} {y0:g}H{x1}'
        if k in bent:
            x = (x0 + x1) / 2 + ((len(bent) - 1) / 2 - bent.index(k)) * LANE_STEP
            turn = BEND if y1 > y0 else -BEND
            path = (f'M{x0} {y0:g}H{x - BEND:g}Q{x:g} {y0:g} {x:g} {y0 + turn:g}'
                    f'V{y1 - turn:g}Q{x:g} {y1:g} {x + BEND:g} {y1:g}H{x1}')
        if color in OUTLINED:
            out.append(f'<path class="e" d="{path}"/>')
        out.append(f'<path class="w" stroke="{COLORS[color][1]}" d="{path}"/>')

    for k, (color, pin, _) in enumerate(wires):
        y, (name, fill) = row_y(k), COLORS[color]
        swatch = ' class="sw"' if color in OUTLINED else ''
        out.append(f'<circle{swatch} cx="{FLASHTOOL_X[0] + 20}" cy="{y:g}" r="6" fill="{fill}"/>')
        out.append(f'<text dy=".35em" x="{FLASHTOOL_X[0] + 36}" y="{y:g}">{name} <tspan class="c">{color}</tspan></text>')
        out.append(text(FLASHTOOL_X[1] + 14, y, FLASHTOOL_PINS[pin][0], 's'))
        out.append(text((FLASHTOOL_X[2] + FLASHTOOL_X[3]) / 2, y, pin, 'p'))

    connected = {signal for _, _, signal in wires}
    for k, signal in enumerate(encoder):
        muted = '' if signal in connected else ' nc'
        if show_pins:
            out.append(text((encoder_x[0] + encoder_x[1]) / 2, row_y(k), k + 1, 'p' + muted))
        out.append(text(encoder_x[-2] + 14, row_y(k), signal, 's' + muted))
    return out + ['</svg>']


def pinout_svg():
    """FlashTool socket, front view, with the signal under each pin."""
    pitch, left, top, row, radius = 124, 81, 52, 92, 18
    desc = []
    for pin in range(1, 16):
        signal, channel = FLASHTOOL_PINS.get(pin, (None, 0))
        desc.append(f'pin {pin}: ' + (f'{signal}, channel {channel}' if channel else 'not used for encoder connection'))
    out = svg_open('lenz-pinout', 366, 'po', 'FlashTool socket pinout', '; '.join(desc))
    out.append(PINOUT_CSS)
    out.append('<path class="face" d="M29 1H691Q720 1 716 29L684 293Q680 319 654 319H66Q40 319 36 293L4 29Q0 1 29 1z"/>')
    for r, first in enumerate((5, 10, 15)):  # pins are numbered right to left
        for k in range(5):
            pin = first - k
            x, y = left + k * pitch + (pitch // 2 if r == 1 else 0), top + r * row
            signal, channel = FLASHTOOL_PINS.get(pin, ('–', 0))
            out.append(f'<circle class="c{channel}" cx="{x}" cy="{y}" r="{radius}"/>')
            out.append(text(x, y, pin, f'n n{channel}'))
            out.append(text(x, y + radius + 16, signal, 's'))
    legend = ((62, 2, 'Channel 2: LENZ encoder'), (268, 1, 'Channel 1: reference encoder'), (500, 0, 'Not used for encoder'))
    for x, channel, label in legend:
        out.append(f'<circle class="c{channel}" cx="{x}" cy="347" r="7"/>')
        out.append(text(x + 16, 347, label, 'k'))
    return out + ['</svg>']


def main():
    """Write all diagrams."""
    files = {diagram['file']: wiring_svg(diagram) for diagram in DIAGRAMS}
    files['flashtool_pinout.svg'] = pinout_svg()
    for name, lines in files.items():
        (OUT_DIR / name).write_text('\n'.join(lines) + '\n', encoding='utf-8')
        print(f'Generated {OUT_DIR / name}')


if __name__ == '__main__':
    main()
