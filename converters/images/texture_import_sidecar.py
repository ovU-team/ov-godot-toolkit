"""Godot import settings for copied source textures."""
from __future__ import annotations

from pathlib import Path


def write_mipmapped_texture_import_sidecar(path: Path) -> Path:
    """Pin Godot texture import to a full mip chain for a copied source texture.

    Torque builds mip levels for every material texture (Interior::prepForRendering,
    0x5845b1; mip generation 0x66a9f5) and samples them trilinearly (0x66a4bb). Godot
    only turns mipmaps on for a PNG/JPG when the editor happens to detect 3D use, so a
    texture that was never detected imported flat and aliased at a distance. The
    sidecar states the 3D import explicitly (VRAM compression is the existing default).
    """
    sidecar=path.with_name(path.name+".import")
    params=[
        "compress/mode=2","compress/high_quality=false","compress/lossy_quality=0.7",
        "compress/uastc_level=0","compress/rdo_quality_loss=0.0","compress/hdr_compression=1",
        "compress/normal_map=0","compress/channel_pack=0",
        "mipmaps/generate=true","mipmaps/limit=-1",
        "roughness/mode=0",'roughness/src_normal=""',
        "process/channel_remap/red=0","process/channel_remap/green=1",
        "process/channel_remap/blue=2","process/channel_remap/alpha=3",
        "process/fix_alpha_border=true","process/premult_alpha=false",
        "process/normal_map_invert_y=false","process/hdr_as_srgb=false",
        "process/hdr_clamp_exposure=false","process/size_limit=0","detect_3d/compress_to=0",
    ]
    sidecar.write_text("\n".join(['[remap]','','importer="texture"','type="CompressedTexture2D"','','[params]','',*params])+"\n",encoding="utf-8")
    return sidecar
