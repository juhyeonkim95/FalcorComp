# 3D reconstruction from structured light

A structured-light system finds, for every camera pixel, the projector pixel that lights it, and triangulates the
camera ray with the projector ray. This page renders the code images of the bunny scene with
`StructuredLightPathTracerInline`, decodes and triangulates them into 3D points, and compares naive and antithetic
sampling of the indirect light at equal time.

```{raw} html
<div style="margin: 1em 0; text-align: center;">
  <video src="../../_static/applications/structured_light_depth_3d.mp4" controls autoplay loop muted playsinline
         style="width: 100%; max-width: 960px;"></video>
</div>
```

Top: the indirect light of the ten code images of XOR-04 along the projector's columns (blue negative, red positive),
the noisy part of each. Bottom: the reconstructed points, colored by $z$; in red, the points more than 0.05 from the
reference.

## Setup

- **Projector**: 0.1 to the right of the camera, looking the same way, with a field of view a little wider than the
  camera's (the tangent of its half angle is 0.2), so that it covers everything the camera sees.
- **Codes**: the XOR-02 and XOR-04 codes of Gupta et al. (2011), 10 bits for $2^{10} = 1024$ projector pixels, along
  both projector axes: vertical stripes code the projector column, horizontal stripes its row. Every pattern is
  fine, so the indirect light, which reaches a point from many projector pixels, largely cancels in it.
- **Images**: 1024 x 1024, with primary rays jittered over each pixel (`VBufferRT` with 32 Halton positions). Each
  code image is its direct light, rendered once and converged, plus its indirect light, rendered with each method:
  the indirect light is the noisy part.

```{literalinclude} code/structured_light_depth.py
:language: python
:start-after: "# 2. The projector and the render graph"
:end-before: "# 3. Equal time"
```

## Equal time

The script measures the time of a frame of each method, gives naive sampling 512 samples per pixel for each image,
and gives antithetic sampling the number of samples that takes the same time: 298.

```{literalinclude} code/structured_light_depth.py
:language: python
:start-after: "# 3. Equal time: the cost of a frame of each method"
:end-before: "# 4. Capture the code images"
```

## Decode and triangulate

The pass renders each pattern signed, in $[-1, 1]$ (the difference of the pattern and its inverse), so a bit is 1
where its image is positive; dividing by the white image gives every pixel the same scale, for the confidence below.
The XOR codes are undone with their base bit, and the Gray code is turned into the projector index.

```{literalinclude} code/structured_light_depth.py
:language: python
:start-after: "# 5. Decode the projector pixel of every camera pixel"
:end-before: "# 6. Triangulate the camera ray with the projector ray"
```

The column and the row give the projector ray, and the reconstructed point is the midpoint of the closest points of
the camera ray and the projector ray. The two codes are averaged, each weighted by its confidence in the pixel: the
product of the magnitudes of its normalized bit images, small where a bit is close to its threshold. The smallest of
these magnitudes, the contrast of the better code, tells whether a pixel can be decoded at all.

```{literalinclude} code/structured_light_depth.py
:language: python
:start-after: "# 6. Triangulate the camera ray with the projector ray"
:end-before: "points, contrast = {}, {}"
```

## Results

The reference renders the indirect light with antithetic sampling at 4,096 samples per pixel. Some pixels cannot be
decoded even from it: where a bit of the better code is within 0.005 of zero, at the edges of the stripes, on the
walls seen at a grazing angle, and in the projector's shadow next to the bunny (4.2% of the pixels). They are
left out for every method, as a scanner's contrast threshold does. A point is wrong if it is more than 0.05 from the
reference's.

```{list-table}
:header-rows: 1
:widths: 40 30 30

* - Indirect light
  - Samples per pixel per image
  - Wrong points
* - Naive
  - 512
  - 8,405 (0.8%)
* - Antithetic (same time)
  - 298
  - **197 (0.02%)**
```

With naive sampling, the noise of the indirect light flips bits wherever the direct light of a pattern is weak: across
the walls, the ceiling and the floor, where the indirect light is strong. Antithetic sampling (the halves of each
block of 2 or 4 projector pixels swapped, see [binary codes](../tutorials/structured_light_codes.md)) cancels the
indirect light pair by pair and leaves 43 times fewer wrong points in the same time.

(Scene units are taken as meters.)

The full script: {download}`structured_light_depth.py <code/structured_light_depth.py>`. Run it next to the unzipped
`cornell-box-bunny-diffuse` folder; it takes about 12 minutes, most of it for the reference images and the video,
which needs `ffmpeg`.
