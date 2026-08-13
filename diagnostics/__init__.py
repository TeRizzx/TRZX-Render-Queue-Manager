"""
diagnostics/
--------------
Queue Diagnostics (Pre-flight Check) subsystem.

This package inspects every queued render job - Blender executable,
.blend file integrity, output path, linked assets, render settings, and
host hardware - before the queue is allowed to render, and reports the
findings as a professional pass/warn/fail checklist.
"""
