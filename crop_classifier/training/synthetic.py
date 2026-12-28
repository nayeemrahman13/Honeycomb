"""Synthetic crop generation for classifier training.

The generator is deliberately simple and deterministic-seeded. It does not try
to be beautiful; it covers the visual failure modes of circled screenshots:
loose margins, partial gridlines, low contrast, anti-aliasing, dark mode,
rotation, JPEG artifacts, pen strokes and several objects in one crop.
"""

import io
import math
import random
import textwrap

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

WORDS = (
    "the system shows how energy moves through each layer while pressure and temperature change over time "
    "readers compare evidence across rows columns and examples before drawing a conclusion about the mechanism "
    "a careful explanation uses the actual values visible on the page rather than inventing a broad claim"
).split()
TOPICS = ["growth", "revenue", "latency", "reaction", "velocity", "risk", "score", "mass", "signal", "cost"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct"]


def font(size, bold=False, mono=False, serif=False):
    candidates = []
    if mono:
        candidates = ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"]
    elif serif:
        candidates = ["/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"]
    else:
        candidates = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    candidates.append("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=size)
        except Exception:
            pass
    return ImageFont.load_default()


def paper(rng, w, h, dark=False):
    if dark:
        color = rng.choice([(24, 27, 32), (31, 34, 39), (18, 20, 24)])
    else:
        color = rng.choice([(255, 255, 255), (252, 252, 250), (247, 248, 250), (250, 247, 240)])
    img = Image.new("RGB", (w, h), color)
    return img


def ink_color(rng, dark=False):
    if dark:
        return rng.choice([(225, 228, 232), (210, 214, 220), (190, 198, 210)])
    return rng.choice([(20, 23, 28), (35, 38, 42), (45, 50, 58), (20, 45, 80)])


def sentence_words(rng, n):
    return " ".join(rng.choice(WORDS) for _ in range(n))


def augment(img, rng):
    # Mild screen/photo/crop variation. Geometry stays small because these are
    # screenshots, not camera scans, but real circles are rarely pixel-perfect.
    if rng.random() < 0.28:
        img = img.rotate(rng.uniform(-1.8, 1.8), resample=Image.Resampling.BICUBIC, expand=False, fillcolor=img.getpixel((0, 0)))
    if rng.random() < 0.25:
        img = Image.eval(img, lambda x: max(0, min(255, int(x * rng.uniform(0.92, 1.06) + rng.uniform(-5, 5)))))
    if rng.random() < 0.16:
        arr = np.asarray(img).astype(np.int16)
        noise = np.random.default_rng(rng.randrange(1 << 30)).normal(0, rng.uniform(1.0, 3.5), arr.shape)
        img = Image.fromarray(np.clip(arr + noise, 0, 255).astype(np.uint8), "RGB")
    if rng.random() < 0.15:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=rng.randint(55, 88))
        buf.seek(0)
        img = Image.open(buf).convert("RGB")
    if rng.random() < 0.08:
        img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.15, 0.55)))
    return img


def make_text(rng):
    dark = rng.random() < 0.12
    w = rng.randint(360, 760)
    lines = rng.randint(4, 11)
    size = rng.randint(15, 27)
    line_h = int(size * rng.uniform(1.25, 1.65))
    h = max(130, int(lines * line_h + rng.randint(24, 64)))
    img = paper(rng, w, h, dark)
    d = ImageDraw.Draw(img)
    x = rng.randint(18, 45)
    y = rng.randint(14, 32)
    f = font(size, serif=rng.random() < 0.35)
    color = ink_color(rng, dark)
    max_chars = max(24, int((w - 2 * x) / (size * 0.48)))
    text = sentence_words(rng, lines * max_chars // 2)
    for line in textwrap.wrap(text, max_chars)[:lines]:
        d.text((x + rng.randint(-2, 2), y), line, font=f, fill=color)
        y += line_h
    if rng.random() < 0.18:
        # A heading or emphasized first line makes prose less template-like.
        d.text((x, 4), rng.choice(TOPICS).title() + " overview", font=font(size + 4, bold=True), fill=color)
    return augment(img, rng)


def make_table(rng):
    dark = rng.random() < 0.08
    rows = rng.randint(4, 10)
    cols = rng.randint(3, 6)
    cw = rng.randint(80, 150)
    rh = rng.randint(26, 46)
    w = cols * cw + rng.randint(35, 90)
    h = rows * rh + rng.randint(35, 80)
    x0 = rng.randint(12, 35)
    y0 = rng.randint(12, 32)
    img = paper(rng, w, h, dark)
    d = ImageDraw.Draw(img)
    fg = ink_color(rng, dark)
    muted = (105, 112, 120) if not dark else (145, 152, 160)
    fs = rng.randint(12, 20)
    f = font(fs)
    hf = font(fs, bold=True)
    grid = rng.random() < 0.72
    header_fill = None
    if rng.random() < 0.4:
        header_fill = (232, 238, 245) if not dark else (45, 52, 62)
        d.rectangle((x0, y0, x0 + cols * cw, y0 + rh), fill=header_fill)
    for c in range(cols):
        for r in range(rows):
            x = x0 + c * cw
            y = y0 + r * rh
            if r == 0:
                txt = rng.choice(["Year", "Group", "Metric", "Value", "Rate", "Total", rng.choice(MONTHS)])
                ff = hf
            elif c == 0:
                txt = rng.choice(TOPICS).title() + " " + str(r)
                ff = f
            else:
                if rng.random() < 0.72:
                    txt = ("%0.1f" % rng.uniform(0.2, 980)).rstrip("0").rstrip(".")
                    if rng.random() < 0.28:
                        txt += rng.choice(["%", "ms", "M", "x"])
                else:
                    txt = rng.choice(TOPICS)
                ff = f
            d.text((x + rng.randint(5, 12), y + rh * 0.25), txt, font=ff, fill=fg)
    if grid:
        line = (165, 172, 180) if not dark else (80, 88, 98)
        width = 1 if rng.random() < 0.9 else 2
        for c in range(cols + 1):
            x = x0 + c * cw
            d.line((x, y0, x, y0 + rows * rh), fill=line, width=width)
        for r in range(rows + 1):
            y = y0 + r * rh
            d.line((x0, y, x0 + cols * cw, y), fill=line, width=width)
    else:
        # Borderless financial-table style: whitespace and rules only under headers.
        line = (150, 155, 160) if not dark else (90, 96, 105)
        d.line((x0, y0 + rh, x0 + cols * cw, y0 + rh), fill=line, width=1)
        if rng.random() < 0.5:
            d.line((x0, y0 + rows * rh, x0 + cols * cw, y0 + rows * rh), fill=line, width=1)
    return augment(img, rng)


def matplotlib_image(figsize, draw_fn, rng):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=figsize, dpi=rng.randint(90, 150))
    draw_fn(ax)
    buf = io.BytesIO()
    fig.tight_layout(pad=0.6)
    fig.savefig(buf, format="png", facecolor=fig.get_facecolor())
    plt.close(fig)
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def make_chart(rng):
    kind = rng.choice(["line", "bar", "scatter", "pie", "area"])
    dark = rng.random() < 0.08
    xs = np.arange(rng.randint(5, 12))
    series_rng = np.random.default_rng(rng.randrange(1 << 30))
    noise_rng = np.random.default_rng(rng.randrange(1 << 30))
    series = np.cumsum(series_rng.normal(0.4, 1.0, len(xs))) + rng.uniform(2, 8)
    def draw(ax):
        ax.set_facecolor("#20232a" if dark else "white")
        color = rng.choice(["#2563eb", "#dc2626", "#059669", "#7c3aed", "#ea580c"])
        if kind == "line":
            ax.plot(xs, series, color=color, linewidth=rng.uniform(1.5, 3.0), marker=rng.choice([None, "o", "s"]))
            if rng.random() < 0.55:
                ax.plot(xs, series * rng.uniform(0.65, 1.2) + rng.uniform(-1, 1), color="#64748b", linewidth=1.5)
        elif kind == "bar":
            ax.bar(xs, np.abs(series), color=color)
        elif kind == "scatter":
            ax.scatter(xs + rng.random(), series + noise_rng.normal(0, 0.5, len(xs)), s=rng.randint(15, 55), color=color)
        elif kind == "pie":
            vals = np.abs(series[:rng.randint(4, 7)])
            ax.pie(vals, labels=MONTHS[:len(vals)], autopct="%1.0f%%")
        else:
            ax.fill_between(xs, np.abs(series), color=color, alpha=0.45)
            ax.plot(xs, np.abs(series), color=color)
        if kind != "pie":
            ax.grid(rng.random() < 0.75, alpha=0.25)
            ax.set_xlabel(rng.choice(["time", "trial", "month", "input"]))
            ax.set_ylabel(rng.choice(TOPICS))
            ax.tick_params(labelsize=rng.randint(7, 11))
            if rng.random() < 0.45:
                ax.set_title(rng.choice(TOPICS).title() + " over time")
    img = matplotlib_image((rng.uniform(3.2, 6.4), rng.uniform(2.2, 4.5)), draw, rng)
    return augment(img, rng)


def make_equation(rng):
    forms = [
        r"$y = mx + b$", r"$x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}$", r"$E=mc^2$",
        r"$\int_0^1 x^2\,dx=\frac{1}{3}$", r"$a^2+b^2=c^2$",
        r"$\frac{d}{dx}\sin(x)=\cos(x)$", r"$\sum_{i=1}^{n} i=\frac{n(n+1)}{2}$",
        r"$\nabla\cdot\mathbf{E}=\frac{\rho}{\epsilon_0}$", r"$pV=nRT$",
        r"$f'(x)=\lim_{h\to0}\frac{f(x+h)-f(x)}{h}$",
    ]
    expr = rng.choice(forms)
    lines = rng.randint(1, 3)
    dark = rng.random() < 0.05
    def draw(ax):
        ax.axis("off")
        ax.set_facecolor("#20232a" if dark else "white")
        color = "#e5e7eb" if dark else "#111827"
        size = rng.randint(17, 30)
        y = 0.75
        for i in range(lines):
            use = expr if i == 0 else rng.choice(forms)
            ax.text(0.5, y, use, ha="center", va="center", fontsize=size, color=color)
            y -= 0.32
    img = matplotlib_image((rng.uniform(2.6, 6.5), rng.uniform(0.8, 2.3)), draw, rng)
    return augment(pad_crop(img, rng), rng)


def pad_crop(img, rng):
    w, h = img.size
    px = rng.randint(10, 45)
    py = rng.randint(8, 35)
    bg = img.getpixel((0, 0))
    out = Image.new("RGB", (w + 2 * px, h + 2 * py), bg)
    out.paste(img, (px, py))
    return out


def make_diagram(rng):
    dark = rng.random() < 0.07
    w = rng.randint(390, 760)
    h = rng.randint(240, 520)
    img = paper(rng, w, h, dark)
    d = ImageDraw.Draw(img)
    fg = ink_color(rng, dark)
    accent = rng.choice([(37, 99, 235), (5, 150, 105), (220, 80, 60), (124, 58, 237)])
    kind = rng.choice(["flow", "network", "geometry", "layers"])
    fs = rng.randint(12, 19)
    f = font(fs)
    if kind == "flow":
        n = rng.randint(3, 5)
        xs = np.linspace(70, w - 70, n)
        y = h * rng.uniform(0.38, 0.58)
        centers = []
        for i, x in enumerate(xs):
            bw = rng.randint(70, 115); bh = rng.randint(36, 66)
            shape = rng.choice(["rect", "ellipse", "round"])
            box = (x - bw / 2, y - bh / 2, x + bw / 2, y + bh / 2)
            if shape == "ellipse": d.ellipse(box, outline=fg, width=2)
            elif shape == "round": d.rounded_rectangle(box, radius=12, outline=fg, width=2)
            else: d.rectangle(box, outline=fg, width=2)
            d.text((x - bw * 0.28, y - fs * 0.55), rng.choice(TOPICS).title(), font=f, fill=fg)
            centers.append((x, y, bw))
        for i in range(n - 1):
            x1, y1, bw1 = centers[i]; x2, y2, bw2 = centers[i + 1]
            sx = x1 + bw1 / 2; ex = x2 - bw2 / 2
            d.line((sx, y1, ex, y2), fill=accent, width=2)
            d.polygon([(ex, y2), (ex - 9, y2 - 5), (ex - 9, y2 + 5)], fill=accent)
    elif kind == "network":
        n = rng.randint(4, 8)
        cx, cy = w / 2, h / 2
        pts = []
        for i in range(n):
            ang = 2 * math.pi * i / n + rng.uniform(-0.2, 0.2)
            rad = min(w, h) * rng.uniform(0.23, 0.39)
            pts.append((cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
        for i in range(n):
            for j in range(i + 1, n):
                if rng.random() < 0.34:
                    d.line((pts[i], pts[j]), fill=accent, width=1)
        for x, y in pts:
            r = rng.randint(15, 30)
            d.ellipse((x-r, y-r, x+r, y+r), fill=(245, 248, 252) if not dark else (35, 39, 46), outline=fg, width=2)
            d.text((x-5, y-7), rng.choice("ABCDE"), font=f, fill=fg)
    elif kind == "layers":
        n = rng.randint(3, 6)
        top = rng.randint(35, 70)
        bottom = h - rng.randint(25, 55)
        for i in range(n):
            y0 = top + i * (bottom - top) / n
            y1 = top + (i + 0.88) * (bottom - top) / n
            col = tuple(max(0, min(255, c + rng.randint(-12, 12))) for c in accent)
            d.rectangle((55, y0, w - 55, y1), fill=col if rng.random() < 0.18 else None, outline=fg, width=2)
            d.text((70, (y0+y1)/2-8), rng.choice(TOPICS).title() + " layer", font=f, fill=fg)
    else:
        cx, cy = w * 0.48, h * 0.52
        r = min(w, h) * rng.uniform(0.2, 0.32)
        d.ellipse((cx-r, cy-r, cx+r, cy+r), outline=fg, width=2)
        for a in (0, math.pi/2, rng.uniform(0.4, 1.3)):
            x2 = cx + math.cos(a) * r; y2 = cy + math.sin(a) * r
            d.line((cx, cy, x2, y2), fill=accent, width=2)
        d.text((cx+r*0.35, cy-r*0.35), "θ", font=font(fs+7), fill=fg)
        d.text((cx+5, cy+5), "O", font=f, fill=fg)
    if rng.random() < 0.5:
        d.text((18, h-30), sentence_words(rng, rng.randint(3, 7)), font=font(max(10, fs-2)), fill=fg)
    return augment(img, rng)


def bezier_points(p0, p1, p2, n=25):
    pts = []
    for i in range(n):
        t = i / (n - 1)
        x = (1-t)**2*p0[0] + 2*(1-t)*t*p1[0] + t*t*p2[0]
        y = (1-t)**2*p0[1] + 2*(1-t)*t*p1[1] + t*t*p2[1]
        pts.append((x, y))
    return pts


def make_ink(rng):
    w = rng.randint(280, 650)
    h = rng.randint(170, 470)
    img = paper(rng, w, h, dark=False)
    d = ImageDraw.Draw(img)
    color = rng.choice([(25, 55, 170), (190, 30, 35), (20, 120, 80), (40, 40, 45), (130, 55, 170)])
    width = rng.randint(2, 6)
    for _ in range(rng.randint(1, 4)):
        kind = rng.choice(["curve", "circle", "arrow", "underline", "scribble"])
        if kind == "circle":
            cx, cy = rng.randint(w//4, 3*w//4), rng.randint(h//4, 3*h//4)
            rx, ry = rng.randint(25, w//4), rng.randint(18, h//4)
            pts = []
            for i in range(50):
                a = 2*math.pi*i/49
                pts.append((cx + math.cos(a)*rx*rng.uniform(0.97, 1.03), cy + math.sin(a)*ry*rng.uniform(0.97, 1.03)))
            d.line(pts, fill=color, width=width, joint="curve")
        elif kind == "arrow":
            x1, y1 = rng.randint(20, w//2), rng.randint(25, h-25)
            x2, y2 = rng.randint(w//2, w-20), rng.randint(25, h-25)
            mid = ((x1+x2)/2 + rng.randint(-45, 45), (y1+y2)/2 + rng.randint(-35, 35))
            pts = bezier_points((x1, y1), mid, (x2, y2))
            d.line(pts, fill=color, width=width, joint="curve")
            ang = math.atan2(y2-mid[1], x2-mid[0])
            for da in (2.55, -2.55):
                d.line((x2, y2, x2-math.cos(ang+da)*18, y2-math.sin(ang+da)*18), fill=color, width=width)
        elif kind == "underline":
            y = rng.randint(h//3, h-25)
            pts = [(x, y + math.sin(x/18)*rng.uniform(1, 4) + rng.uniform(-1, 1)) for x in range(rng.randint(15, 45), rng.randint(w-45, w-12), 5)]
            d.line(pts, fill=color, width=width)
        elif kind == "scribble":
            x = rng.randint(30, w-90); y = rng.randint(30, h-70)
            pts = []
            for i in range(rng.randint(18, 45)):
                x += rng.randint(-18, 22); y += rng.randint(-12, 14)
                x = max(12, min(w-12, x)); y = max(12, min(h-12, y))
                pts.append((x, y))
            d.line(pts, fill=color, width=width, joint="curve")
        else:
            p0 = (rng.randint(10, w//3), rng.randint(15, h-15))
            p1 = (rng.randint(w//4, 3*w//4), rng.randint(5, h-5))
            p2 = (rng.randint(2*w//3, w-10), rng.randint(15, h-15))
            d.line(bezier_points(p0, p1, p2), fill=color, width=width, joint="curve")
    if rng.random() < 0.25:
        # Handwritten-ish short annotation.
        d.text((rng.randint(20, w-100), rng.randint(15, h-40)), rng.choice(["why?", "check", "important", "no", "yes"]), font=font(rng.randint(18, 30), serif=True), fill=color)
    return augment(img, rng)


def horizontal_stack(imgs, rng, bg=(255, 255, 255)):
    gap = rng.randint(12, 34)
    h = max(i.size[1] for i in imgs)
    w = sum(i.size[0] for i in imgs) + gap * (len(imgs) - 1) + 20
    out = Image.new("RGB", (w, h + 20), bg)
    x = 10
    for img in imgs:
        out.paste(img, (x, 10 + (h - img.size[1]) // 2))
        x += img.size[0] + gap
    return out


def vertical_stack(imgs, rng, bg=(255, 255, 255)):
    gap = rng.randint(10, 28)
    w = max(i.size[0] for i in imgs)
    h = sum(i.size[1] for i in imgs) + gap * (len(imgs) - 1) + 20
    out = Image.new("RGB", (w, h), bg)
    y = 10
    for img in imgs:
        out.paste(img, ((w - img.size[0]) // 2, y))
        y += img.size[1] + gap
    return out


def resize_width(img, width):
    scale = width / img.size[0]
    return img.resize((width, max(1, int(img.size[1] * scale))), Image.Resampling.BILINEAR)


def overlay_simple_ink(img, rng):
    overlay = make_ink(rng).resize((max(1, int(img.size[0]*0.65)), max(1, int(img.size[1]*0.55))), Image.Resampling.BILINEAR)
    arr = np.asarray(img.convert("RGB")).astype(np.float32).copy()
    ii = np.asarray(overlay.convert("RGB")).astype(np.float32)
    x = rng.randint(0, max(0, img.size[0]-overlay.size[0]))
    y = rng.randint(0, max(0, img.size[1]-overlay.size[1]))
    mask = (255 - ii.mean(axis=2)) / 255.0
    alpha = (mask * 0.8)[:, :, None]
    region = arr[y:y+overlay.size[1], x:x+overlay.size[0]]
    region[:] = region*(1-alpha) + ii*alpha
    return Image.fromarray(arr.astype(np.uint8), "RGB")


def make_mixed(rng):
    kind = rng.choice(["text_chart", "table_ink", "equation_text", "diagram_text", "chart_ink", "table_text"])
    if kind == "text_chart":
        chart = resize_width(make_chart(rng), rng.randint(330, 470))
        txt = resize_width(make_text(rng), chart.size[0])
        img = vertical_stack([txt, chart] if rng.random() < 0.5 else [chart, txt], rng)
    elif kind == "table_ink":
        img = overlay_simple_ink(make_table(rng), rng)
    elif kind == "equation_text":
        eq = resize_width(make_equation(rng), rng.randint(340, 520))
        txt = resize_width(make_text(rng), eq.size[0])
        img = vertical_stack([txt, eq] if rng.random() < 0.5 else [eq, txt], rng)
    elif kind == "diagram_text":
        dia = resize_width(make_diagram(rng), rng.randint(380, 560))
        txt = resize_width(make_text(rng), dia.size[0])
        img = vertical_stack([txt, dia] if rng.random() < 0.5 else [dia, txt], rng)
    elif kind == "chart_ink":
        img = overlay_simple_ink(make_chart(rng), rng)
    else:
        table = resize_width(make_table(rng), rng.randint(420, 650))
        txt = resize_width(make_text(rng), table.size[0])
        img = vertical_stack([txt, table] if rng.random() < 0.5 else [table, txt], rng)
    return augment(img, rng)


def generate(label, rng):
    if label == "text": return make_text(rng)
    if label == "table": return make_table(rng)
    if label == "chart": return make_chart(rng)
    if label == "equation": return make_equation(rng)
    if label == "diagram": return make_diagram(rng)
    if label == "ink": return make_ink(rng)
    if label == "mixed": return make_mixed(rng)
    raise ValueError(label)


def add_synthetic(store, split, per_class, rng):
    made = {}
    for label in ["table", "chart", "equation", "diagram", "ink", "text", "mixed"]:
        count = 0
        failures = 0
        while count < per_class and failures < per_class * 3:
            try:
                img = generate(label, rng)
                sid = "syn-%s-%d-%d" % (label, count, rng.randrange(1 << 30))
                if store.save(img, split, label, "synthetic", sid, domain="synthetic"):
                    count += 1
                else:
                    failures += 1
            except Exception:
                failures += 1
        made[label] = count
    return made
