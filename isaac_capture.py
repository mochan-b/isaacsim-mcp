#!/usr/bin/env python3
"""Desktop-level screenshot of the Isaac Sim OS window using xdotool + scrot."""
import argparse
import subprocess


def capture_isaac_window(output_path: str, window_pattern: str = "Isaac Sim") -> str:
    """Capture the Isaac Sim OS window and save it to output_path.

    Uses xdotool to find the window by name, then scrot to capture it.
    Returns output_path on success; raises RuntimeError on failure.
    """
    # Find window IDs matching pattern
    try:
        result = subprocess.run(
            ["xdotool", "search", "--name", window_pattern],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except FileNotFoundError:
        raise RuntimeError(
            "xdotool not found. Install with: sudo apt install xdotool"
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("xdotool timed out searching for window")

    window_ids = result.stdout.strip().splitlines()
    if not window_ids:
        raise RuntimeError(
            f"No window found matching pattern {window_pattern!r}. "
            "Is Isaac Sim running and visible?"
        )

    wid = window_ids[0]

    # Capture the window with scrot
    try:
        proc = subprocess.run(
            ["scrot", "--window", wid, output_path],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except FileNotFoundError:
        raise RuntimeError(
            "scrot not found. Install with: sudo apt install scrot"
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("scrot timed out capturing window")

    if proc.returncode != 0:
        raise RuntimeError(
            f"scrot failed (exit {proc.returncode}): {proc.stderr.strip()}"
        )

    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Capture the Isaac Sim OS window to a PNG file."
    )
    parser.add_argument(
        "--pattern",
        default="Isaac Sim",
        help="Window name pattern to search for (default: 'Isaac Sim')",
    )
    parser.add_argument(
        "--output",
        default="/tmp/isaac_mcp_window_capture.png",
        help="Output PNG path (default: /tmp/isaac_mcp_window_capture.png)",
    )
    args = parser.parse_args()

    path = capture_isaac_window(args.output, args.pattern)
    print(f"Captured: {path}")


if __name__ == "__main__":
    main()
