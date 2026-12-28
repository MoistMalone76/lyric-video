"""Karaoke line-window selection (pure logic, shared by the renderers).

karaoke_window(times, t) -> [(index, role), ...] with role in
{"prev", "current", "next"}. The "current" slot is the line being sung;
in a gap (or before the first line) it is the next upcoming line, shown
unsung. After the last line, only that line is returned as "prev" so the
centre stays free for the end card. Empty input returns an empty list.
"""


def karaoke_window(times, t):
    if not times:
        return []
    focus = None
    for i, (start, end) in enumerate(times):
        if start <= t <= end:
            focus = i
            break
    if focus is None:
        if t > times[-1][1]:
            return [(len(times) - 1, "prev")]
        focus = next((i for i, (start, _e) in enumerate(times) if start > t),
                     len(times) - 1)
    out = []
    if focus > 0:
        out.append((focus - 1, "prev"))
    out.append((focus, "current"))
    if focus + 1 < len(times):
        out.append((focus + 1, "next"))
    return out
