---
name: aftereffects-render
description: Inspect, queue, configure, and control After Effects render queue items and output modules, or export one verified preview frame as PNG.
license: MIT
compatibility: "After Effects CEP/ExtendScript; dcc-mcp-core >=0.22.2,<1.0.0"
allowed-tools: Python
metadata:
  dcc-mcp:
    dcc: aftereffects
    version: "0.1.0"
    layer: domain
    stage: render
    search-hint: "after effects render queue output module template media encoder preview frame png"
    tags: "adobe,aftereffects,render,output,preview,png"
    tools: tools.yaml
---

# After Effects Render Queue

Inspect the queue before changing templates or output paths. Rendering and AME
queue operations may block and should be invoked only after outputs are set.

Use `save_frame_png` for a single preview frame: pass an exact composition item
ID, a zero-based frame offset, and a new absolute `.png` path. It waits for and
validates the complete file, does not use the render queue, and returns the raw
frame by default.
