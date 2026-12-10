# Modulated light

These applications reconstruct the scene from modulated-light measurements rendered with `CWToFPathTracerInline`
and `StructuredLightPathTracerInline` (see [Modulated light](../tutorials/modulated_index.md)). They render the full
measurement, direct and indirect light, as a real sensor sees it, and compare naive and
[antithetic sampling](../tutorials/modulated_antithetic_index.md) of the indirect light.

They use two Cornell-box scenes with objects from the Stanford 3D Scanning Repository. Download and unzip them next
to the scripts:

- {download}`cornell-box-bunny-diffuse.zip <scenes/cornell-box-bunny-diffuse.zip>`: a diffuse bunny, for the 3D
  reconstructions.
- {download}`cornell-box-separation.zip <scenes/cornell-box-separation.zip>` (3.6 MB): a glass dragon, a white
  armadillo and a rough gold bunny, for the separation.

[Depth without multipath](cwtof_probing.md) builds its own scene. The light sources are lights of the render passes,
so the scenes have none. The scripts need matplotlib, and the two 3D reconstructions `ffmpeg` for their videos. The
numbers were measured on an NVIDIA GeForce RTX 3090 with Vulkan.

````{grid} 1 2 2 3
:gutter: 3

```{grid-item-card} 3D reconstruction from CW-ToF
:img-top: images/thumbnails/cwtof_depth_3d_thumb.jpg
:img-alt: The bunny scene reconstructed from CW-ToF
:link: cwtof_depth
:link-type: doc

Four high modulation frequencies, unwrapped to depth and turned into points.
```

```{grid-item-card} 3D reconstruction from structured light
:img-top: images/thumbnails/structured_light_depth_3d_thumb.jpg
:img-alt: The bunny scene reconstructed from structured light
:link: structured_light_depth
:link-type: doc

XOR codes along both projector axes, decoded and triangulated into points.
```

```{grid-item-card} Direct and global separation
:img-top: images/thumbnails/direct_global_separation_thumb.jpg
:img-alt: Global light of the separation scene
:link: direct_global_separation
:link-type: doc

Separate the direct and the global light with shifted fine checkerboards (Nayar et al. 2006).
```

```{grid-item-card} Depth without multipath
:img-top: images/thumbnails/cwtof_probing_thumb.jpg
:img-alt: Depth error of the conventional and the probed CW-ToF measurements of a white corner
:link: cwtof_probing
:link-type: doc

A projector at the camera and transport probing keep only the direct light (O'Toole et al. 2014).
```
````

```{toctree}
:hidden:

cwtof_depth
structured_light_depth
direct_global_separation
cwtof_probing
```
