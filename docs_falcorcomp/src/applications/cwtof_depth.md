# 3D reconstruction from CW-ToF

A CW-ToF camera measures the distance of every pixel from the phase of its modulated light. This page renders the
measurements of the bunny scene with `CWToFPathTracerInline` at four high modulation frequencies, unwraps their
phases to depth, turns the depth into 3D points, and compares naive and antithetic sampling at equal time.

```{raw} html
<div style="margin: 1em 0; text-align: center;">
  <video src="../../_static/applications/cwtof_depth_3d.mp4" controls autoplay loop muted playsinline
         style="width: 100%; max-width: 960px;"></video>
</div>
```

Top: the indirect light of the eight images (blue negative, red positive), the noisy part of each. Bottom: the
reconstructed points, colored by $z$; in red, the points more than 0.05 from the reference.

## Setup

- **Light**: a point light at the camera (`LaserLight`, collocated), as in a CW-ToF camera, so the path of the direct
  light is twice the depth.
- **Frequencies**: four wavelengths, all short, as in phasor imaging (Gupta et al. 2015). $\lambda_1 = 0.01$ sets the
  precision. Each other wavelength $\lambda_k$ is a little longer, so that the difference of the phases of
  $\lambda_1$ and $\lambda_k$ is the phase of a long wavelength, the beat $\Lambda_k$, with
  $1/\lambda_1 - 1/\lambda_k = 1/\Lambda_k$: 10, 1 and 0.1. At all four wavelengths most of the indirect light
  cancels, since the indirect paths that reach a pixel spread over many periods.
- **Images**: 512 x 512, with the primary rays through the pixel centers. Each wavelength gives two images, the cos
  and the sin part (phases 0 and 1/4): eight images, each with the direct and the indirect light.

```{literalinclude} code/cwtof_depth.py
:language: python
:start-after: "# 2. Four wavelengths, all short"
:end-before: "# 3. The render graph"
```

The render graph is that of [CW-ToF rendering](../tutorials/cwtof_offline.md) with `computeDirect` on.

## Equal time

The script measures the time of a frame of each method and gives every image 0.1 seconds: naive sampling 255 samples
per pixel, antithetic sampling (with the barycentric shift) 149.

```{literalinclude} code/cwtof_depth.py
:language: python
:start-after: "# 4. Equal time: the cost of a frame of each method"
:end-before: "# 5. Capture the eight images of each method"
```

## Decode and unwrap

The phase of the wavelength $\lambda_k$ is

$$
\theta_k = \operatorname{atan2}(I_{\sin}, I_{\cos}) = \frac{2\pi\,\ell}{\lambda_k} \pmod{2\pi},
\qquad
\theta_1 - \theta_k = \frac{2\pi\,\ell}{\Lambda_k} \pmod{2\pi},
$$

so each beat gives the path length $\ell$ up to multiples of $\Lambda_k$. The longest beat, 10, gives $\ell$ outright,
since the path lengths of the box, 11 to 21, fit in one of its periods. Each shorter beat, and then $\lambda_1$,
refines it: of the path lengths its phase allows, one per period, it keeps the one closest to the previous estimate.
The depth is $\ell / 2$, and the point lies at that distance along the pixel's camera ray.

```{literalinclude} code/cwtof_depth.py
:language: python
:start-after: "# 6. Phase to depth"
:end-before: "# 7. Compare with the reference"
```

## Results

The reference renders the eight images with antithetic sampling at 4,096 samples per pixel. At these frequencies the
indirect light adds noise but almost no bias: the reference lies on the true surface, the world positions of
`GBufferRT` (median distance 0.0009 mm). A point is wrong if it is more than 0.05 from the reference's.

```{list-table}
:header-rows: 1
:widths: 40 30 30

* - Indirect light
  - Samples per pixel per image
  - Wrong points
* - Naive
  - 255
  - 2,402 (0.9%)
* - Antithetic (same time)
  - 149
  - **37 (0.01%)**
```

The noise does its damage in the unwrapping. An error in a phase makes a step keep the wrong period, which moves the
point by a whole period of that step: 5 or 50 cm in depth, for the beats 0.1 and 1. With naive sampling this happens
on the side walls and the ceiling, seen at grazing angles where the direct light is weak, and along the bunny's
outline. Antithetic sampling cancels the indirect light pair by pair and leaves 65 times fewer wrong points in the
same time.

(Scene units are taken as meters.)

The full script: {download}`cwtof_depth.py <code/cwtof_depth.py>`. Run it next to the unzipped
`cornell-box-bunny-diffuse` folder; it takes about four minutes, most of it for the reference images and the video,
which needs `ffmpeg`.
