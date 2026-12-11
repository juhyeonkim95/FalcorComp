# Transient histogram ReSTIR (`TransientHistogramReSTIRInline`)

This render pass renders the same transient histogram as the
[transient histogram path tracer](TransientHistogramPathTracerInline.md), the radiance per unit path
length in each of `timeBin` bins of `[timeMin, timeMax)`, but with ReSTIR. Every pixel keeps one
*reservoir* per bin: a single path whose length falls in that bin, chosen from the pixel's
candidate paths. The reservoirs are then resampled from neighboring pixels (spatial reuse), from
the previous frame (temporal reuse) and, optionally, from the adjacent bins of the same pixel. A
reused path is moved to the new pixel and bin with the *path-length-aware shift mapping* of
[time-gated ReSTIR](../time_gated/TimeGatedReSTIRInline.md), which keeps its length inside the bin.

The scene must be static: the camera may move, and with `isSceneDynamic` the laser too, for example a laser at the
camera (`laserCollocated`) that moves with it.

## Parameters

Histogram:

```{list-table}
:header-rows: 1
:widths: 25 10 65

* - Parameter
  - Type
  - Description
* - `timeMin`, `timeMax`
  - float
  - Path-length range of the histogram. Paths outside `[timeMin, timeMax)` are not recorded, except
    that the `tent` filter's first and last bins reach half a bin beyond it.
    (Default: `9`, `12`)
* - `timeBin`
  - integer
  - Number of bins. Every bin has its own reservoir, so the pass's memory and most of its work grow
    with this; see [Memory](#th-restir-memory). (Default: `64`)
* - `histogramFilter`
  - string
  - The bin filter: `box` (a path counts for the bin that contains its length) or `tent` (a path is
    split between the two bins whose centers are nearest to its length, as in
    [TransientHistogramPathTracerInline](TransientHistogramPathTracerInline.md)). (Default: `box`)
```

Initial sampling, the candidate paths each pixel starts from in every frame:

```{list-table}
:header-rows: 1
:widths: 25 10 65

* - Parameter
  - Type
  - Description
* - `samplesPerPixel`
  - integer
  - Camera paths traced per pixel in each frame. (Default: `128`)
* - `maxBounces`
  - integer
  - Maximum number of surface vertices on a camera path, counting the primary hit. Each vertex
    after the primary hit is connected to the laser spot, and the connection is a candidate for the
    bin its total length falls in. `0` renders no light. (Default: `3`)
* - `useImportanceSampling`
  - boolean
  - Importance-sample the BSDF when extending a camera path. (Default: `true`)
```

Reuse:

```{list-table}
:header-rows: 1
:widths: 25 10 65

* - Parameter
  - Type
  - Description
* - `spatialReuseIteration`
  - integer
  - Rounds of spatial reuse per frame. 0 turns spatial reuse off. (Default: `1`)
* - `spatialReuseNeighborCount`
  - integer
  - Neighbor pixels resampled in each round, each at the same bin. (Default: `5`)
* - `spatialReuseGatherRadius`
  - float
  - Radius, in pixels, within which the neighbors are chosen. (Default: `10`)
* - `useBinReuse`
  - boolean
  - In each spatial round, also resample bins `i - 1` and `i + 1` of the same pixel, shifted by one
    bin width. (Default: `false`)
* - `useTemporalReuse`
  - boolean
  - Resample the previous frame's reservoirs, reprojected with motion vectors when the `mvec`
    input is connected. (Default: `false`)
* - `temporalHistoryLength`
  - float
  - Cap on the history's sample count, in frames of `samplesPerPixel`; 0 ignores the history.
    Must not be negative. (Default: `20`)
* - `isSceneDynamic`
  - boolean
  - Keep the temporal history when the laser moves or changes, re-evaluating the light of the reused paths with the
    new laser, as [time-gated ReSTIR](../time_gated/TimeGatedReSTIRInline.md) does. Temporal reuse then merges inside
    initial sampling. Otherwise any laser change discards the history. In a test with a collocated laser and a moving
    camera (temporal reuse, `area_adaptive` with `avg_grad`, 16,384 frames), the histogram came out 0.6 % low.
    (Default: `false`)
* - `seed`
  - integer
  - Seed of the random numbers in spatial reuse; it advances with every round. (Default: `0`)
```

Shift mapping, as for [time-gated ReSTIR](#restir-shift-mapping):

```{list-table}
:header-rows: 1
:widths: 25 10 65

* - Parameter
  - Type
  - Description
* - `shiftMappingMethod`
  - string
  - The chart on which the reconnection vertex is moved: `no` (naive reuse: the vertex stays
    fixed), `local_tangent`, `barycentric`, `ray_trace`, `area_adaptive`, `ray_trace_chart` or
    `radial`. (Default: `no`)
* - `reconnectionRoughnessThreshold`
  - float
  - A path can reconnect at a segment only if both of its vertices are rougher than this.
    (Default: `0.25`)
* - `reconnectionMinDistance`
  - float
  - A path can reconnect at a segment only if it is longer than this, in scene units. Very short
    segments make the shift nearly singular. (Default: `0`)
* - `gaugeMode`
  - string
  - Fixes the direction the path-length constraint leaves free. `constant`: the vertex moves
    orthogonally to `gaugeAxis`; `grad`: along the path-length gradient at the start; `avg_grad`:
    along the average of the gradients at both ends, where the length changes fastest, so the move
    is as short as possible. `grad` is not symmetric (the reverse shift follows the gradient at the
    other end), so it biases reuse. `radial` ignores it. (Default: `constant`)
* - `gaugeAxis`
  - float pair
  - Chart-space axis for `constant`. `[0, 0]` picks a random axis for every shift.
    (Default: `[1, 0]`)
* - `NewtonMaxIteration`
  - integer
  - Maximum Newton iterations per shift. Fewer are faster but leave more shifts one-way, which
    biases reuse (the Cornell box with temporal reuse, `local_tangent` with `avg_grad`: -0.66 %
    at `5`, -0.52 % at `10` without `shiftReachCheck`). (Default: `10`)
* - `NewtonRelativeTolerance`
  - float
  - Tolerance of the shift solve on the path length, relative to the path-length change of the
    shift, and at least the float32 resolution of the path lengths involved. Looser solves bias
    reuse. (Default: `1e-6`)
* - `rayChartMaxDisplacement`
  - float
  - `ray_trace`, `ray_trace_chart`, and `area_adaptive` on faces it shifts with the ray chart, only:
    rejects shifts that move the vertex farther than this in chart coordinates, where the reverse
    shift may not return to the original vertex. `0` disables. (Default: `0`)
* - `shiftRoundTripCheck`
  - boolean
  - Keep a shift only if the reverse shift maps it back to its start, at the cost of a second
    shift. Newton's method is local, so a rare shift reaches another solution than its reverse,
    mostly with a ray chart; see the [TG ReSTIR shift mapping](#restir-shift-mapping).
    (Default: `false`)
* - `shiftReachCheck`
  - boolean
  - `avg_grad` only: keep a shift only if the first Newton step from each end lands within half
    the move of the other end. Near the onset of a bounce, where the path length is near its
    minimum, `avg_grad` shifts are otherwise not always one-to-one (the Cornell box with temporal
    reuse: -0.5 % without the check, -0.08 % with it). No extra cost, but it also rejects valid
    shifts, which raises the variance. (Default: `false`)
* - `rayChartSingleChart`
  - boolean
  - `ray_trace` and `ray_trace_chart` (and `area_adaptive` on faces it shifts with the ray chart)
    only, when the vertex after the shifted one has moved, as a scanning laser's spot does between
    frames: start the solve at the reused vertex itself, in one chart built from the new position.
    By default the solve starts where the reused path's direction, sent from the new position, hits
    the scene, which misses small objects when the spot moves far. The reverse shift then builds its
    chart from the other position, so the pair is not exactly inverse, which biases reuse.
    (Default: `false`)
* - `rayChartOrigin`
  - string
  - `ray_trace` and `ray_trace_chart` (and `area_adaptive` on faces it shifts with the ray chart)
    only: the vertex from which the ray chart sends its rays, which name the points of the shifted
    vertex's surface. `light`: the next vertex, toward the light. `camera`: the previous vertex,
    toward the camera, whenever the two paths share it, as in temporal reuse with a still camera
    that does not jitter. When a scanning laser's spot moves between frames, one chart then serves
    both frames, the solve starts at the reused vertex itself, and the reverse shift is the exact
    inverse. Pairs that do not share it (spatial reuse) keep `light`. (Default: `light`)
```

Performance. These options change how the work is split on the GPU, not the result:

```{list-table}
:header-rows: 1
:widths: 25 10 65

* - Parameter
  - Type
  - Description
* - `spatialReuseTwoPass`
  - boolean
  - Run each spatial round as two passes: every candidate's shifts at every bin in their own
    thread, then the resampling. Much faster with a length-aware shift. The shift `no` always uses
    the single pass. (Default: `true`)
* - `temporalReuseTwoPass`
  - boolean
  - Run temporal reuse as two passes after initial sampling (every bin's shifts in their own
    thread, then the merges) instead of inside it. Faster with a length-aware shift. The shift `no` and
    `isSceneDynamic` always merge inside initial sampling. (Default: `true`)
* - `skipEmptyReservoirs`
  - boolean
  - Store only the reservoirs of bins that hold a path, plus every bin's weight and sample count in
    a small buffer. Faster while most bins are empty (initial sampling and the first spatial
    round); it gains little once temporal or repeated spatial reuse has filled the bins.
    (Default: `true`)
```

Other:

```{list-table}
:header-rows: 1
:widths: 25 10 65

* - Parameter
  - Type
  - Description
* - `computeDirect`
  - boolean
  - Include the shortest path, camera -> primary hit -> laser spot. Unlike in time-gated ReSTIR,
    it is a candidate in the reservoirs like any other path. (Default: `false`)
* - `useSingleChannel`
  - boolean
  - Keep one channel, chosen by `singleChannel`: the reservoirs resample by that channel only, the
    histogram stores only it (a quarter of the memory), and `color` holds it in all three channels.
    (Default: `false`)
* - `singleChannel`
  - string
  - The channel kept by `useSingleChannel`: `luminance`, `red`, `green` or `blue`.
    (Default: `red`)
* - `useAlphaTest`
  - boolean
  - Honor alpha-tested materials when tracing rays. (Default: `false`)
```

Without `useSingleChannel`, the reservoirs resample by the luminance of the path contribution.

## Every frame

1. **Initial sampling.** Every pixel traces `samplesPerPixel` camera paths from its primary hit and
   connects their vertices to the laser spot. Each connection is a candidate for the bin that
   contains its total length, and each bin's reservoir keeps one of its candidates, chosen in
   proportion to its contribution. Most bins of a pixel receive no candidate and stay empty.
2. **Temporal reuse** (with `useTemporalReuse`). Every bin resamples the same bin of the previous
   frame's reservoirs at the reprojected pixel, shifted to the current camera.
3. **Spatial reuse**, `spatialReuseIteration` rounds. Every bin resamples the same bin of
   `spatialReuseNeighborCount` random pixels within `spatialReuseGatherRadius`, and with
   `useBinReuse` also the adjacent bins of its own pixel. Neighbors without a primary hit, or whose
   primary hit differs too much in normal or depth, are skipped.
4. **Output.** Each bin's reservoir gives its estimate of that bin of the histogram.

Spatial reuse fills empty bins quickly: in a test on the Cornell box with 16 paths per pixel,
about 10 % of the bins held a path after initial sampling, 34 % after one spatial round and 88 %
after three.

As with time-gated ReSTIR, reuse lowers the noise of each frame but makes neighboring pixels and
consecutive frames share paths.

## When the history is discarded

The temporal history is discarded, and the next frame starts from its own samples only, when:

- an option changes in the UI,
- the scene changes in any way other than camera motion, including a camera animated by
  the scene (without `isSceneDynamic`, any change of the laser counts too, a collocated laser that follows the
  camera included),
- the frame size changes, or
- the camera uses depth of field.

Per pixel, the history is reused only if it saw the same surface: the same material, an orientation
within about 45 degrees and a distance within 10 % (otherwise, e.g. where the camera's motion uncovers
a surface, the pixel starts from its own samples).

(th-restir-memory)=
## Memory

The pass keeps two sets of reservoirs, this frame's and the previous one's, each with `timeBin`
reservoirs of about 100 bytes per pixel: at 480 x 270 with 64 bins that is about 1.8 GB. The
two-pass reuse adds up to 512 MB of intermediate results, processing the bins in chunks when they
do not fit at once. Each set of reservoirs is a single GPU buffer, and a buffer can hold at most
4 GiB, the largest Vulkan binds: with 64 bins, that is up to about 0.6 megapixels (e.g. 960 x 540).
A larger set, or one the GPU has no memory left for, stops the pass with an error that gives its size.
Direct3D 12, the default on Windows, is held to the same limit.

## Limitations

- Static scene geometry: the camera may move, but objects may not move or deform (the history is discarded when
  geometry changes, as above). The laser may move only with `isSceneDynamic`.
- Layered materials (for example pbrt's `coateddiffuse` and `coatedconductor`) are not supported.

## Laser

The laser is set on the `LaserLight` pass, as for the
[time-gated path tracer](#laser). Moving or changing it discards the temporal history, unless `isSceneDynamic` is on.

## Inputs and outputs

```{list-table}
:header-rows: 1
:widths: 25 75

* - Channel
  - Description
* - `vbuffer` (input)
  - Primary hits, from `VBufferRT`.
* - `viewW` (input, optional)
  - Primary ray directions, from `VBufferRT`.
* - `mvec` (input, optional)
  - Motion vectors, from `VBufferRT`, to reproject the temporal history when the camera moves.
* - `histogram` (output)
  - Transient histogram, `width x height x timeBin`. RGBA32Float, or R32Float with
    `useSingleChannel`.
* - `color` (output)
  - Radiance of the frame, summed over all bins, RGBA32Float.
```

The pass publishes the histogram's range to the render graph, so a `TransientHistogramViewer`
downstream labels the path lengths. From a script, `reset()` clears the histogram before
the next frame.

## Example

```python
testbed.load_scene("cornell-box/scene-v4-nolight.pbrt", falcor.SceneBuilderFlags.DontMergeMaterials)
graph = testbed.create_render_graph("TransientReSTIR")
graph.create_pass("VBuffer", "VBufferRT", {"samplePattern": "Center", "sampleCount": 1})
graph.create_pass("Laser", "LaserLight", {
    "laserPosition": [0.0, 1.7, 6.8], "laserDirection": [0.0, 0.0, -1.0], "laserPower": [170.0, 120.0, 40.0],
})
graph.create_pass("Tracer", "TransientHistogramReSTIRInline", {
    "samplesPerPixel": 16, "maxBounces": 4,
    "timeMin": 16.75, "timeMax": 18.03, "timeBin": 64,
    "spatialReuseIteration": 1, "spatialReuseNeighborCount": 5,
    "useTemporalReuse": True,
    "shiftMappingMethod": "local_tangent", "gaugeMode": "avg_grad",
})
graph.add_edge("VBuffer.vbuffer", "Tracer.vbuffer")
graph.add_edge("VBuffer.viewW", "Tracer.viewW")
graph.add_edge("VBuffer.mvec", "Tracer.mvec")
graph.add_edge("Laser", "Tracer")  # run the laser pass first
graph.mark_output("Tracer.histogram")
testbed.render_graph = graph
```

See the [offline](../../tutorials/transient_restir_offline.md) and
[online](../../tutorials/transient_restir_online.md) transient ReSTIR tutorials for complete scripts.
