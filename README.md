# Zenbot

A 3-step web-based image hatching tool for the **Dobot MG400** robot arm. Upload an image, tune its tones, generate a hatch toolpath, and draw it on the robot.

## Prerequisites

- Python 3.10+
- [Dobot TCP-IP-4Axis-Python SDK](https://github.com/Dobot-Arm/TCP-IP-4Axis-Python) cloned as a sibling directory:
  ```
  parent/
  ├── TCP-IP-4Axis-Python/   ← Dobot SDK
  └── zenbot/                ← this repo
  ```

## Installation

```bash
git clone <this-repo-url> zenbot
cd zenbot
python -m venv venv
source venv/bin/activate        # macOS/Linux
pip install -r requirements.txt
```

## Usage

```bash
python app.py
```

Open http://localhost:5000 in your browser.

### 3-Step Workflow

1. **Load Image** — Drop or click to upload. The image is resized and converted to grayscale.
2. **Tune & Hatch** — Adjust the tone curve, configure geometry (rectangle or circle), set hatch angle/step/threshold, and generate the toolpath. A preview and segment table appear below.
3. **Draw** — Connect to the MG400, set the center point and Z levels, choose a draw mode (line/rect/circle/hatch), and execute. The robot log and progress bar show real-time status.

All input fields are persisted in localStorage across page reloads.

## Project Structure

```
zenbot/
├── app.py                         # App factory + entry point
├── config.py                      # Constants, SDK path, Dobot imports
├── store.py                       # In-memory session store
├── imaging.py                     # Image processing helpers
├── hatch.py                       # Hatch engine + strategy registry
├── robot.py                       # Robot state + drawing execution
├── routes/
│   ├── web.py                     # GET / (serves the page)
│   ├── api_image.py               # /upload, /api/tune, /api/hatch
│   └── api_robot.py               # /api/robot/* endpoints
├── templates/
│   ├── base.html                  # HTML shell, CSS/JS includes
│   ├── index.html                 # Extends base, includes panels
│   └── panels/
│       ├── panel1_load.html       # Image upload
│       ├── panel2_hatch.html      # Tone curve + geometry + hatch
│       └── panel3_draw.html       # Robot controls + draw
├── static/
│   ├── css/style.css              # All styles
│   └── js/
│       ├── upload.js              # File upload + drag-drop
│       ├── curve_editor.js        # Tone curve canvas interaction
│       ├── hatch.js               # Geometry toggle, hatch generation, preview
│       ├── robot.js               # Connect, draw, stop, polling
│       └── persist.js             # localStorage save/restore
├── examples/
│   └── circle_hatch.py           # Custom strategy example
├── hello_dobot.py                 # Standalone robot test script
├── requirements.txt
└── README.md
```

### Feature Navigation

| Feature | Template | JavaScript | Python |
|---------|----------|------------|--------|
| Image upload | `panel1_load.html` | `upload.js` | `api_image.py` → `/upload` |
| Tone curve | `panel2_hatch.html` | `curve_editor.js` | `api_image.py` → `/api/tune` |
| Hatch generation | `panel2_hatch.html` | `hatch.js` | `hatch.py` + `api_image.py` → `/api/hatch` |
| Robot control | `panel3_draw.html` | `robot.js` | `robot.py` + `api_robot.py` |
| Field persistence | — | `persist.js` | — |

## Extending: Custom Hatch Strategies

Zenbot uses a strategy registry to support pluggable hatch algorithms. The built-in strategy is `"lines"` (parallel lines). You can add your own.

### Creating a Strategy

Create a Python file and use the `@register_strategy` decorator:

```python
# my_strategy.py
from hatch import register_strategy

@register_strategy("my_pattern")
def generate_my_pattern(adjusted, geo_type="rect", step_mm=5,
                        threshold=128, rect_w=200, rect_h=130,
                        offset_mm=0, **kwargs):
    """
    Your custom hatch algorithm.

    Parameters:
        adjusted: numpy grayscale image (h, w) with tone curve applied
        geo_type: "rect" or "circle"
        step_mm: spacing between hatch lines/elements
        threshold: brightness cutoff (0-255), darker = draw
        rect_w, rect_h: geometry dimensions in mm
        offset_mm: boundary offset in mm

    Must return:
        {
            "geometry": {"type": geo_type, "w_mm": ..., "h_mm": ...},
            "segments": [
                {"x1_mm": ..., "y1_mm": ..., "x2_mm": ..., "y2_mm": ..., "pen_down": True/False},
                ...
            ],
            "stats": {
                "total_segments": ...,
                "draw_segments": ...,
                "retract_segments": ...,
            }
        }
    """
    # Your implementation here
    ...
```

### Segment Format

Each segment describes a straight-line move:
- `x1_mm, y1_mm` — start point in mm (origin = bottom-left of geometry)
- `x2_mm, y2_mm` — end point in mm
- `pen_down` — `True` = drawing (pen touches surface), `False` = travel move (pen lifted)

### Using a Custom Strategy

Import your strategy module before generating a hatch:

```python
import my_strategy  # registers the strategy on import
from hatch import generate_hatch

result = generate_hatch(image, strategy="my_pattern", step_mm=3, ...)
```

See `examples/circle_hatch.py` for a complete working example using concentric circles.

## Robot Alarm Reference

| Code | Meaning |
|------|---------|
| 18 | Target position triggers joint limit — reduce rectangle size or move center point |
| 23 | Linear motion point out of working area — the straight-line path crosses an unreachable zone |

When an alarm occurs, the robot beeps with a red LED. The log will show the alarm code. Use `ClearError()` on the dashboard (happens automatically on reconnect) to reset.

## License

MIT
