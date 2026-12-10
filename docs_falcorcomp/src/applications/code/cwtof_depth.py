"""3D reconstruction of the bunny scene from CW-ToF: eight images at four high modulation
frequencies, unwrapped to depth and turned into points, with naive and antithetic sampling
at equal time, and an animation of the results."""
# 1. Load the scene
import time

import matplotlib
matplotlib.use("Agg")  # no window
import matplotlib.pyplot as plt
from matplotlib import colormaps
from matplotlib.animation import FFMpegWriter
import numpy as np
import falcorcomp as falcor

SIZE = 512
testbed = falcor.Testbed(create_window=False)
testbed.load_scene("cornell-box-bunny-diffuse/scene-v4.pbrt")
testbed.resize_frame_buffer(SIZE, SIZE)
testbed.scene.camera.aspectRatio = 1.0
testbed.clock.pause()

CAMERA_POSITION = np.array([0.0, 1.0, 6.8])
CAMERA_FOV = 19.5         # degrees, vertical, from the scene file
SECONDS = 0.1             # rendering time of each image (equal time)
REFERENCE_SPP = 4096      # samples per pixel of each reference image
WRONG = 0.05              # a point is wrong if it is this far from the reference

# 2. Four wavelengths, all short
# The first wavelength sets the precision. Each other one beats with it: the difference of
# their phases is the phase of a long wavelength, the beat (1/λ1 - 1/λk = 1/beat).
BEATS = [10.0, 1.0, 0.1]
WAVELENGTHS = [0.01] + [1.0 / (1.0 / 0.01 - 1.0 / beat) for beat in BEATS]
PHASES = [0.0, 0.25]      # in periods: the cos and the sin part of each wavelength

# 3. The render graph
CWTOF = {
    "samplesPerPixel": 1, "maxBounces": 4,
    "computeDirect": True,  # the full measurement: direct and indirect light
    "waveform": "cos",
    "useSingleChannel": True, "singleChannel": "luminance",
}
METHODS = {
    "naive": {"useAntitheticSampling": False},
    "antithetic": {"useAntitheticSampling": True, "shiftMappingMethod": "barycentric"},
}

graph = testbed.create_render_graph("CWToF")
# Primary rays through the pixel centers: every pixel measures one point.
graph.create_pass("VBuffer", "VBufferRT", {"samplePattern": "Center", "sampleCount": 1})
# A point light at the camera, as in a CW-ToF camera.
graph.create_pass("Light", "LaserLight", {
    "isLightSourceLaser": False, "laserCollocated": True, "laserPower": [10.0, 10.0, 10.0],
})
graph.create_pass("Tracer", "CWToFPathTracerInline", CWTOF)
graph.create_pass("Accumulate", "AccumulatePass", {"precisionMode": "SingleCompensated"})
graph.add_edge("VBuffer.vbuffer", "Tracer.vbuffer")
graph.add_edge("VBuffer.viewW", "Tracer.viewW")
graph.add_edge("Light", "Tracer")
graph.add_edge("Tracer.color", "Accumulate.input")
graph.mark_output("Accumulate.output")
testbed.render_graph = graph


def render(properties, frames):
    """One image with the tracer set to `properties`, averaged over `frames` frames."""
    graph.update_pass("Tracer", {**CWTOF, **properties})
    testbed.frame()  # compiles the shaders
    graph.get_pass("Accumulate").reset()
    for _ in range(frames):
        testbed.frame()
    return graph.get_output("Accumulate.output").to_numpy()[..., 0].copy()


# 4. Equal time: the cost of a frame of each method
def frame_time(method):
    graph.update_pass("Tracer", {**CWTOF, **METHODS[method], "modulationWavelength": WAVELENGTHS[0]})
    testbed.frame()  # compiles the shaders
    for _ in range(2):  # the first second warms up the GPU, the second is measured
        testbed.device.wait()
        start, frames = time.perf_counter(), 0
        while time.perf_counter() - start < 1.0:
            testbed.frame()
            frames += 1
        testbed.device.wait()
    return (time.perf_counter() - start) / frames


cost = {method: frame_time(method) for method in METHODS}
FRAMES = {method: round(SECONDS / cost[method]) for method in METHODS}
print(f"frame time: naive {1000 * cost['naive']:.2f} ms, antithetic {1000 * cost['antithetic']:.2f} ms; "
      f"{SECONDS} s per image: naive {FRAMES['naive']} spp, antithetic {FRAMES['antithetic']} spp")


# 5. Capture the eight images of each method
def capture(properties, frames):
    """The images at every wavelength and phase, shape [4, 2, SIZE, SIZE]."""
    return np.array([[render({**properties, "modulationWavelength": wavelength, "phase": phase}, frames)
                      for phase in PHASES] for wavelength in WAVELENGTHS])


images = {method: capture(METHODS[method], FRAMES[method]) for method in METHODS}
# The reference: antithetic sampling, 16 samples per pixel in each frame.
images["reference"] = capture({**METHODS["antithetic"], "samplesPerPixel": 16}, REFERENCE_SPP // 16)
# The direct light alone (only the first surface vertex), to show the indirect light.
direct = capture({"maxBounces": 1}, 1)


# 6. Phase to depth
def path_length(images):
    """The phase of each wavelength is atan2(sin part, cos part), and the phase differences
    are the phases of the beats. Each gives the path length l up to its period; going from
    the longest beat to the first wavelength, each step keeps the number of periods that
    brings it closest to the previous estimate."""
    phase = np.mod(np.arctan2(images[:, 1], images[:, 0]), 2 * np.pi) / (2 * np.pi)  # in periods
    wrapped = [np.mod(phase[0] - phase[k], 1.0) * BEATS[k - 1] for k in (1, 2, 3)]
    wrapped.append(phase[0] * WAVELENGTHS[0])
    periods = BEATS + WAVELENGTHS[:1]
    # The longest beat, 10, covers the path lengths of the box, 11 to 21, once.
    length = 11.0 + np.mod(wrapped[0] - 11.0, periods[0])
    for part, period in zip(wrapped[1:], periods[1:]):
        length = part + period * np.round((length - part) / period)
    return length


def directions(x, y, tan_half_fov, width):
    """Unit directions through pixel (x, y) of a pinhole looking down -z, y up."""
    local = np.stack([(2 * (x + 0.5) / width - 1) * tan_half_fov,
                      (2 * (y + 0.5) / width - 1) * tan_half_fov,
                      -np.ones(np.shape(x))], axis=-1)
    return local / np.linalg.norm(local, axis=-1, keepdims=True)


rows, columns = np.meshgrid(np.arange(SIZE), np.arange(SIZE), indexing="ij")
camera_rays = directions(columns, SIZE - 1 - rows, np.tan(np.radians(CAMERA_FOV) / 2), SIZE)
# The light is at the camera: the path of the direct light is twice the depth.
points = {name: CAMERA_POSITION + path_length(x)[..., None] / 2 * camera_rays for name, x in images.items()}

# 7. Compare with the reference
brightness = np.hypot(direct[0, 0], direct[0, 1])  # the amplitude of the direct light
lit = brightness > 1e-3 * np.percentile(brightness, 99)
wrong = {name: lit & (np.linalg.norm(points[name] - points["reference"], axis=-1) > WRONG)
         for name in images}
for method in METHODS:
    print(f"{method}, {FRAMES[method]} spp: {wrong[method].sum()} wrong points "
          f"({100 * wrong[method].sum() / lit.sum():.2f}% of the lit pixels)")

# The true surface, from the G-buffer: the reference lies on it.
truth = testbed.create_render_graph("Truth")
truth.create_pass("GBuffer", "GBufferRT", {"samplePattern": "Center", "sampleCount": 1})
truth.mark_output("GBuffer.posW")
testbed.render_graph = truth
testbed.frame()
true_points = truth.get_output("GBuffer.posW").to_numpy()[..., :3]
distance = np.linalg.norm(points["reference"] - true_points, axis=-1)[lit]
print(f"reference: median distance from the true surface {1000 * np.median(distance):.4f} mm")


# 8. The animation: the indirect light of each image, and the points from all sides
def project(p, yaw, pitch, size):
    """Pixel coordinates and distance of the points p seen by a camera circling the box."""
    center = np.array([0.0, 0.85, 0.0])
    eye = center + 6.6 * np.array([np.sin(yaw) * np.cos(pitch), np.sin(pitch), np.cos(yaw) * np.cos(pitch)])
    forward = (center - eye) / np.linalg.norm(center - eye)
    right = np.cross(forward, [0.0, 1.0, 0.0])
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    focal = size / 2 / np.tan(np.radians(21.0) / 2)
    relative = p - eye
    z = relative @ forward
    x = size / 2 + focal * (relative @ right) / z
    y = size / 2 - focal * (relative @ up) / z
    return x.astype(int), y.astype(int), z


def view(name, yaw, pitch, size):
    """The points of `name`, far ones first, as 2 x 2 pixels at twice the size, averaged
    down; the wrong points are drawn on top, larger and red."""
    image = np.ones((2 * size, 2 * size, 3))
    red = np.broadcast_to([0.86, 0.08, 0.08], colors[name].shape)
    layers = [(lit & ~wrong[name], colors[name], [(0, 0), (1, 0), (0, 1), (1, 1)]),
              (wrong[name], red, [(dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)])]
    for mask, color, offsets in layers:
        x, y, z = project(points[name][mask], yaw, pitch, 2 * size)
        keep = (z > 0) & (x >= 1) & (x < 2 * size - 2) & (y >= 1) & (y < 2 * size - 2)
        order = np.argsort(-z[keep])
        x, y, color = x[keep][order], y[keep][order], color[mask][keep][order]
        for dx, dy in offsets:
            image[y + dy, x + dx] = color
    return image.reshape(size, 2, size, 2, 3).mean(axis=(1, 3))


# Points colored by z, a little brighter where the direct light is.
shade = np.sqrt(np.clip(brightness / np.percentile(brightness, 99), 0, 1))
colors = {name: 0.5 + 0.5 * colormaps["viridis"](np.clip((p[..., 2] + 1) / 2, 0, 1))[..., :3]
          * (0.55 + 0.45 * shade[..., None]) for name, p in points.items()}
indirect = {name: x - direct for name, x in images.items()}
scale = np.percentile(np.abs(indirect["reference"]), 99.5, axis=(2, 3))  # for each image

COLUMNS = [("naive", f"Naive, {FRAMES['naive']} spp"), ("antithetic", f"Antithetic, {FRAMES['antithetic']} spp"),
           ("reference", f"Reference, {REFERENCE_SPP:,} spp")]
VIDEO_FRAMES, PANEL = 300, 400  # 10 seconds at 30 frames per second
fig, axes = plt.subplots(2, 3, figsize=(12.8, 9.2))
top, bottom = [], []
for column, (name, title) in enumerate(COLUMNS):
    top.append(axes[0, column].imshow(np.zeros((SIZE, SIZE)), cmap="bwr", vmin=-1, vmax=1))
    bottom.append(axes[1, column].imshow(np.ones((PANEL, PANEL, 3))))
    axes[0, column].set_title(title, fontsize=14)
    note = f"{wrong[name].sum():,} wrong points (red)" if name in METHODS else "converged"
    axes[1, column].set_xlabel(note, fontsize=13)
for ax in axes.ravel():
    ax.set_xticks([])
    ax.set_yticks([])
    for side in ax.spines.values():
        side.set_visible(False)
row_label = axes[0, 0].set_ylabel("", fontsize=13)
axes[1, 0].set_ylabel("3D reconstruction", fontsize=13)


def draw(frame):
    k = frame * 8 // VIDEO_FRAMES  # the image shown: wavelength k // 2, phase k % 2
    yaw = np.radians(32) * np.sin(2 * np.pi * frame / VIDEO_FRAMES + np.pi / 4)
    pitch = np.radians(10 + 4 * np.sin(2 * np.pi * frame / VIDEO_FRAMES + 0.8))
    row_label.set_text(f"Indirect light, image {k + 1}/8\n"
                       f"λ = {WAVELENGTHS[k // 2]:.5f}, {'cos' if k % 2 == 0 else 'sin'}")
    for column, (name, _) in enumerate(COLUMNS):
        top[column].set_data(indirect[name][k // 2, k % 2] / scale[k // 2, k % 2])
        bottom[column].set_data(view(name, yaw, pitch, PANEL))


draw(0)
fig.tight_layout()
fig.savefig("cwtof_depth.png", dpi=100)
if FFMpegWriter.isAvailable():
    writer = FFMpegWriter(fps=30, extra_args=["-pix_fmt", "yuv420p", "-crf", "30", "-movflags", "+faststart"])
    with writer.saving(fig, "cwtof_depth.mp4", dpi=100):
        for frame in range(VIDEO_FRAMES):
            draw(frame)
            writer.grab_frame()
else:
    print("ffmpeg not found: no video")
