#!/usr/bin/env python3
"""MCP server exposing Isaac Sim tools to Claude."""
import pathlib
import socket
import subprocess
import sys
import time

# Ensure sibling scripts are importable when run as __main__
sys.path.insert(0, str(pathlib.Path(__file__).parent))

from mcp.server.fastmcp import FastMCP, Image
from isaac_send import send_code
from isaac_console import latest_log, read_log_entries, LOG_BASE_DIR

mcp = FastMCP("isaac-sim")

# Byte offset into the latest log file recorded before the last code execution.
# Used by get_isaac_console to return only new entries.
_last_run_log_offset: int = 0

# Log directory queried from Isaac Sim via carb.settings after first execution.
# None until populated; falls back to glob-based detection when unset.
_cached_log_dir: pathlib.Path | None = None

# Path of the most recent image captured by capture_isaac_viewport or
# capture_isaac_window. Used as the default target for request_user_annotation.
_last_captured_image_path: str | None = None


def _try_cache_log_dir(host: str, port: int) -> None:
    """Query Isaac Sim for its log directory and cache it for this session."""
    global _cached_log_dir
    if _cached_log_dir is not None:
        return
    try:
        result = send_code(
            host, port,
            "import carb.settings\nprint(carb.settings.get_settings().get('/log/file'))",
            5.0,
        )
        p = pathlib.Path(result.strip()).parent
        if p.is_dir():
            _cached_log_dir = p
    except (OSError, RuntimeError):
        pass


def _log_file_offset(log_file: pathlib.Path) -> int:
    """Return the current end-of-file byte offset for log_file."""
    try:
        return log_file.stat().st_size
    except OSError:
        return 0


@mcp.tool()
def check_isaac_connection(
    host: str = "127.0.0.1",
    port: int = 8226,
) -> str:
    """Check whether Isaac Sim's VS Code executor is reachable on host:port."""
    try:
        with socket.create_connection((host, port), timeout=0.5):
            pass
        return f"Isaac Sim is reachable at {host}:{port}"
    except ConnectionRefusedError:
        return f"Isaac Sim is NOT reachable at {host}:{port} — connection refused"
    except OSError as exc:
        return f"Isaac Sim is NOT reachable at {host}:{port} — {exc}"


@mcp.tool()
def execute_isaac_code(
    code: str,
    host: str = "127.0.0.1",
    port: int = 8226,
    timeout: float = 10.0,
) -> str:
    """Execute Python code inside Isaac Sim and return the output.

    Checks connectivity first; snapshots the log file offset before running so
    that get_isaac_console(since_last_run=True) returns only new log entries.

    timeout: seconds to wait for Isaac Sim to finish and respond.
    Increase for long-running operations such as loading a USD stage,
    running a simulation loop, or training steps (e.g. 60–120s).
    """
    global _last_run_log_offset

    # Connectivity check
    status = check_isaac_connection(host=host, port=port)
    if "NOT reachable" in status:
        return status

    # Resolve log directory before snapshotting offset so the first run
    # uses the exact path from Isaac Sim rather than the glob fallback.
    _try_cache_log_dir(host, port)

    # Snapshot log offset before execution
    try:
        log_file = latest_log(_cached_log_dir or LOG_BASE_DIR)
        _last_run_log_offset = _log_file_offset(log_file)
    except FileNotFoundError:
        # No log files yet — offset stays at 0
        _last_run_log_offset = 0

    # Send code and return result
    try:
        return send_code(host, port, code, timeout)
    except OSError as exc:
        return f"Connection error: {exc}"
    except RuntimeError as exc:
        return str(exc)


@mcp.tool()
def get_isaac_console_errors_warnings(
    errors_only: bool = False,
    count: int = 50,
    since_last_run: bool = True,
    since: str | None = None,
) -> str:
    """Return warning/error lines from the latest Isaac Sim log file.

    Filtering priority (first match wins):
    1. ``since`` — ISO-8601 timestamp string (e.g. "2026-02-26T16:43:09Z").
       Scans the full log and returns only entries at or after that time.
       Overrides since_last_run when provided.
    2. ``since_last_run=True`` (default) — returns only lines written after
       the most recent execute_isaac_code call (byte-offset based).
    3. ``since_last_run=False`` — returns all historical entries.
    """
    try:
        log_file = latest_log(_cached_log_dir or LOG_BASE_DIR)
    except FileNotFoundError as exc:
        return str(exc)

    if since is not None:
        lines, _ = read_log_entries(
            log_file, errors_only=errors_only, count=count, since=since
        )
        scope = f"since {since}"
    else:
        from_offset = _last_run_log_offset if since_last_run else 0
        lines, _ = read_log_entries(
            log_file, errors_only=errors_only, count=count, from_offset=from_offset
        )
        scope = "since last run" if since_last_run else "total"

    label = "error" if errors_only else "warning/error"
    header = f"[{log_file.name}]  {len(lines)} {label} messages ({scope})\n"
    if not lines:
        return header + "(none)"
    return header + "\n".join(lines)


@mcp.tool()
def capture_isaac_viewport(
    camera_position: list[float] | None = None,
    camera_target: list[float] | None = None,
    host: str = "127.0.0.1",
    port: int = 8226,
    timeout: float = 30.0,
) -> Image:
    """Capture the Isaac Sim viewport and return it as an image.

    Optionally reposition the viewport camera before capturing:
      camera_position: [x, y, z] world position of the camera
      camera_target:   [x, y, z] point the camera looks at
    If either is omitted, the current viewport camera pose is used.
    """
    output_path = "/tmp/isaac_mcp_capture.png"

    # Build optional camera repositioning block
    if camera_position is not None and camera_target is not None:
        cx, cy, cz = camera_position
        tx, ty, tz = camera_target
        camera_block = (
            f"    from omni.isaac.core.utils.viewports import set_camera_view\n"
            f"    set_camera_view(\n"
            f"        eye=np.array([{cx}, {cy}, {cz}]),\n"
            f"        target=np.array([{tx}, {ty}, {tz}]),\n"
            f"        camera_prim_path='/OmniverseKit_Persp',\n"
            f"    )\n"
        )
    else:
        camera_block = ""

    code = (
        "import asyncio, os, numpy as np\n"
        f"_OUTPUT_PATH = {output_path!r}\n"
        "\n"
        "async def _capture():\n"
        f"{camera_block}"
        "    from omni.kit.viewport.utility import capture_viewport_to_file, get_active_viewport\n"
        "    if os.path.exists(_OUTPUT_PATH):\n"
        "        os.remove(_OUTPUT_PATH)\n"
        "    vp = get_active_viewport()\n"
        "    cap = capture_viewport_to_file(vp, _OUTPUT_PATH)\n"
        "    await cap.wait_for_result(completion_frames=10)\n"
        "    print(f'CAPTURE_DONE:{_OUTPUT_PATH}')\n"
        "\n"
        "asyncio.ensure_future(_capture())\n"
        "print('CAPTURE_INITIATED')\n"
    )

    # Connectivity check
    status = check_isaac_connection(host=host, port=port)
    if "NOT reachable" in status:
        raise RuntimeError(status)

    try:
        send_code(host, port, code, timeout=10.0)
    except (OSError, RuntimeError) as exc:
        raise RuntimeError(f"Failed to send capture code: {exc}") from exc

    # Poll for the output file
    output_file = pathlib.Path(output_path)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if output_file.exists() and output_file.stat().st_size > 0:
            global _last_captured_image_path
            _last_captured_image_path = output_path
            png_bytes = output_file.read_bytes()
            return Image(data=png_bytes, format="png")
        time.sleep(0.5)

    raise RuntimeError(
        f"Viewport capture timed out after {timeout}s — "
        f"{output_path} was not written in time."
    )


@mcp.tool()
def capture_isaac_window(
    window_pattern: str = "Isaac Sim",
    output_path: str = "/tmp/isaac_mcp_window_capture.png",
) -> Image:
    """Capture the full Isaac Sim OS window (not just the 3D viewport).

    Useful to see menus, panels, timeline, property editors and the full UI.
    Requires xdotool and scrot to be installed on the system.

    window_pattern: window title substring to match (default: 'Isaac Sim')
    output_path:    where to save the PNG
    """
    global _last_captured_image_path
    from isaac_capture import capture_isaac_window as _capture

    _capture(output_path, window_pattern)
    _last_captured_image_path = output_path
    png_bytes = pathlib.Path(output_path).read_bytes()
    return Image(data=png_bytes, format="png")


@mcp.tool()
def request_user_annotation(
    prompt: str,
    image_path: str | None = None,
) -> Image:
    """Open an annotation window so the user can draw on the last captured image.

    Returns the annotated image after the user clicks Done.
    Raises an error if the user closes the window without annotating.

    prompt:     question or instruction shown above the image
                (e.g. "Please circle the object you want me to move")
    image_path: path to the image to annotate; defaults to the last image
                captured by capture_isaac_viewport or capture_isaac_window
    """
    src = image_path or _last_captured_image_path
    if src is None:
        raise RuntimeError(
            "No image available to annotate. "
            "Call capture_isaac_viewport() or capture_isaac_window() first, "
            "or provide image_path explicitly."
        )
    if not pathlib.Path(src).exists():
        raise RuntimeError(f"Image file not found: {src}")

    dest = "/tmp/isaac_mcp_annotated.png"
    script = str(pathlib.Path(__file__).parent / "isaac_annotate.py")

    proc = subprocess.run(
        [sys.executable, script, "--image", src, "--prompt", prompt, "--output", dest],
        check=False,
    )

    if proc.returncode != 0:
        raise RuntimeError(
            "Annotation cancelled — the user closed the window without clicking Done."
        )

    annotated = pathlib.Path(dest)
    if not annotated.exists() or annotated.stat().st_size == 0:
        raise RuntimeError(
            f"Annotation output not found at {dest} after the tool exited."
        )

    return Image(data=annotated.read_bytes(), format="png")


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
