---
name: aftereffects-layers
description: Inspect and edit After Effects compositions, layers, transforms, text, effects, masks, and keyframes through typed adobepy facades.
license: MIT
compatibility: "After Effects CEP/ExtendScript; dcc-mcp-core >=0.22.2,<1.0.0"
allowed-tools: Python
metadata:
  dcc-mcp:
    dcc: aftereffects
    version: "0.1.0"
    layer: domain
    stage: scene
    search-hint: "after effects composition layers text transform keyframes effects masks"
    tags: "adobe,aftereffects,composition,layers,animation"
    tools: tools.yaml
---

# After Effects Layers

Use typed layer tools for ordinary work. Inspect before mutation, then verify
the returned layer. Only tools with `composition` and `layer` selectors accept
an index or exact name in place of an ID.

## Font discovery and text style

Use `list_fonts` to query AE's own available and missing/substituted fonts
(AE 24.0+); use an available `postScriptName` for style edits.
For `update_layer`, omit `text` and provide non-empty `text_properties` to
preserve text, including each Source Text key. For example:
`{"composition":12,"layer":34,"text_properties":{"fontSize":42,"fillColor":[1,0,0]}}`.
The SDK requires AdobePy 0.19's matching CEP style capability; the result
includes the native verified text and per-key values. Explicit `text: ""`
still clears text. Empty styling alone does not edit text. Locked text,
expressions, unsupported mixed ranges, and unavailable fonts are refused.
After a failed write/readback, inspect before retrying; later mixed operations
are not an atomic transaction.

## Transform keyframes

Use `get_transform_keyframes` and `set_transform_keyframes` with the exact
`composition_id` and `layer_id` from inspection. Both return the actual keys
for `property_name`, including times in seconds, values, interpolation and ease.
The write tool accepts one edit per time and preserves unrelated keys.

For example, write `opacity` with `keyframes` set to
`[{"time":0,"value":0},{"time":1,"value":100,"outInterpolation":"HOLD"}]`.
Then pass `[{"time":0,"outEase":{"speed":0,"influence":65}}]` to adjust only
the first key's outgoing curve. Ease implies `BEZIER` on that side unless
overridden by `interpolation` or a more specific side setting. Spatial position
uses one ease entry. For scale, use one ease object or one entry per component.

Use a matching AdobePy CEP bridge with `layer.getKeyframes` and, for curves,
`layer.setKeyframesWithOptions`. Writing values can retime roving keys. Write
values first and use the returned times for curve edits. After a failed or
timed-out write, inspect the keys before retrying.
## Layer structure

Use the positive IDs from `inspect_composition` for these two tools. They require
stable IDs and never select a target by index, name or current selection.

- `create_structure_layer` takes `composition_id` and a `layer_type` of `"null"`,
  `"camera"`, `"light"` or `"shape"`. Shapes start empty. A null can take a
  `duration` in seconds. Cameras and lights default to the composition center
  unless given a `center_point` of `[x, y]` in pixels.
- `update_layer_structure` takes `composition_id` and `layer_id`. Set
  `three_d_layer` to switch dimensions, except for cameras and lights. Pass a
  same-composition `parent_id` to parent the layer, omit it to keep the current
  parent, or pass JSON `null` to detach. Locked layers stay locked.

If creation times out or naming fails, a layer may already exist. Compare the
current IDs with the pre-call IDs before retrying. After a failed update,
inspect the layer for partially applied changes.
