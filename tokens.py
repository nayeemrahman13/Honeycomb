"""Single source of palette & material tokens for Honeycomb's SVG renderers.

Pure stdlib constants only. Imported by ``render.py``, ``iso_bench.py`` and
``iso_rigs_extra.py`` so the card renderer, the isometric rigs and the pure
floating objects all speak the same colours.
"""

# --- Paper, ink & rules -----------------------------------------------------
PAPER_CANVAS = '#F6F4EF'
PAPER_PLATE = '#E8E3D8'          # warm stone plate so #F5F3EE top faces separate
PAPER_PLATE_BORDER = '#CFCABE'
PAPER_PLATE_GRID = '#D6D1C5'
BG_CARD = '#FFFFFF'
BG_SUBTLE = '#EFECE5'
BORDER = '#DDD9CF'
BORDER_STRONG = '#C4BEB1'
INK = '#14130F'
INK_2 = '#4A473F'
INK_3 = '#71706B'
INK_ON_DARK = '#FAF9F6'
PILL_DARK = '#181816'
PILL_DARK_TXT = '#FBFBF9'
SHADOW_INK = INK

# --- Light model (one key light: top-left-front) ---------------------------
KEY_LIGHT = '#FFF8EC'            # warm sheen / rim / ground pool
SHADOW_WARM = '#2A2018'          # never pure black
AO_INK = '#14130F'
STROKE = '#3D3830'               # slightly warmer/softer solid outline

# --- Radii -------------------------------------------------------------------
R_CANVAS = 10
R_CARD = 6
R_BADGE = 4

# --- Theme accents: (primary, secondary, tint, border, text) ----------------
THEME_PALETTE = {
    'thermal':    ('#D94F34', '#2B5C8F', '#FDF1EE', '#F3C4B9', '#9A2D18'),
    'bio':        ('#0F8C8C', '#1C7C54', '#EBF7F7', '#B4DFDF', '#0B5E5E'),
    'mechanical': ('#C97A14', '#2E63F1', '#FDF5E9', '#F0D2A2', '#854D09'),
    'wave':       ('#7B4FD1', '#2B5C8F', '#F4F0FC', '#D4C3F2', '#4E2B96'),
    'electro':    ('#2E63F1', '#C97A14', '#EEF3FE', '#C5D5FB', '#1C3FA8'),
    'compute':    ('#2E63F1', '#7B4FD1', '#EEF3FE', '#C5D5FB', '#1C3FA8'),
    'general':    ('#2E63F1', '#0F8C8C', '#EEF3FE', '#C5D5FB', '#1C3FA8'),
}

# --- Isometric rig themes (7-tuple) -----------------------------------------
# (accent, accent_light, accent_dark, chassis_top, chassis_left, chassis_right, stroke)
_ISO_CHASSIS = ('#F5F3EE', '#DDD9CF', '#B5AFA2', STROKE)
_ISO_BIO_CHASSIS = ('#F3F7F5', '#D6DFDB', '#AEBCB6', STROKE)
ISO_THEMES = {
    'mechanical': ('#C97A14', '#FDF5E9', '#854D09') + _ISO_CHASSIS,
    'thermal':    ('#D94F34', '#FDF1EE', '#9A2D18') + _ISO_CHASSIS,
    'wave':       ('#7B4FD1', '#F4F0FC', '#4E2B96') + _ISO_CHASSIS,
    'electro':    ('#2E63F1', '#EEF3FE', '#1C3FA8') + _ISO_CHASSIS,
    'bio':        ('#0F8C8C', '#EBF7F7', '#0B5E5E') + _ISO_BIO_CHASSIS,
    'compute':    ('#2E63F1', '#EEF3FE', '#1C3FA8') + _ISO_CHASSIS,
    'general':    ('#2E63F1', '#EEF3FE', '#1C3FA8') + _ISO_CHASSIS,
}

# --- Category badge themes: (fill, stroke, text, dot, label) ----------------
KIND_BADGE = {
    'FLOW':      ('#EEF3FE', '#C5D5FB', '#1C3FA8', '#2E63F1', 'FLOW'),
    'COMPARE':   ('#F4F0FC', '#D4C3F2', '#4E2B96', '#7B4FD1', 'COMPARE'),
    'BRANCH':    ('#EDF7F2', '#B3DFCA', '#104E34', '#1C7C54', 'BRANCH'),
    'CYCLE':     ('#FDF1EE', '#F3C4B9', '#9A2D18', '#D94F34', 'CYCLE'),
    'PARTS':     ('#FDF5E9', '#F0D2A2', '#854D09', '#C97A14', 'PARTS'),
    'MECHANISM': ('#EFECE5', '#C4BEB1', '#14130F', '#4A473F', 'MECHANISM'),
    'STATES':    ('#EBF7F7', '#B4DFDF', '#0B5E5E', '#0F8C8C', 'STATES'),
    'WAVE':      ('#F4F0FC', '#D4C3F2', '#4E2B96', '#7B4FD1', 'WAVE'),
    'CIRCUIT':   ('#FDF5E9', '#F0D2A2', '#854D09', '#C97A14', 'CIRCUIT'),
    'STACK':     ('#EEF3FE', '#C5D5FB', '#1C3FA8', '#2E63F1', 'STACK'),
    'CURVE':     ('#FCEEF3', '#F3C0D2', '#8B1F45', '#C73B6B', 'CURVE'),
}

# --- Meridian 6-swatch categorical palette for PARTS: (accent, tint, text) --
PART_COLORS = (
    ('#2E63F1', '#EEF3FE', '#1C3FA8'),
    ('#0F8C8C', '#EBF7F7', '#0B5E5E'),
    ('#C97A14', '#FDF5E9', '#854D09'),
    ('#D94F34', '#FDF1EE', '#9A2D18'),
    ('#7B4FD1', '#F4F0FC', '#4E2B96'),
    ('#C73B6B', '#FCEEF3', '#8B1F45'),
)

# --- Gauge bar accents (single source: LCD console + telemetry panel agree) --
GAUGE_COLORS = ('#0F8C8C', '#2E63F1', '#C97A14')
