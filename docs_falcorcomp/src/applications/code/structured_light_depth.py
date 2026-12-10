"""3D reconstruction of the bunny scene from structured light: XOR-02 and XOR-04 codes
(Gupta et al. 2011) along both projector axes, decoded to projector pixels and
triangulated, with naive and antithetic sampling of the indirect light at equal time,
and an animation of the results."""
# 1. Load the scene
import time

import matplotlib
matplotlib.use("Agg")  # no window
import matplotlib.pyplot as plt
from matplotlib import colormaps
from matplotlib.animation import FFMpegWriter
import numpy as np
import falcorcomp as falcor

SIZE = 1024
testbed = falcor.Testbed(create_window=False)
testbed.load_scene("cornell-box-bunny-diffuse/scene-v4.pbrt")
testbed.resize_frame_buffer(SIZE, SIZE)
testbed.scene.camera.aspectRatio = 1.0
testbed.clock.pause()

BITS = 10                 # 2^10 = 1024 projector columns and rows
NAIVE_SPP = 512           # indirect samples per pixel of each naive image
REFERENCE_SPP = 4096      # indirect samples per pixel of each reference image
CAMERA_POSITION = np.array([0.0, 1.0, 6.8])
CAMERA_FOV = 19.5         # degrees, vertical, from the scene file
WRONG = 0.05              # a point is wrong if it is this far from the reference
CONTRAST = 0.005          # a pixel is decodable if no bit of its reference code is closer to 0

# 2. The projector and the render graph
# A projector 0.1 to the right of the camera, looking the same way, with a field of
# view a little wider than the camera's (tan of the half angle 0.2).
PROJECTOR_POSITION = np.array([0.1, 1.0, 6.8])
TAN_HALF_FOV = 0.2
PROJECTOR = {
    "projectorPosition": PROJECTOR_POSITION.tolist(), "projectorDirection": [0.0, 0.0, -1.0],
    "projectorFov": [2 * np.degrees(np.arctan(TAN_HALF_FOV))] * 2,
    "projectorIntensity": [10.0, 10.0, 10.0],
}
TRACER = {"samplesPerPixel": 1, "maxBounces": 4, "patternBits": BITS,
          "useSingleChannel": True, "singleChannel": "luminance", **PROJECTOR}

graph = testbed.create_render_graph("StructuredLight")
# Jittered primary rays (32 Halton positions per pixel) average each pixel's footprint.
graph.create_pass("VBuffer", "VBufferRT", {"samplePattern": "Halton", "sampleCount": 32})
graph.create_pass("Tracer", "StructuredLightPathTracerInline", TRACER)
graph.create_pass("Accumulate", "AccumulatePass", {"precisionMode": "SingleCompensated"})
graph.add_edge("VBuffer.vbuffer", "Tracer.vbuffer")
graph.add_edge("VBuffer.viewW", "Tracer.viewW")
graph.add_edge("Tracer.color", "Accumulate.input")
graph.mark_output("Accumulate.output")
testbed.render_graph = graph


def render(properties, frames):
    """One image with the tracer set to `properties`, averaged over `frames` frames."""
    graph.update_pass("Tracer", {**TRACER, **properties})
    testbed.frame()  # compiles the shaders
    graph.get_pass("Accumulate").reset()
    for _ in range(frames):
        testbed.frame()
    return graph.get_output("Accumulate.output").to_numpy()[..., 0].copy()


# 3. Equal time: the cost of a frame of each method
def frame_time(method):
    graph.update_pass("Tracer", {**TRACER, "computeDirect": False, "samplingMethod": method,
                                 "pattern": "xor", "patternBit": 5})
    testbed.frame()  # compiles the shaders
    for _ in range(2):  # the first second warms up the GPU, the second is measured
        testbed.device.wait()
        start, frames = time.perf_counter(), 0
        while time.perf_counter() - start < 1.0:
            testbed.frame()
            frames += 1
        testbed.device.wait()
    return (time.perf_counter() - start) / frames


cost = {method: frame_time(method) for method in ["naive", "antithetic"]}
SPP = {"naive": NAIVE_SPP, "antithetic": round(NAIVE_SPP * cost["naive"] / cost["antithetic"])}
print(f"frame time: naive {1000 * cost['naive']:.2f} ms, antithetic {1000 * cost['antithetic']:.2f} ms; "
      f"antithetic gets {SPP['antithetic']} spp")

# 4. Capture the code images
# The direct light of each pattern is rendered once, converged; only the indirect light,
# the hard part, is rendered with each method. The reference renders it with antithetic
# sampling, 16 samples per pixel in each frame.
INDIRECT = {"naive": ({"samplingMethod": "naive"}, SPP["naive"]),
            "antithetic": ({"samplingMethod": "antithetic"}, SPP["antithetic"]),
            "reference": ({"samplingMethod": "antithetic", "samplesPerPixel": 16}, REFERENCE_SPP // 16)}
white = render({"pattern": "constant"}, 2048)
normalization = white + 0.01 * white.mean()
direct_images = {}
shown = {}  # the indirect light of the XOR-04 images along u, for the animation


def capture(base_bit, axis, name):
    """Images of bits 0 (finest) to BITS - 1 of an XOR code along `axis`, divided by the
    white image, with the indirect light of `name`: naive, antithetic or reference."""
    images = []
    for bit in range(BITS):
        pattern = {"pattern": "xor", "patternBaseBit": base_bit, "patternBit": bit, "patternAxis": axis}
        key = (base_bit, axis, bit)
        if key not in direct_images:
            direct_images[key] = render({**pattern, "maxBounces": 1}, 128)
        properties, frames = INDIRECT[name]
        indirect = render({**pattern, "computeDirect": False, **properties}, frames)
        if (base_bit, axis) == (1, "u"):
            shown[name, bit] = indirect
        images.append((direct_images[key] + indirect) / normalization)
    return np.stack(images)


# 5. Decode the projector pixel of every camera pixel
def decode_xor(images, base_bit):
    """A bit is 1 where its signed image is positive. Bits above the base bit are XORed
    with it; undoing that gives the Gray code, which is then turned into the index."""
    observed = images > 0
    gray = np.zeros(images.shape[1:], dtype=np.int64)
    for bit in range(BITS):
        value = observed[bit] if bit <= base_bit else observed[bit] ^ observed[base_bit]
        gray |= value.astype(np.int64) << bit
    index, shift = gray.copy(), 1
    while (gray >> shift).any():
        index ^= gray >> shift
        shift += 1
    return index


# 6. Triangulate the camera ray with the projector ray
def directions(x, y, tan_half_fov, width):
    """Unit directions through pixel (x, y) of a pinhole looking down -z, y up."""
    local = np.stack([(2 * (x + 0.5) / width - 1) * tan_half_fov,
                      (2 * (y + 0.5) / width - 1) * tan_half_fov,
                      -np.ones(np.shape(x))], axis=-1)
    return local / np.linalg.norm(local, axis=-1, keepdims=True)


rows, columns = np.meshgrid(np.arange(SIZE), np.arange(SIZE), indexing="ij")
camera_rays = directions(columns, SIZE - 1 - rows, np.tan(np.radians(CAMERA_FOV) / 2), SIZE)


def triangulate(column, row):
    """The midpoint of the closest points of the camera ray and the projector ray."""
    d1, d2 = camera_rays, directions(column, row, TAN_HALF_FOV, 2 ** BITS)
    w0 = CAMERA_POSITION - PROJECTOR_POSITION
    a, b, c = (d1 * d1).sum(-1), (d1 * d2).sum(-1), (d2 * d2).sum(-1)
    d, e = (d1 * w0).sum(-1), (d2 * w0).sum(-1)
    denominator = a * c - b * b
    t, s = (b * e - c * d) / denominator, (a * e - b * d) / denominator
    return 0.5 * (CAMERA_POSITION + t[..., None] * d1 + PROJECTOR_POSITION + s[..., None] * d2)


def reconstruct(name):
    """Points from XOR-02 and XOR-04, averaged with the confidence of each (the product
    of the magnitudes of its normalized bit images), and the contrast of the better
    code: the magnitude of its bit image closest to 0."""
    point_sum, weight_sum, contrast = 0.0, 0.0, 0.0
    for base_bit in [0, 1]:  # XOR-02, XOR-04
        u_images = capture(base_bit, "u", name)  # vertical stripes: the column
        v_images = capture(base_bit, "v", name)  # horizontal stripes: the row
        points = triangulate(decode_xor(u_images, base_bit), decode_xor(v_images, base_bit))
        weight = np.prod(np.abs(u_images), axis=0) * np.prod(np.abs(v_images), axis=0) + 1e-20
        point_sum = point_sum + weight[..., None] * points
        weight_sum = weight_sum + weight[..., None]
        code_contrast = np.minimum(np.abs(u_images).min(axis=0), np.abs(v_images).min(axis=0))
        contrast = np.maximum(contrast, code_contrast)
    return point_sum / weight_sum, contrast


points, contrast = {}, {}
for name in ["reference", "naive", "antithetic"]:
    points[name], contrast[name] = reconstruct(name)

# 7. Compare with the reference
# Pixels that even the reference cannot decode (a bit close to 0: stripe edges, grazing
# walls, the projector's shadow) are left out for every method.
decodable = contrast["reference"] > CONTRAST
wrong = {name: decodable & (np.linalg.norm(points[name] - points["reference"], axis=-1) > WRONG)
         for name in points}
print(f"decodable: {100 * decodable.mean():.1f}% of the pixels")
for method in ["naive", "antithetic"]:
    print(f"{method}, {SPP[method]} spp: {wrong[method].sum()} wrong points "
          f"({100 * wrong[method].sum() / decodable.sum():.3f}% of the decodable pixels)")


# 8. The animation: the indirect light of each code image, and the points from all sides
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
    layers = [(decodable & ~wrong[name], colors[name], [(0, 0), (1, 0), (0, 1), (1, 1)]),
              (wrong[name], red, [(dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)])]
    for mask, color, offsets in layers:
        x, y, z = project(points[name][mask], yaw, pitch, 2 * size)
        keep = (z > 0) & (x >= 1) & (x < 2 * size - 2) & (y >= 1) & (y < 2 * size - 2)
        order = np.argsort(-z[keep])
        x, y, color = x[keep][order], y[keep][order], color[mask][keep][order]
        for dx, dy in offsets:
            image[y + dy, x + dx] = color
    return image.reshape(size, 2, size, 2, 3).mean(axis=(1, 3))


# Points colored by z, a little brighter where the white image is.
shade = np.sqrt(np.clip(white / np.percentile(white, 99), 0, 1))
colors = {name: 0.5 + 0.5 * colormaps["viridis"](np.clip((p[..., 2] + 1) / 2, 0, 1))[..., :3]
          * (0.55 + 0.45 * shade[..., None]) for name, p in points.items()}
scale = [np.percentile(np.abs(shown["reference", bit]), 99.5) for bit in range(BITS)]

COLUMNS = [("naive", f"Naive, {SPP['naive']} spp"), ("antithetic", f"Antithetic, {SPP['antithetic']} spp"),
           ("reference", f"Reference, {REFERENCE_SPP:,} spp")]
VIDEO_FRAMES, PANEL = 300, 400  # 10 seconds at 30 frames per second
fig, axes = plt.subplots(2, 3, figsize=(12.8, 9.2))
top, bottom = [], []
for column, (name, title) in enumerate(COLUMNS):
    top.append(axes[0, column].imshow(np.zeros((SIZE, SIZE)), cmap="bwr", vmin=-1, vmax=1))
    bottom.append(axes[1, column].imshow(np.ones((PANEL, PANEL, 3))))
    axes[0, column].set_title(title, fontsize=14)
    note = f"{wrong[name].sum():,} wrong points (red)" if name != "reference" else "converged"
    axes[1, column].set_xlabel(note, fontsize=13)
for ax in axes.ravel():
    ax.set_xticks([])
    ax.set_yticks([])
    for side in ax.spines.values():
        side.set_visible(False)
row_label = axes[0, 0].set_ylabel("", fontsize=13)
axes[1, 0].set_ylabel("3D reconstruction", fontsize=13)


def draw(frame):
    bit = frame * BITS // VIDEO_FRAMES
    yaw = np.radians(32) * np.sin(2 * np.pi * frame / VIDEO_FRAMES + np.pi / 4)
    pitch = np.radians(10 + 4 * np.sin(2 * np.pi * frame / VIDEO_FRAMES + 0.8))
    row_label.set_text(f"Indirect light\ncode image {bit + 1}/{BITS}")
    for column, (name, _) in enumerate(COLUMNS):
        top[column].set_data(shown[name, bit] / scale[bit])
        bottom[column].set_data(view(name, yaw, pitch, PANEL))


draw(0)
fig.tight_layout()
fig.savefig("structured_light_depth.png", dpi=100)
if FFMpegWriter.isAvailable():
    writer = FFMpegWriter(fps=30, extra_args=["-pix_fmt", "yuv420p", "-crf", "30", "-movflags", "+faststart"])
    with writer.saving(fig, "structured_light_depth.mp4", dpi=100):
        for frame in range(VIDEO_FRAMES):
            draw(frame)
            writer.grab_frame()
else:
    print("ffmpeg not found: no video")
