"""Explicit local constructor for two-wave superposition.

Explicit A1/A2, wave 2 phase (turns) and cycles compile to one v2 beat for
y = A1*sin(2*pi*cycles*x) + A2*sin(2*pi*(cycles*x + phase)); no detection,
unsupported values raise ValueError. Inputs and sum stay visible on plots
sharing x/y ranges (hence ticks), distinct labels, one slider, truthful
captions; amplitude readout sqrt((A1-A2)^2 + 4*A1*A2*cos^2(pi*phase)).
"""

import decimal
import math

import lesson_contract as lc

_MAX_AMP, _MIN_CYC, _MAX_CYC, _TWO_PI = 5.0, 0.1, 4.0, 2.0 * math.pi


def _fmt(value):
    """Exact float literal for the expression DSL (no exponent, no rounding)."""
    value = float(value)
    if value == 0: return "0"
    text = repr(value)
    text = format(decimal.Decimal(text), "f") if "e" in text or "E" in text else text
    return text.rstrip("0").rstrip(".") if "." in text else text

def _num(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("%s must be a number" % name)
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("%s must be finite" % name)
    return value


def _coef(v):
    return "" if v == 1.0 else _fmt(v) + "*"

def _clip(text, limit):
    text = " ".join(str(text).split())
    if len(text) <= limit: return text
    cut = text[:limit]
    return (cut.rsplit(" ", 1)[0] if text[limit] != " " else cut).rstrip(" ,;:-") or cut

def _axis_bound(peak):
    b = math.ceil(round(peak * 1.1 * 10.0, 9)) / 10.0
    return b + 0.1 if b <= peak else b


def wave_exprs(a1, a2, cycles):
    """Contract-compiled expressions for both waves, their sum and amplitude."""
    k = _fmt(_TWO_PI * cycles)
    wave1 = _coef(a1) + "sin(" + k + "*x)"
    # A turn is a fraction of a period, independent of how many periods
    # fit in this drawing. The amplitude readout uses the same convention.
    wave2 = _coef(a2) + "sin(" + k + "*x+" + _fmt(_TWO_PI) + "*phase)"
    diff_sq, cross = (a1 - a2) * (a1 - a2), 4.0 * a1 * a2
    exprs = {
        "wave1": wave1,
        "wave2": wave2,
        "sum": wave1 + " + " + wave2,
        "amplitude": "sqrt(" + _fmt(diff_sq) + " + " + _fmt(cross)
                     + "*cos(pi*phase)*cos(pi*phase))",
    }
    for key, params in (("wave1", {"x", "phase"}), ("wave2", {"x", "phase"}),
                        ("sum", {"x", "phase"}), ("amplitude", {"phase"})):
        res = lc.compile_expr(exprs[key], params)
        if not res["ok"]:
            raise ValueError("expression rejected by contract: %s (%s)" % (
                exprs[key], "; ".join(e.get("message", "") for e in res["errors"])))
    return exprs


def build_wave_superposition_lesson(a1=1.0, a2=1.0, phase=0.0, cycles=1.0,
                                    subject=None, source_ids=None,
                                    verified_crop=False):
    """Compile explicit two-wave data into one contract-valid complete v2 beat.

    ``a1``/``a2`` in (0, 5], ``phase`` in [0, 1] turns, ``cycles`` in
    [0.1, 4]. Phase supports up to six decimal places. Raises ValueError
    for unsupported values.
    """
    a1, a2 = _num(a1, "a1"), _num(a2, "a2")
    phase, cycles = _num(phase, "phase"), _num(cycles, "cycles")
    if not (0.0 < a1 <= _MAX_AMP and 0.0 < a2 <= _MAX_AMP):
        raise ValueError("amplitudes must be within (0, %s]" % _MAX_AMP)
    if not (0.0 <= phase <= 1.0):
        raise ValueError("phase must be within [0, 1] turns")
    if not (_MIN_CYC <= cycles <= _MAX_CYC):
        raise ValueError("cycles must be within [%s, %s]" % (_MIN_CYC, _MAX_CYC))

    ids = [i for i in (source_ids or []) if isinstance(i, str) and i][:2]
    equal, diff, total = a1 == a2, abs(a1 - a2), a1 + a2
    exprs = wave_exprs(a1, a2, cycles)

    if subject:
        subj = _clip(subject, lc.LIMITS["max_subject"])
    elif equal:
        subj = "Two equal waves and their sum"
    else:
        subj = _clip("Two waves of heights %s and %s and their sum"
                     % (_fmt(a1), _fmt(a2)), lc.LIMITS["max_subject"])

    if equal:
        caption = "In this example, equal waves half a turn apart cancel at every point, so their sum is zero."
    else:
        caption = ("In this example, half a turn apart, the two waves leave a wave "
                   "with amplitude %s that crosses zero." % format(diff, ".6g"))
    # Keep the initial position on the same grid the WebKit range will use.
    # A 1/8 step makes the common quarter- and half-turn cases easy to reach.
    if round(phase, 6) != phase:
        raise ValueError("phase exceeds the supported six decimal places")
    places = max(2, -decimal.Decimal(str(phase)).as_tuple().exponent)
    phase_step = 0.125 if (phase * 8).is_integer() else 10.0 ** -places

    bound = _axis_bound(total)
    x_axis = {"min": 0.0, "max": 1.0,
              "label": "position (cycles)" if cycles == 1.0 else "position"}
    elements = [
        {"t": "plot", "id": "w_in", "x": dict(x_axis),
         "y": {"min": -bound, "max": bound, "label": "wave heights"},
         "curves": [{"expr": exprs["wave1"], "label": "wave 1"},
                    {"expr": exprs["wave2"], "label": "wave 2", "style": "dashed"}]},
        {"t": "plot", "id": "w_sum", "x": dict(x_axis),
         "y": {"min": -bound, "max": bound, "label": "sum height"},
         "curves": [{"expr": exprs["sum"], "label": "sum = wave 1 + wave 2"}]},
    ]
    amp_tok = "{{" + exprs["amplitude"] + "}}"
    beat = {
        "id": "b1", "caption": caption,
        "basis": "illustration",
        "elements": elements,
        "caption_states": [
            {"when": "phase == 0 || phase == 1",
             "text": "Peaks line up. The combined wave reaches amplitude %s." % amp_tok},
            {"when": "abs(phase - 0.5) < 0.001",
             "text": ("Half a turn apart, peaks meet troughs and the waves cancel (amplitude 0)."
                      if equal else
                      "Half a turn apart, peaks meet troughs, leaving amplitude %s." % amp_tok)},
            {"text": "Peaks are offset by {{phase}} turn. The combined wave has amplitude %s." % amp_tok},
        ],
        "interaction": {
            "kind": "drag", "id": "x_phase", "prompt": "Slide wave 2's phase.",
            "param": "phase", "min": 0.0, "max": 1.0, "step": phase_step,
            "start": phase, "unit": " turn",
            "readouts": [{"label": "sum amplitude", "expr": exprs["amplitude"]}],
        },
    }
    if ids:
        beat["sources"] = ids
    claim = ("Two same-frequency sines, A1 = %s and A2 = %s (phase in turns): "
             "sum amplitude is %s in phase and %s at half a turn."
             % (_fmt(a1), _fmt(a2), _fmt(total), _fmt(diff)))
    lesson = {
        "v": 2, "subject": subj, "depth": "relationship", "beats": [beat],
        "claims": [{"beat": "b1", "text": claim, "basis": "background"}],
    }
    if verified_crop:
        lesson["anchor"] = "selection"
    elif ids:
        lesson["anchor"] = ids[0]
    return lesson
