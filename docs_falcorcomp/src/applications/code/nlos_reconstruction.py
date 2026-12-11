"""Hidden-object reconstruction from time-gated images (scanning NLOS): a teapot out of the camera's view, scanned
voxel by voxel through a relay wall, with four time-gated renderers at equal frame time."""
# 1. Load the scene
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # no window
import matplotlib.pyplot as plt
import numpy as np
import falcorcomp as falcor

SIZE = 256
testbed = falcor.Testbed(create_window=False)
testbed.load_scene("nlos-teapot/scene.pyscene")
testbed.resize_frame_buffer(SIZE, SIZE)
testbed.scene.camera.aspectRatio = 1.0
testbed.clock.pause()

# 2. Plan the scan
ORIGIN = np.array([-1.0, 0.0, 4.0])  # the camera and the laser
TARGET = np.array([0.0, 0.0, 0.0])   # the camera's target on the wall z = 0
TAN_HALF_FOV = 0.5                   # focal length 24 mm, film height 24 mm
GRID = 25                            # voxels along each side of the hidden square: z = 4, 1 x 1 around (2, 0, 4)
LASER_POINTS = 16                    # laser positions per voxel
ELLIPSE_POINTS = 64                  # samples along the detection ellipse
offsets = (np.arange(GRID) + 0.5) / GRID - 0.5
VOXELS = np.array([[2.0 + x, y, 4.0] for y in offsets for x in offsets])  # voxel index = row * GRID + column, +y up
# Column by column, down and up again: consecutive voxels are neighbors.
ORDER = [row * GRID + column for column in range(GRID)
         for row in (range(GRID) if column % 2 == 0 else range(GRID - 1, -1, -1))]


def path_length(voxel):
    """tau, the length laser -> wall -> voxel probed for this voxel: half the gated total."""
    return np.linalg.norm(ORIGIN - TARGET) + np.linalg.norm(TARGET - voxel) + 0.5


def ellipse_on_wall(focus, length, count):
    """count points W of the wall z = 0 with |ORIGIN - W| + |W - focus| = length: the intersection of the wall with
    the spheroid of foci ORIGIN and focus, at equal parametric angles of the ellipse."""
    axis = focus - ORIGIN
    distance = np.linalg.norm(axis)
    semi_major = 0.5 * length
    semi_minor_sq = semi_major ** 2 - (0.5 * distance) ** 2
    # The spheroid as (X - M)^T A (X - M) = 1, in a frame whose z axis joins the foci.
    z_axis = axis / distance
    helper = np.array([1.0, 0.0, 0.0]) if abs(z_axis[0]) <= 0.9 else np.array([0.0, 1.0, 0.0])
    x_axis = helper - np.dot(helper, z_axis) * z_axis
    x_axis /= np.linalg.norm(x_axis)
    rotation = np.stack([x_axis, np.cross(z_axis, x_axis), z_axis], axis=1)
    A = rotation @ np.diag([1 / semi_minor_sq, 1 / semi_minor_sq, 1 / semi_major ** 2]) @ rotation.T
    middle = 0.5 * (ORIGIN + focus)
    # On the wall z = 0: u^T B u + 2 g^T u + k = 0 with u = (x, y), an ellipse with center c and axes from B.
    B, b, a = A[:2, :2], A[:2, 2], A[2, 2]
    g = -(B @ middle[:2]) - middle[2] * b
    k = middle[:2] @ B @ middle[:2] + 2 * middle[2] * (b @ middle[:2]) + middle[2] ** 2 * a - 1.0
    center = -np.linalg.solve(B, g)
    eigenvalues, eigenvectors = np.linalg.eigh(B / -(k - g @ np.linalg.solve(B, g)))
    radii = 1.0 / np.sqrt(eigenvalues)
    angles = np.linspace(0.0, 2.0 * np.pi, count, endpoint=False)
    uv = center + np.stack([radii[0] * np.cos(angles), radii[1] * np.sin(angles)], axis=1) @ eigenvectors.T
    return np.column_stack([uv, np.zeros(count)])


def to_pixels(points):
    """(row, column) pixel coordinates of world points in the camera image."""
    forward = (TARGET - ORIGIN) / np.linalg.norm(TARGET - ORIGIN)
    right = np.cross(forward, [0.0, 1.0, 0.0])
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    d = points - ORIGIN
    depth = d @ forward
    return np.stack([(1.0 - d @ up / depth / TAN_HALF_FOV) * SIZE / 2 - 0.5,
                     (d @ right / depth / TAN_HALF_FOV + 1.0) * SIZE / 2 - 0.5], axis=1)


def sample(image, pixels):
    """Bilinear samples of the image at the pixels inside it."""
    row, column = pixels[:, 0], pixels[:, 1]
    inside = (row >= 0) & (row <= SIZE - 1) & (column >= 0) & (column <= SIZE - 1)
    row, column = row[inside], column[inside]
    r0, c0 = np.minimum(row.astype(int), SIZE - 2), np.minimum(column.astype(int), SIZE - 2)
    dr, dc = row - r0, column - c0
    return ((1 - dr) * ((1 - dc) * image[r0, c0] + dc * image[r0, c0 + 1])
            + dr * ((1 - dc) * image[r0 + 1, c0] + dc * image[r0 + 1, c0 + 1]))


# 3. Build a render graph for each renderer
REUSE = {"spatialReuseIteration": 1, "spatialReuseNeighborCount": 3, "spatialReuseGatherRadius": 5.0,
         "useTemporalReuse": True, "temporalHistoryLength": 5.0,
         "isSceneDynamic": True,  # keep the history when the laser moves, re-evaluating its light
         "gaugeMode": "avg_grad", "reconnectionRoughnessThreshold": 0.05}
ELLIPSOIDAL = {"samplingMethod": "ellipsoidal",
               "ellipsoidBVHPruning": False}  # the walk that picks the hidden triangle, as in the paper's renderings
METHODS = {
    "Path tracing": ("TimeGatedPathTracerInline", {"samplingMethod": "direct"}),
    "Ellipsoidal path tracing": ("TimeGatedPathTracerInline", ELLIPSOIDAL),
    "Ellipsoidal + naive reuse": ("TimeGatedReSTIRInline", {**ELLIPSOIDAL, **REUSE, "shiftMappingMethod": "no"}),
    "Ellipsoidal + ToF ReSTIR": ("TimeGatedReSTIRInline",
                                 {**ELLIPSOIDAL, **REUSE, "shiftMappingMethod": "ray_trace", "NewtonMaxIteration": 5,
                                  "rayChartOrigin": "camera"}),  # name points by rays from the camera side, which stays put
}


def create_graph(method, spp):
    tracer, options = METHODS[method]
    graph = testbed.create_render_graph("NLOS")
    graph.create_pass("VBuffer", "VBufferRT", {"samplePattern": "Center", "sampleCount": 1, "useAlphaTest": True})
    graph.create_pass("Laser", "LaserLight", {"laserPosition": ORIGIN.tolist(), "laserDirection": [1.0, 0.0, -4.0],
                                              "laserPower": [100.0, 100.0, 100.0], "laserAngle": 0.0})
    graph.create_pass("Tracer", tracer, {"samplesPerPixel": spp, "maxBounces": 2,
                                         "timeGateMode": "box", "timeGateWindow": 0.01, **options})
    graph.add_edge("VBuffer.vbuffer", "Tracer.vbuffer")
    graph.add_edge("VBuffer.viewW", "Tracer.viewW")
    graph.add_edge("Laser", "Tracer")
    graph.mark_output("Tracer.color")  # one frame per laser position: no accumulation
    return graph


# 4. Render the scan
SHOWN_VOXEL = 12 * GRID + 12  # the center voxel, on the teapot, whose first frame the figure shows


def scan(method, spp, voxels=ORDER, record=True):
    """Renders the scan with a new graph, so ReSTIR starts with an empty history. Returns the mean frame time in ms
    and, with record, the samples along each voxel's detection ellipse ({voxel: (LASER_POINTS, n)}) and the shown
    voxel's first frame. Timing runs (record=False) read nothing back."""
    graph = create_graph(method, spp)
    testbed.render_graph = graph
    tracer, laser = graph.get_pass("Tracer"), graph.get_pass("Laser")
    times, samples, shown = [], {}, None
    for voxel in voxels:
        tau = path_length(VOXELS[voxel])
        tracer.set_time_gate_info(2.0 * tau, 2.0 * tau, 1)  # the gate: total path length 2 tau
        detection = to_pixels(ellipse_on_wall(VOXELS[voxel], tau, ELLIPSE_POINTS))
        rows = []
        for point in ellipse_on_wall(VOXELS[voxel], tau, LASER_POINTS):
            direction = (point - ORIGIN) / np.linalg.norm(point - ORIGIN)
            laser.update_laser_info(ORIGIN.tolist(), direction.tolist())
            start = time.perf_counter()
            testbed.frame()
            testbed.device.wait()  # include the frame's GPU time
            times.append(time.perf_counter() - start)
            if record:
                image = graph.get_output("Tracer.color").to_numpy()[..., 0]
                rows.append(sample(image, detection))
                if voxel == SHOWN_VOXEL and shown is None:
                    shown = image.copy()
        if record:
            samples[voxel] = np.array(rows)
    return 1000.0 * float(np.mean(times[LASER_POINTS:])), samples, shown  # the first voxel warms up


# 5. Measure the frame time of every renderer, on the first 50 voxels
SPP = {"Path tracing": 500, "Ellipsoidal path tracing": 52, "Ellipsoidal + naive reuse": 38,
       "Ellipsoidal + ToF ReSTIR": 32}  # samples per pixel and frame, of about equal frame time
FRAME_MS = {method: scan(method, SPP[method], ORDER[:50], record=False)[0] for method in METHODS}
for method in METHODS:
    print(f"{method}: {SPP[method]} spp, {FRAME_MS[method]:.2f} ms per frame")

start = time.perf_counter()
results = {method: scan(method, SPP[method]) for method in METHODS}
print(f"4 scans of {len(ORDER)} voxels x {LASER_POINTS} frames in {time.perf_counter() - start:.0f} s")


# 6. Score every voxel
def aggregate(values, power):
    """Geometric mean of the values clipped to [1e-6, 1], to the given power."""
    return float(np.exp(np.mean(np.log(np.clip(values, 1e-6, 1.0)))) ** power)


def score(samples):
    """High when the detection ellipse is lit all along, for every laser position: the geometric mean of the light
    along the ellipse in each frame, then over the frames. A sample without light counts as 1e-6."""
    return aggregate([aggregate(row, 0.7) for row in samples], 0.7)


scores = {method: np.array([score(samples[voxel]) for voxel in range(GRID * GRID)]).reshape(GRID, GRID)
          for method, (_, samples, _) in results.items()}
for method in METHODS:
    light = np.mean([samples.mean() for samples in results[method][1].values()])  # mean light along the ellipses
    print(f"{method}: score median {np.median(scores[method]):.4f}, max {scores[method].max():.4f}, "
          f"mean light along the ellipses {light:.3e}")


# 7. Show a frame and the reconstructions, next to the teapot's outline
def read_vertices(path):
    """Vertex positions of a binary little-endian PLY whose vertex properties are floats."""
    data = Path(path).read_bytes()
    header, body = data.split(b"end_header\n", 1)
    lines = header.decode().splitlines()
    first = next(i for i, line in enumerate(lines) if line.startswith("element vertex"))
    count, fields = int(lines[first].split()[2]), 0
    while first + 1 + fields < len(lines) and lines[first + 1 + fields].startswith("property"):
        fields += 1
    return np.frombuffer(body, "<f4", count * fields).reshape(count, fields)[:, :3]


# The teapot's transform in the scene: scaled by 0.1 in z, centered at (2, 0, 4). Its outline on a grid 4 times finer
# than the voxels: the cells that hold a vertex.
vertices = read_vertices("nlos-teapot/meshes/teapot.ply")
FINE = 4
edges = np.linspace(-0.5, 0.5, FINE * GRID + 1)
outline = np.histogram2d(vertices[:, 1], vertices[:, 0], bins=[edges, edges])[0] > 0  # [row (y), column (x)]
# Fill pinholes, where the mesh's vertices are sparse: empty cells with at least 3 of their 4 neighbors filled.
padded = np.pad(outline, 1)
outline |= (padded[:-2, 1:-1].astype(int) + padded[2:, 1:-1] + padded[1:-1, :-2] + padded[1:-1, 2:]) >= 3

fig, axes = plt.subplots(2, len(METHODS) + 1, figsize=(3.2 * (len(METHODS) + 1), 7.4), layout="constrained")
ellipse = to_pixels(ellipse_on_wall(VOXELS[SHOWN_VOXEL], path_length(VOXELS[SHOWN_VOXEL]), 256))
# The three ellipsoidal renderers share one color range, from the level of the empty background (the 10th percentile of
# their values), shown dark, to their largest value, so that equal colors mean equal scores. Path tracing's scores are
# about ten times lower: the same rule on its own values.
ellipsoidal = [method for method in METHODS if method != "Path tracing"]
shared_range = (np.percentile([scores[method] for method in ellipsoidal], 10),
                max(scores[method].max() for method in ellipsoidal))
row, column = divmod(SHOWN_VOXEL, GRID)
for index, (method, (_, _, shown)) in enumerate(results.items()):
    own = method == "Path tracing"
    low, high = (np.percentile(scores[method], 10), scores[method].max()) if own else shared_range
    axes[0, index].imshow(np.flipud(scores[method]), vmin=low, vmax=high, interpolation="nearest")
    axes[0, index].add_patch(plt.Rectangle((column - 0.5, GRID - 1 - row - 0.5), 1, 1, fill=False, edgecolor="magenta"))
    axes[0, index].set_title(f"{method}\n{SPP[method]} spp, {FRAME_MS[method]:.1f} ms per frame", fontsize=10)
    axes[0, index].set_xlabel("score, own color range" if own else "score, shared color range", fontsize=9)
    light = 400.0 * shown  # one fixed exposure for every renderer, then a soft tone map and gamma 2.2
    axes[1, index].imshow(np.clip(light / (1.0 + light / 1.5), 0, 1) ** (1 / 2.2), cmap="gray", vmin=0, vmax=1)
    axes[1, index].plot(ellipse[:, 1], ellipse[:, 0], "r-", linewidth=0.6)
    axes[1, index].set_xlabel("frame of the voxel in the box", fontsize=9)
axes[0, -1].imshow(np.flipud(outline), cmap="gray", interpolation="nearest")
axes[0, -1].add_patch(plt.Rectangle((FINE * column - 0.5, FINE * (GRID - 1 - row) - 0.5), FINE, FINE, fill=False,
                                    edgecolor="magenta"))
axes[0, -1].set_title("the hidden teapot", fontsize=10)
axes[1, -1].axis("off")
axes[1, -1].text(0.0, 0.5, "frames: the first laser position\nof the voxel in the box,\nthe detection ellipse in red",
                 fontsize=10, va="center")
for axis in axes.ravel():
    axis.set_xticks([])
    axis.set_yticks([])
fig.savefig("nlos_reconstruction.png", dpi=110)
np.savez("nlos_reconstruction.npz", **{f"{method} score": values for method, values in scores.items()})
