"""Torque profile/bitmap-array compatibility, without image-library dependencies.

The scan is GuiControlProfile::constructBitmapArray (upstream guiTypes.cpp),
corroborated in recovered Onverse.exe VA 0x530280..0x530539. The rectangle
roles below come from Onverse's GuiWindowCtrl vtable slot 46, VA 0x53d0a0;
0x53d114..0x53d117 selects 15/18, and 0x150/0x160/0x170/0x180/0x190
byte offsets address rects 21..25. Do not replace these with Torque3D's 23-rect
window layout (the Onverse help glyph adds three rectangles).
"""
from __future__ import annotations
import struct
import zlib
from pathlib import Path

ATLAS_EVIDENCE = {
    "algorithm": "Torque separator RGBA scan, row-major; separator is pixel (0,0)",
    "upstream": "https://github.com/GarageGames/Torque3D/blob/development/Engine/source/gui/core/guiTypes.cpp",
    "binary": "Onverse.exe",
    "binary_sha256": "c632e467385130f1ad0bb91f7d973619f6eb0bb0a4056a8f7253c2fe18d3f92f",
    "scanner_va": "0x530280..0x530539",
    "window_render_va": "0x53d0a0..0x53d8af",
    "window_vtable_va": "0x77506c, slot 46",
    "window_roles": {"active_top": [15, 16, 17], "inactive_top": [18, 19, 20],
                     "left": 21, "right": 22, "bottom_left": 23, "bottom": 24, "bottom_right": 25},
    "button_states": ["normal", "hover", "pressed"],
    "verification": "WIP: native comparison with original Onverse runtime remains unverified",
}

def read_png(path: Path, *, preserve_depth: bool = False) -> tuple[int, int, list[list[tuple[int, ...]]]]:
    """Read only non-interlaced 8-bit RGB/RGBA/paletted PNG; reject other inputs."""
    data=path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n": raise ValueError("bitmap array requires PNG")
    offset=8; packed=b""; palette=[]; transparency=b""
    while offset < len(data):
        size=struct.unpack_from('>I',data,offset)[0]; kind=data[offset+4:offset+8]; block=data[offset+8:offset+8+size]; offset+=size+12
        if kind==b'IHDR': width,height,depth,color,compression,filtering,interlace=struct.unpack('>IIBBBBB',block)
        elif kind==b'IDAT': packed+=block
        elif kind==b'PLTE': palette=[tuple(block[i:i+3]) for i in range(0,len(block),3)]
        elif kind==b'tRNS': transparency=block
        elif kind==b'IEND': break
    if depth not in (8,16) or color not in (2,3,6) or (color==3 and depth!=8) or interlace or compression or filtering:
        raise ValueError("unsupported PNG encoding for bitmap array (requires 8/16-bit RGB/RGBA or 8-bit indexed, noninterlaced)")
    channels={2:3,3:1,6:4}[color]; bytes_per_pixel=channels*(depth//8); stride=width*bytes_per_pixel; raw=zlib.decompress(packed)
    if len(raw)!=(stride+1)*height: raise ValueError("invalid PNG scanline length")
    previous=bytearray(stride); rows=[]
    for y in range(height):
        begin=y*(stride+1); mode=raw[begin]; row=bytearray(raw[begin+1:begin+1+stride])
        for x in range(stride):
            a=row[x-bytes_per_pixel] if x>=bytes_per_pixel else 0; b=previous[x]; c=previous[x-bytes_per_pixel] if x>=bytes_per_pixel else 0
            if mode==1: predictor=a
            elif mode==2: predictor=b
            elif mode==3: predictor=(a+b)//2
            elif mode==4:
                p=a+b-c; pa,pb,pc=abs(p-a),abs(p-b),abs(p-c); predictor=a if pa<=pb and pa<=pc else b if pb<=pc else c
            elif mode==0: predictor=0
            else: raise ValueError("invalid PNG filter")
            row[x]=(row[x]+predictor)&255
        pixels=[]
        for x in range(width):
            sample = row[x*bytes_per_pixel:(x+1)*bytes_per_pixel]
            pixel = tuple(int.from_bytes(sample[i:i+2], "big") for i in range(0, len(sample), 2)) if depth == 16 and preserve_depth else tuple(sample[::(depth//8)])
            if color==3:
                index=pixel[0]; pixel=palette[index]+(transparency[index] if index<len(transparency) else 255,)
            elif color==2: pixel+=((65535 if depth == 16 and preserve_depth else 255),)
            pixels.append(pixel)
        rows.append(pixels); previous=row
    return width,height,rows

def bitmap_rectangles(path: Path) -> list[list[int]]:
    width,height,pixels=read_png(path, preserve_depth=True); sep=pixels[0][0]; result=[]; y=0
    while y<height:
        if pixels[y][0]==sep: y+=1; continue
        x=0
        while x<width:
            if pixels[y][x]==sep: x+=1; continue
            start=x
            while x<width and pixels[y][x]!=sep: x+=1
            end=y
            while end<height and pixels[end][start]!=sep: end+=1
            result.append([start,y,x-start,end-y])
        # Torque advances using column zero, not maximum rectangle height.
        while y<height and pixels[y][0]!=sep: y+=1
    if not result: raise ValueError("bitmap array has no separator-delimited rectangles")
    return result

def flat_theme_states(props: dict[str,str]) -> tuple[list[str], list[str]]:
    """Source fill/border state colors, never Godot's built-in dark StyleBoxes.

    TGE GuiButtonCtrl/GuiPopUpMenuCtrl choose profile fills and borders in their
    onRender path. Atlas bitmaps in popup profiles skin the nested scrollbars;
    they are not a background texture for the collapsed selector.
    """
    resources=[]; bindings=[]
    def color(raw):
        parts=raw.split()
        if len(parts)==3:parts.append('255')
        try:return 'Color('+', '.join(str(float(x)/255) for x in parts)+')' if len(parts)==4 else 'Color(0, 0, 0, 0)'
        except ValueError:return 'Color(0, 0, 0, 0)'
    for state,suffix in [('normal',''),('hover','hl'),('pressed','hl'),('disabled','na'),('focus','hl')]:
        sid='State_'+state
        fill=props.get('fillcolor'+suffix,props.get('fillcolor','0 0 0 0')) if props.get('opaque')=='1' else '0 0 0 0'
        resources += ['',f'[sub_resource type="StyleBoxFlat" id="{sid}"]','bg_color = '+color(fill),'border_color = '+color(props.get('bordercolor'+suffix,props.get('bordercolor','0 0 0 0')))]
        width=1 if props.get('border','0')!='0' else 0
        if state=='focus':width=max(1,width)
        resources += [f'border_width_{edge} = {width}' for edge in ('left','top','right','bottom')]
        # Zero content margins: native themed minima must not override source extents.
        resources += [f'content_margin_{edge} = 0.0' for edge in ('left','top','right','bottom')]
        for cls in ('Button','CheckBox','OptionButton','LineEdit'):
            bindings.append(f'{cls}/styles/{state} = SubResource("{sid}")')
    bindings.append('LineEdit/styles/read_only = SubResource("State_normal")')
    for cls in ('ItemList','RichTextLabel','PopupMenu','ScrollContainer'):
        bindings.append(f'{cls}/styles/panel = SubResource("State_normal")')
        bindings.append(f'{cls}/styles/normal = SubResource("State_normal")')
    bindings.extend(['ItemList/styles/selected = SubResource("State_hover")','PopupMenu/styles/hover = SubResource("State_hover")'])
    return resources,bindings

def write_atlas_resources(image_path: Path, output_dir: Path, texture_resource: str, resource_prefix: str) -> list[dict]:
    """Public slicer: create reusable AtlasTexture .tres files and exact rect records."""
    rectangles=bitmap_rectangles(image_path); output_dir.mkdir(parents=True,exist_ok=True); result=[]
    for index,rect in enumerate(rectangles):
        name=f'{index:03d}.tres'
        body='[gd_resource type="AtlasTexture" load_steps=2 format=3]\n\n[ext_resource type="Texture2D" path="'+texture_resource+'" id="sheet"]\n\n[resource]\natlas = ExtResource("sheet")\nregion = Rect2('+', '.join(map(str,rect))+')\nfilter_clip = true\n'
        (output_dir/name).write_text(body,encoding='utf-8')
        result.append({'index':index,'rectangle':rect,'resource_path':resource_prefix.rstrip('/')+'/'+name})
    return result

def write_png_rgba(path: Path, rows: list[list[tuple[int,...]]]) -> None:
    import binascii
    def chunk(kind,data):return struct.pack('>I',len(data))+kind+data+struct.pack('>I',binascii.crc32(kind+data)&0xffffffff)
    raw=b''.join(b'\0'+bytes(v for pixel in row for v in pixel) for row in rows)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',len(rows[0]),len(rows),8,6,0,0,0))+chunk(b'IDAT',zlib.compress(raw,9))+chunk(b'IEND',b''))

def compose_slider_track(image_path: Path, rectangles: list[list[int]], destination: Path) -> tuple[int,int]:
    """Stitch the three source track pieces, omitting the separator gutters."""
    _,_,pixels=read_png(image_path); selected=rectangles[:3]
    if len(selected)!=3 or len({r[3] for r in selected})!=1:raise ValueError('slider track requires three equal-height source pieces')
    rows=[]
    for row in range(selected[0][3]):
        rows.append([pixel for x,y,width,_ in selected for pixel in pixels[y+row][x:x+width]])
    write_png_rgba(destination,rows);return selected[0][2],selected[2][2]

def compose_scroll_thumb(image_path: Path, rectangles: list[list[int]], indices: list[int], vertical: bool, destination: Path) -> tuple[int,int]:
    """Assemble the source cap/middle/cap pieces for a stretchable thumb."""
    _,_,pixels=read_png(image_path); pieces=[]
    for index in indices:
        x,y,w,h=rectangles[index]; pieces.append([row[x:x+w] for row in pixels[y:y+h]])
    if vertical:
        if len({len(p[0]) for p in pieces})!=1:raise ValueError('vertical thumb widths disagree')
        rows=[row for piece in pieces for row in piece]; margins=(len(pieces[0]),len(pieces[2]))
    else:
        if len({len(p) for p in pieces})!=1:raise ValueError('horizontal thumb heights disagree')
        rows=[sum((piece[y] for piece in pieces),[]) for y in range(len(pieces[0]))];margins=(len(pieces[0][0]),len(pieces[2][0]))
    write_png_rgba(destination,rows); return margins

# TODO: Clear delimiter grid pixels outside valid rectangle slices to prevent bilinear edge bleed
def clear_bitmap_array_separators(image_path: Path, rectangles: list[list[int]]) -> None:
    """Clear delimiter pixels outside valid rectangle regions to prevent bilinear filtering bleed."""
    width, height, pixels = read_png(image_path, preserve_depth=False)
    mask = [[False] * width for _ in range(height)]
    for rx, ry, rw, rh in rectangles:
        for y in range(ry, min(height, ry + rh)):
            for x in range(rx, min(width, rx + rw)):
                mask[y][x] = True
    cleared_rows = []
    has_changes = False
    for y in range(height):
        row = []
        for x in range(width):
            if mask[y][x]:
                row.append(pixels[y][x])
            else:
                if len(pixels[y][x]) > 3 and pixels[y][x][3] != 0:
                    has_changes = True
                row.append((0, 0, 0, 0))
        cleared_rows.append(row)
    if has_changes:
        write_png_rgba(image_path, cleared_rows)

# TODO: Convert Torque ML text markup with font scaling (0.75x) and spacer paragraph collapsing
def convert_torque_markup(text: str, bitmap_resolver=None, font_scale: float = 1.0, *, paragraphs_out: list[dict] | None = None, font_resource_prefix: str = "res://generated/legacy_ui/fonts") -> tuple[str,list[dict]]:
    """Convert bounded source ML text while emitting formatting only around text."""
    import re
    active={"font_size":None,"color":None,"bold":False,"align":"left","face":None,
            "shadow_offset":(0,0),"shadow_color":"#000000ff"}
    paragraphs=[[]]; diagnostics=[]
    pending_spacer = False

    def add_text(value: str) -> None:
        nonlocal pending_spacer
        for piece in re.split(r"(\r\n|\r|\n)",value):
            if piece in ("\r\n","\r","\n"):
                paragraphs.append([])
            elif piece:
                pending_spacer = False
                paragraphs[-1].append(("text",piece,dict(active)))

    def add_image(resource_path: str) -> None:
        paragraphs[-1].append(("image",resource_path,dict(active)))

    for part in re.split(r'(<[^>]*>)',text):
        if not part.startswith('<'):
            add_text(part);continue
        raw=part[1:-1]; fields=raw.split(':');kind=fields[0].lower()
        if kind=='br':
            if pending_spacer and len(paragraphs) > 1 and paragraphs[-1] == []:
                paragraphs.pop()
            paragraphs.append([])
            pending_spacer = False
        elif kind=='font' and len(fields)==3 and fields[2].isdigit():
            val = int(fields[2])
            if val <= 8 and len(paragraphs) > 1 and paragraphs[-1] == []:
                pending_spacer = True
            scaled = max(8, int(round(float(fields[2]) * font_scale))) if font_scale != 1.0 else int(fields[2])
            active["font_size"]=str(scaled)
            active["bold"]='bold' in fields[1].lower()
            active["face"]={"arial":"Arial","arial bold":"Arial_Bold"}.get(fields[1].lower())
            if active["face"] is None:
                diagnostics.append({'rule':'mltext_font_unimplemented','severity':'error','message':'Unsupported source multiline face: '+fields[1]})
        elif kind=='color' and len(fields)==2 and re.fullmatch(r'[A-Fa-f0-9]{6,8}',fields[1]):active["color"]='#'+fields[1]
        elif kind=='just' and len(fields)==2 and fields[1].lower() in ('left','center','right'):
            active["align"]=fields[1].lower()
        elif kind=='shadow' and len(fields)==3 and all(re.fullmatch(r'-?\d+',v) for v in fields[1:]):
            active["shadow_offset"]=tuple(int(v) for v in fields[1:])
        elif kind=='shadowcolor' and len(fields)==2 and re.fullmatch(r'(?:[A-Fa-f0-9]{6}|[A-Fa-f0-9]{8})',fields[1]):
            active["shadow_color"]='#'+fields[1]
        elif kind=='bitmap' and len(fields)>=2 and bitmap_resolver is not None:
            image=bitmap_resolver.resolve(':'.join(fields[1:]))
            if image.get('resource_path'):add_image(image['resource_path'])
            else:diagnostics.append({'rule':'mltext_bitmap_missing','severity':'error','message':'Source inline bitmap unresolved: '+part})
        else:diagnostics.append({'rule':'mltext_tag_unimplemented','severity':'error','message':'Unknown source multiline tag: '+part})

    def render_inline(runs: list[tuple[str,str,dict]]) -> str:
        merged=[]
        for kind,value,style in runs:
            if kind=="text":
                value=''.join('[lb]' if ch=='[' else '[rb]' if ch==']' else ch for ch in value)
            if kind=="text" and merged and merged[-1][0]==kind and merged[-1][2]==style:
                merged[-1]=(kind,merged[-1][1]+value,style)
            else:
                merged.append((kind,value,style))
        output=[]
        for kind,value,style in merged:
            if kind=="image":
                output.append('[img]'+value+'[/img]')
                continue
            opened=[]
            if style["font_size"]:
                opened.append('[font_size='+style["font_size"]+']')
            if style["color"]:
                opened.append('[color='+style["color"]+']')
            if style["face"]:
                opened.append('[font='+font_resource_prefix+'/'+style["face"]+'.tres]')
            elif style["bold"]:
                opened.append('[b]')
            closed=[]
            if style["face"]:closed.append('[/font]')
            elif style["bold"]:closed.append('[/b]')
            if style["color"]:closed.append('[/color]')
            if style["font_size"]:closed.append('[/font_size]')
            output.append(''.join(opened)+value+''.join(closed))
        return ''.join(output)

    rendered=[]
    for paragraph in paragraphs:
        content=render_inline(paragraph)
        alignment=paragraph[0][2]["align"] if paragraph else "left"
        if content and alignment in ("center","right"):
            content='['+alignment+']'+content+'[/'+alignment+']'
        rendered.append(content)
        shadows={(style["shadow_offset"],style["shadow_color"]) for _,_,style in paragraph}
        if len(shadows)>1:
            diagnostics.append({'rule':'mltext_mixed_paragraph_shadow','severity':'error','message':'Shadow changes within a nonempty paragraph are unsupported'})
        offset,color=next(iter(shadows)) if len(shadows)==1 else ((0,0),"#00000000")
        if paragraphs_out is not None:
            paragraphs_out.append({"text":content,"shadow_offset":list(offset),"shadow_color":color})
    return '\n'.join(rendered),diagnostics
