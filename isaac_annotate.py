#!/usr/bin/env python3
"""Standalone tkinter annotation GUI for drawing over a screenshot.

Usage:
    python isaac_annotate.py --image PATH --prompt TEXT --output PATH
                             [--brush-size 6] [--color red]

Exit codes:
    0 — user clicked Done; annotated image written to --output
    1 — window closed without Done; no output written
"""
import argparse
import sys
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk


MAX_W = 1400
MAX_H = 900

COLORS = {
    "red": "#FF0000",
    "yellow": "#FFFF00",
    "green": "#00CC00",
    "blue": "#0088FF",
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Annotate an image with freehand drawing.")
    parser.add_argument("--image", required=True, help="Input image path")
    parser.add_argument("--prompt", required=True, help="Instruction shown above the image")
    parser.add_argument("--output", required=True, help="Output annotated image path")
    parser.add_argument("--brush-size", type=int, default=6, help="Initial brush size")
    parser.add_argument("--color", default="red", choices=list(COLORS), help="Initial brush color")
    args = parser.parse_args()

    # Load original image
    orig = Image.open(args.image).convert("RGBA")
    img_w, img_h = orig.size

    # Scale to fit within MAX_W x MAX_H while preserving aspect ratio
    scale = min(MAX_W / img_w, MAX_H / img_h, 1.0)
    disp_w = int(img_w * scale)
    disp_h = int(img_h * scale)

    # Transparent overlay at display size (we draw on this, then scale up to save)
    overlay = Image.new("RGBA", (disp_w, disp_h), (0, 0, 0, 0))
    overlay_draw = ImageDraw.Draw(overlay)

    root = tk.Tk()
    root.title("Annotate Image")
    root.resizable(False, False)

    # ── Prompt label ────────────────────────────────────────────────────────
    prompt_frame = tk.Frame(root, bg="#1a1a2e")
    prompt_frame.pack(fill=tk.X)
    tk.Label(
        prompt_frame,
        text=args.prompt,
        bg="#1a1a2e",
        fg="#e0e0ff",
        font=("Helvetica", 13, "bold"),
        wraplength=disp_w - 20,
        justify=tk.LEFT,
        padx=10,
        pady=8,
    ).pack(anchor=tk.W)

    # ── Canvas ───────────────────────────────────────────────────────────────
    canvas_frame = tk.Frame(root)
    canvas_frame.pack()

    canvas = tk.Canvas(canvas_frame, width=disp_w, height=disp_h, cursor="crosshair")
    canvas.pack()

    display_img = orig.copy().resize((disp_w, disp_h), Image.LANCZOS)
    tk_img = ImageTk.PhotoImage(display_img)
    canvas.create_image(0, 0, anchor=tk.NW, image=tk_img)

    # Overlay layer rendered on top of the base image
    overlay_tk = ImageTk.PhotoImage(overlay)
    canvas_overlay = canvas.create_image(0, 0, anchor=tk.NW, image=overlay_tk)

    # ── Controls ─────────────────────────────────────────────────────────────
    ctrl_frame = tk.Frame(root, pady=6)
    ctrl_frame.pack(fill=tk.X, padx=8)

    state = {
        "color": COLORS[args.color],
        "brush": args.brush_size,
        "last_xy": None,
        "done": False,
    }

    # Color buttons
    tk.Label(ctrl_frame, text="Color:").pack(side=tk.LEFT, padx=(0, 4))
    for name, hex_color in COLORS.items():
        btn = tk.Button(
            ctrl_frame,
            bg=hex_color,
            width=2,
            relief=tk.RAISED,
            command=lambda c=hex_color: state.update(color=c),
        )
        btn.pack(side=tk.LEFT, padx=2)

    # Brush size slider
    tk.Label(ctrl_frame, text="  Brush:").pack(side=tk.LEFT)
    brush_var = tk.IntVar(value=args.brush_size)

    def on_brush_change(val: str) -> None:
        state["brush"] = int(float(val))

    tk.Scale(
        ctrl_frame,
        from_=1,
        to=30,
        orient=tk.HORIZONTAL,
        variable=brush_var,
        command=on_brush_change,
        length=100,
        showvalue=True,
    ).pack(side=tk.LEFT, padx=4)

    def clear_overlay() -> None:
        nonlocal overlay, overlay_draw
        overlay = Image.new("RGBA", (disp_w, disp_h), (0, 0, 0, 0))
        overlay_draw = ImageDraw.Draw(overlay)
        _refresh_overlay()

    def _refresh_overlay() -> None:
        nonlocal overlay_tk
        overlay_tk = ImageTk.PhotoImage(overlay)
        canvas.itemconfig(canvas_overlay, image=overlay_tk)
        canvas.overlay_tk_ref = overlay_tk  # prevent GC

    tk.Button(ctrl_frame, text="Clear", command=clear_overlay).pack(side=tk.LEFT, padx=8)

    def on_done() -> None:
        state["done"] = True
        root.destroy()

    tk.Button(ctrl_frame, text="Done", bg="#4CAF50", fg="white", command=on_done).pack(
        side=tk.RIGHT, padx=8
    )

    # ── Drawing logic ─────────────────────────────────────────────────────────
    def _draw_segment(x0: int, y0: int, x1: int, y1: int) -> None:
        r = state["brush"] // 2
        hex_color = state["color"]
        # Convert hex to RGBA
        r_val = int(hex_color[1:3], 16)
        g_val = int(hex_color[3:5], 16)
        b_val = int(hex_color[5:7], 16)
        fill = (r_val, g_val, b_val, 220)
        overlay_draw.line([(x0, y0), (x1, y1)], fill=fill, width=state["brush"])
        overlay_draw.ellipse([(x1 - r, y1 - r), (x1 + r, y1 + r)], fill=fill)
        _refresh_overlay()
        # Also draw on canvas for immediate feedback
        canvas.create_line(x0, y0, x1, y1, fill=hex_color, width=state["brush"],
                           capstyle=tk.ROUND, smooth=True)

    def on_press(event: tk.Event) -> None:
        state["last_xy"] = (event.x, event.y)

    def on_drag(event: tk.Event) -> None:
        if state["last_xy"] is None:
            return
        x0, y0 = state["last_xy"]
        x1, y1 = event.x, event.y
        _draw_segment(x0, y0, x1, y1)
        state["last_xy"] = (x1, y1)

    def on_release(_event: tk.Event) -> None:
        state["last_xy"] = None

    canvas.bind("<ButtonPress-1>", on_press)
    canvas.bind("<B1-Motion>", on_drag)
    canvas.bind("<ButtonRelease-1>", on_release)

    root.mainloop()

    if not state["done"]:
        sys.exit(1)

    # Composite overlay onto original at full resolution
    overlay_full = overlay.resize((img_w, img_h), Image.LANCZOS)
    result = Image.alpha_composite(orig, overlay_full).convert("RGB")
    result.save(args.output, format="PNG")


if __name__ == "__main__":
    main()
