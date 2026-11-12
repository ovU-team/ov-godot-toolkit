"""Deterministic corpus GUI conversion and bounded Torque GUI callback pass."""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from converters.ui.ui_profiles import ATLAS_EVIDENCE, bitmap_rectangles, flat_theme_states, write_atlas_resources, compose_slider_track, compose_scroll_thumb, clear_bitmap_array_separators

from converters.ui.gui_converter_pilot import (
    GodotSceneGenerator, TorqueBitmapResolver, TorqueGuiParser, TorqueLexer, classify_property,
    command_registry_key, decode_torque_string, serialize_godot_string,
)

SAFE_METHODS = {
    "setVisible": ("set_control_visible", "bool"),
    "setText": ("set_control_text", "string"),
    "setSelected": ("set_control_selected", "bool"),
    "show": ("show_control", "none"),
    "hide": ("hide_control", "none"),
}

def _gd_identifier(value: str) -> str:
    normalized=re.sub(r"[^A-Za-z0-9_]", "_", value)
    if not normalized or normalized[0].isdigit():
        normalized="_"+normalized
    return normalized


def _source_relative(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _line_col_byte(text: str, line: int, col: int) -> int:
    lines = text.splitlines(keepends=True)
    prefix = sum(len(part.encode("utf-8")) for part in lines[:max(0, line - 1)])
    current = lines[line - 1] if 0 < line <= len(lines) else ""
    return prefix + len(current[:max(0, col - 1)].encode("utf-8"))


def _assignment_byte_span(text: str, line: int, col: int, property_name: str) -> tuple[int, int]:
    """Return the exact UTF-8 byte extent of a same-line assignment."""
    lines=text.splitlines(keepends=True)
    if not (0 < line <= len(lines)):
        start=_line_col_byte(text,line,col); return start,start
    source_line=lines[line-1]
    start_char=max(0,col-1)
    match=re.match(r"\s*"+re.escape(property_name)+r"\s*=\s*(\"(?:\\.|[^\"\\])*\"|[^;\n]*)(?:;|$)",source_line[start_char:])
    if not match:
        start=_line_col_byte(text,line,col); return start,start
    start=_line_col_byte(text,line,col)
    end_char=start_char+match.end()
    return start,_line_col_byte(text,line,end_char+1)


def _add_byte_spans(node: dict[str, Any], text: str) -> None:
    span = node.get("source_span", {})
    span["start_byte"] = _line_col_byte(text, int(span.get("start_line", 1)), int(span.get("start_col", 1)))
    span["end_byte"] = _line_col_byte(text, int(span.get("end_line", 1)), int(span.get("end_col", 1)))
    for child in node.get("children", []):
        _add_byte_spans(child, text)


def _code_mask(text: str) -> tuple[str, list[dict[str, Any]]]:
    """Blank comments and strings while preserving offsets/newlines."""
    out = list(text); diagnostics=[]; i=0
    while i < len(text):
        if text.startswith("//", i):
            end=text.find("\n",i); end=len(text) if end<0 else end
            for j in range(i,end): out[j]=" "
            i=end; continue
        if text.startswith("/*",i):
            end=text.find("*/",i+2)
            if end<0:
                diagnostics.append({"code":"UI-SYN-001","severity":"error","rule":"unterminated_block_comment","line":text.count("\n",0,i)+1,"start_byte":len(text[:i].encode())})
                end=len(text)-2
            for j in range(i,min(len(text),end+2)):
                if text[j] != "\n": out[j]=" "
            i=min(len(text),end+2); continue
        if text[i]=='"':
            start=i; i+=1; escaped=False
            while i<len(text):
                if escaped: escaped=False
                elif text[i]=="\\": escaped=True
                elif text[i]=='"': i+=1; break
                i+=1
            else: diagnostics.append({"code":"UI-SYN-002","severity":"error","rule":"unterminated_string","line":text.count("\n",0,start)+1,"start_byte":len(text[:start].encode())})
            for j in range(start,i):
                if text[j] != "\n": out[j]=" "
            continue
        i+=1
    return "".join(out),diagnostics


def _callback_blocks(text: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Find callback headers only in code, then balance their bodies safely."""
    mask, diagnostics = _code_mask(text)
    result = []
    header = re.compile(r"(?m)^\s*function\s+([A-Za-z_$][\w$:]*)\s*\(([^)]*)\)\s*")
    for match in header.finditer(mask):
        brace = mask.find("{", match.end())
        next_function = header.search(mask, match.end())
        if brace < 0 or (next_function and next_function.start() < brace):
            diagnostics.append({"code":"UI-SYN-003","severity":"error","rule":"callback_missing_body","line":mask.count("\n",0,match.start())+1,"start_byte":len(text[:match.start()].encode())})
            continue
        if brace < 0:
            continue
        depth, quoted, escaped, line_comment, block_comment = 0, False, False, False, False
        index = brace
        while index < len(text):
            ch = text[index]
            nxt = text[index + 1] if index + 1 < len(text) else ""
            if line_comment:
                if ch == "\n": line_comment = False
            elif block_comment:
                if ch == "*" and nxt == "/": block_comment = False; index += 1
            elif quoted:
                if escaped: escaped = False
                elif ch == "\\": escaped = True
                elif ch == '"': quoted = False
            elif ch == "/" and nxt == "/": line_comment = True; index += 1
            elif ch == "/" and nxt == "*": block_comment = True; index += 1
            elif ch == '"': quoted = True
            elif ch == "{": depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            index += 1
        if depth:
            diagnostics.append({"code":"UI-SYN-004","severity":"error","rule":"unterminated_callback_body","line":mask.count("\n",0,match.start())+1,"start_byte":len(text[:match.start()].encode())})
            continue
        start_line = text.count("\n", 0, match.start()) + 1
        end_line = text.count("\n", 0, index + 1) + 1
        result.append({"name": match.group(1), "parameters": match.group(2).strip(),
                       "body": text[brace + 1:index], "start_line": start_line,
                       "end_line": end_line, "start_byte": len(text[:match.start()].encode("utf-8")),
                       "end_byte": len(text[:index + 1].encode("utf-8"))})
    return result,diagnostics


def _safe_callback(fn: dict[str, Any], source: str, related_scenes: dict[str, str] | None = None, related_controls: set[str] | None = None) -> tuple[str | None, list[dict[str, Any]]]:
    """Translate one literal setter using a quote-aware bounded tokenizer."""
    namespace, _, name = fn["name"].partition("::")
    diagnostics = []
    code, lexical_diags = _code_mask(fn["body"])
    if lexical_diags:
        return None, [{"code":item["code"],"severity":"error","rule":item["rule"],"line":fn["start_line"]+item["line"]-1,"message":"Malformed callback lexical construct"} for item in lexical_diags]
    owner_add = re.fullmatch(r"\s*%this\s*\.\s*add\s*\(\s*([A-Za-z_]\w*)\s*\)\s*;?\s*", code)
    if owner_add:
        gd_name = _gd_identifier(name)
        owner = namespace if namespace and related_controls is not None and namespace in related_controls else ""
        return (f'func {gd_name}() -> void:\n\tvar runtime: Node = get_node_or_null("ConvertedGuiRuntime")\n\tif runtime != null:\n\t\truntime.call("attach_child", {json.dumps(owner)}, {json.dumps(owner_add.group(1))})', [])
    tokens=[]; i=0; body=fn["body"]
    while i<len(body):
        if body[i].isspace(): i+=1; continue
        if body[i]=='"':
            start=i; i+=1; escaped=False
            while i<len(body):
                if escaped: escaped=False
                elif body[i]=="\\": escaped=True
                elif body[i]=='"': i+=1; break
                i+=1
            tokens.append(("STRING",body[start:i])); continue
        if body.startswith("//",i):
            end=body.find("\n",i); i=len(body) if end<0 else end; continue
        if body.startswith("/*",i):
            end=body.find("*/",i+2); i=len(body) if end<0 else end+2; continue
        ident=re.match(r"[%$]?(?:[A-Za-z_][\w]*|\d+)",body[i:])
        if ident: tokens.append(("IDENT",ident.group(0))); i+=len(ident.group(0)); continue
        if body[i] in ".();,": tokens.append((body[i],body[i])); i+=1; continue
        tokens.append(("OTHER",body[i])); i+=1
    sig=tokens
    if sig and sig[-1][0] == ";": sig=sig[:-1]
    if len(sig) < 5 or sig[0][0] != "IDENT" or sig[1][0] != "." or sig[2][0] != "IDENT" or sig[3][0] != "(" or sig[-1][0] != ")":
        diagnostics.append({"code":"UI-CB-001","severity":"error","rule":"unsupported_callback","line":fn["start_line"],"message":f"Callback {fn['name']} is retained inert; body is outside the safe literal setter subset"})
        return None, diagnostics
    control, method=sig[0][1],sig[2][1]
    if control.startswith("%"):
        diagnostics.append({"code":"UI-CB-001","severity":"error","rule":"unsupported_callback_target","line":fn["start_line"],"message":"Instance-relative Torque callback target is unsupported"}); return None,diagnostics
    if related_controls is not None and control not in related_controls:
        return None,[{"code":"UI-CB-006","severity":"error","rule":"callback_target_outside_root","line":fn["start_line"],"message":f"Callback target {control} is not declared under its root scope"}]
    if method == "add":
        if len(sig) != 5 or sig[4][0] != "IDENT":
            return None,[{"code":"UI-CB-005","severity":"error","rule":"unsupported_add_semantics","line":fn["start_line"],"message":"add requires a statically named child"}]
        gd_name = _gd_identifier(name)
        gd = f'func {gd_name}() -> void:\n\tvar runtime: Node = get_node_or_null("ConvertedGuiRuntime")\n\tif runtime != null:\n\t\truntime.call("attach_child", {json.dumps(control)}, {json.dumps(sig[4][1])})'
        return gd, diagnostics
    if method not in SAFE_METHODS:
        diagnostics.append({"code":"UI-CB-001","severity":"error","rule":"unsupported_callback_call","line":fn["start_line"],"message":f"Call {method} is not in the supported callback subset"}); return None,diagnostics
    runtime_method,value_type=SAFE_METHODS[method]
    if method in ("show","hide"):
        if len(sig) != 5:
            return None,[{"code":"UI-CB-001","severity":"error","rule":"unsupported_callback","line":fn["start_line"],"message":"Malformed visibility callback"}]
        args=json.dumps(control)
        gd_name = _gd_identifier(name)
    else:
        if len(sig) != 6 or sig[4][0] not in ("STRING","IDENT") or sig[5][0] != ")":
            return None,[{"code":"UI-CB-001","severity":"error","rule":"unsupported_callback_arguments","line":fn["start_line"],"message":f"{method} requires one literal argument"}]
        kind,raw=sig[4]
        if kind == "STRING":
            if value_type != "string":
                return None,[{"code":"UI-CB-002","severity":"error","rule":"callback_type_mismatch","line":fn["start_line"],"message":f"{method} requires a boolean literal"}]
            value=json.dumps(decode_torque_string(raw),ensure_ascii=False)
            args=f"{json.dumps(control)}, {value}"
        elif value_type=="bool" and raw in ("0","1"):
            args=f"{json.dumps(control)}, {str(raw=='1').lower()}"
        else:
            return None,[{"code":"UI-CB-003","severity":"error","rule":"callback_dynamic_value","line":fn["start_line"],"message":f"{method} argument is not a supported literal"}]
        gd_name = _gd_identifier(name)
        # The supported class callbacks are connected to no-argument Godot UI
        # signals. Torque's implicit %this is not a Godot signal argument.
    gd = f"func {gd_name}() -> void:\n\tvar runtime: Node = get_node_or_null(\"ConvertedGuiRuntime\")\n\tif runtime != null:\n\t\truntime.call(\"{runtime_method}\", {args})"
    return gd, diagnostics


def _patch_scene(scene_text: str, script_res: str, has_callbacks: bool) -> str:
    lines = scene_text.splitlines()
    insert_at = 1
    lines.insert(insert_at, f'[ext_resource type="Script" path="{script_res}" id="converted_callbacks"]')
    root = next((i for i, line in enumerate(lines) if line.startswith("[node ") and "parent=" not in line), None)
    if root is not None and has_callbacks:
        lines.insert(root + 1, 'script = ExtResource("converted_callbacks")')
        root += 1
    if root is not None:
        lines.insert(2, '[ext_resource type="Script" path="res://scripts/converted_gui_runtime.gd" id="converted_runtime"]')
        lines.insert(3, '[ext_resource type="Script" path="res://scripts/converted_gui_commands.gd" id="converted_commands"]')
        lines.extend(["", '[node name="ConvertedGuiCommands" type="Node" parent="."]',
                      'script = ExtResource("converted_commands")', "",
                      '[node name="ConvertedGuiRuntime" type="Node" parent="."]',
                      'script = ExtResource("converted_runtime")'])
    return "\n".join(lines) + "\n"


def _callback_connections(root: dict[str, Any], nodes: list[dict[str, Any]], callbacks: list[dict[str, Any]]) -> list[str]:
    callable_names = {_gd_identifier(item["name"].split("::")[-1]) for item in callbacks}
    by_source_name = {}
    def walk(obj):
        props = {key.lower(): value.get("decoded_value", "") for key, value in obj.get("effective_properties", {}).items()}
        node_name = re.sub(r"[^A-Za-z0-9_]", "_", obj.get("name") or props.get("internalname", ""))
        for key in ("command", "altcommand"):
            command = props.get(key, "")
            match = re.fullmatch(r"([A-Za-z_$][\w$:]*)\s*\(\s*\)\s*;?", command)
            if match:
                by_source_name.setdefault(node_name, []).append(_gd_identifier(match.group(1).split("::")[-1]))
        for child in obj.get("children", []): walk(child)
    walk(root)
    connections=[]
    for node in nodes:
        if node["type"] not in ("Button", "TextureButton", "CheckBox", "CheckButton"):
            continue
        for method in by_source_name.get(node["name"], []):
            if method in callable_names:
                source = node["name"] if node["parent"] == "." else f'{node["parent"]}/{node["name"]}'
                connections.append(f'[connection signal="pressed" from="{source}" to="." method="{method}"]')
    for callback in callbacks:
        if callback["name"].split("::")[-1].lower()=="onwake":
            method=_gd_identifier(callback["name"].split("::")[-1])
            connections.append(f'[connection signal="ready" from="." to="." method="{method}"]')
    return sorted(set(connections))


def _color_literal(value: str) -> str | None:
    try:
        parts=[float(part) for part in value.split()]
        if len(parts)==3: parts.append(255.0)
        if len(parts)!=4 or any(not 0 <= part <= 255 for part in parts): return None
        return "Color("+", ".join(f"{part/255.0:.6f}" for part in parts)+")"
    except ValueError: return None


def _compile_profiles(source: Path, output: Path, resource_prefix: str, bitmap_resolver=None) -> tuple[dict[str,str],list[dict[str,Any]],list[dict[str,Any]]]:
    """Compile the two canonical Torque profile declarations into deterministic Theme resources."""
    theme_paths={}; profile_records=[]; diagnostics=[]; declarations={}; source_texts={}
    for face,weight in (("Arial",400),("Arial_Bold",700)):
        font_path=output/"fonts"/(face+".tres")
        font_path.parent.mkdir(parents=True,exist_ok=True)
        font_path.write_text('[gd_resource type="SystemFont" format=3]\n\n[resource]\nfont_names = PackedStringArray("Arial")\nfont_weight = '+str(weight)+'\n',encoding="utf-8")
    source_profile_path = Path(__file__).resolve().parents[2] / "profiles/source-profile.json"
    source_profile = json.loads(source_profile_path.read_text())
    profile_files = [source / relative for relative in source_profile["profile_files"]]
    profile_inputs = source_profile.get("input_bindings", [])
    existing_profile_inputs = [source / item["path"] for item in profile_inputs if (source / item["path"]).is_file()]
    profile_inputs_complete = len(existing_profile_inputs) == len(profile_inputs) and bool(profile_inputs)
    if profile_inputs_complete:
        mismatches = [item["path"] for item in profile_inputs
                      if hashlib.sha256((source / item["path"]).read_bytes()).hexdigest() != item["sha256"]]
        if mismatches:
            diagnostics.append({"code": "UI-PROFILE-008", "severity": "error",
                                "rule": "source_profile_input_hash_mismatch",
                                "files": mismatches,
                                "message": "Selected source profile inputs do not match the recorded hashes."})
    for profile_file in profile_files:
        if not profile_file.is_file(): continue
        text=profile_file.read_text(encoding="utf-8"); source_texts[profile_file.relative_to(source).as_posix()]=text
        parser=TorqueGuiParser(TorqueLexer(text,file_path=profile_file.relative_to(source).as_posix()).tokens,file_path=profile_file.relative_to(source).as_posix())
        for obj in parser.parse_file():
            if obj.get("class")=="GuiControlProfile" and obj.get("name"):
                _add_byte_spans(obj,text); declarations[obj["name"]]=obj
    resolved={}
    def resolve(name, trail=()):
        if name in resolved: return resolved[name]
        if name in trail: raise ValueError("cyclic profile inheritance: "+" -> ".join(trail+(name,)))
        obj=declarations[name]; base=obj.get("base_profile") or ("GuiDefaultProfile" if name!="GuiDefaultProfile" and "GuiDefaultProfile" in declarations else "")
        if base and base not in declarations: raise ValueError("missing base profile "+base)
        props=dict(resolve(base,trail+(name,))) if base else {}
        props.update({k.lower():v["decoded_value"] for k,v in obj.get("effective_properties",{}).items()})
        resolved[name]=props; return props
    for name,obj in declarations.items():
            profile_file=source/obj["source_span"]["file"]; text=source_texts[obj["source_span"]["file"]]
            try: props=resolve(name)
            except ValueError as exc:
                diagnostics.append({"code":"UI-PROFILE-002","severity":"error","rule":"profile_inheritance_invalid","profile":name,"message":str(exc)})
                continue
            safe=_gd_identifier(name); rel=f"themes/{safe}.tres"; dest=output/rel
            font_states=[
                ("font_color",props.get("fontcolor",props.get("fontcolors[0]",""))),
                ("font_hover_color",props.get("fontcolorhl",props.get("fontcolors[1]",""))),
                ("font_pressed_color",props.get("fontcolors[2]","")),
                ("font_disabled_color",props.get("fontcolorna",props.get("fontcolors[3]",""))),
            ]
            size=props.get("fontsize","")
            body=['[gd_resource type="Theme" format=3]','', '; source='+profile_file.relative_to(source).as_posix()+f':{obj["source_span"]["start_line"]}-{obj["source_span"]["end_line"]}']
            fill=_color_literal(props.get("fillcolors[0]",props.get("fillcolor",""))) if props.get("opaque")=="1" else "Color(0, 0, 0, 0)"
            border_color=_color_literal(props.get("bordercolor",""))
            if fill:
                body += ['', '[sub_resource type="StyleBoxFlat" id="ProfilePanel"]', f'bg_color = {fill}']
                border_width=int(props.get("border","0")) if props.get("border","").isdigit() else 0
                if border_width:
                    body.extend(f"border_width_{edge} = {int(props.get('borderthickness','1'))}" for edge in ("left","top","right","bottom"))
                if border_color: body.append(f'border_color = {border_color}')
            state_resources,state_bindings=flat_theme_states(props)
            font_face=props.get("fonttype","Arial")
            family=font_face.replace(" Bold", "").replace(" Italic", "")
            body += state_resources
            # NOTE: RichTextLabel has separate face slots. A default_font alone
            # leaves [b]/[i] spans using the engine's unrelated fallback family.
            for face_id, weight, italic in (
                ("SourceFont", 700 if "bold" in font_face.lower() else 400, "italic" in font_face.lower()),
                ("SourceBold", 700, False), ("SourceItalic", 400, True), ("SourceBoldItalic", 700, True),
            ):
                body += ['', f'[sub_resource type="SystemFont" id="{face_id}"]', 'font_names = PackedStringArray('+json.dumps(family)+')', 'font_weight = '+str(weight), 'font_italic = '+str(italic).lower()]
            body += ['', '[resource]', 'default_font = SubResource("SourceFont")'] + state_bindings
            for slot, face_id in (("normal_font", "SourceFont"), ("bold_font", "SourceBold"), ("italics_font", "SourceItalic"), ("bold_italics_font", "SourceBoldItalic")):
                body.append(f'RichTextLabel/fonts/{slot} = SubResource("{face_id}")')
            for item_name, raw_color in font_states:
                color=_color_literal(raw_color)
                if color:
                    for cls in ("Label","Button","LineEdit","CheckBox","OptionButton","ItemList","TabContainer","RichTextLabel","PopupMenu"):
                        body.append(f"{cls}/colors/{item_name} = {color}")
                    if item_name=="font_color":
                        body.append(f"RichTextLabel/colors/default_color = {color}")
            cursor_color=_color_literal(props.get("cursorcolor",""))
            if cursor_color: body.append(f"LineEdit/colors/caret_color = {cursor_color}")
            if size.isdigit():
                # TODO: Scale Torque 72-DPI point sizes to 96-DPI Godot pixel em-heights (0.75x ratio)
                scaled_size = max(9, int(round(float(size) * 0.75)))
                for cls in ("Label","Button","LineEdit","CheckBox","OptionButton","ItemList","TabContainer","RichTextLabel","PopupMenu"):
                    body.append(f"{cls}/font_sizes/font_size = {scaled_size}")
            if fill:
                body += ['Panel/styles/panel = SubResource("ProfilePanel")', 'PanelContainer/styles/panel = SubResource("ProfilePanel")']
            if name=="GuiProgressProfile":
                progress_resources=[]
                for state,state_fill in (("background","Color(0, 0, 0, 0)"),("fill",_color_literal(props["fillcolor"]))):
                    progress_resources += [f'[sub_resource type="StyleBoxFlat" id="Progress_{state}"]',f'bg_color = {state_fill}']
                    if state=="background":
                        progress_resources += [f'border_color = {_color_literal(props["bordercolor"])}']
                        progress_resources += [f'border_width_{edge} = 1' for edge in ("left","top","right","bottom")]
                    progress_resources += [f'content_margin_{edge} = 0.0' for edge in ("left","top","right","bottom")]
                    body.append(f'ProgressBar/styles/{state} = SubResource("Progress_{state}")')
                body[body.index('[resource]'):body.index('[resource]')]=progress_resources
            dest.parent.mkdir(parents=True,exist_ok=True); dest.write_text("\n".join(body)+"\n",encoding="utf-8")
            resource=resource_prefix.rstrip("/")+"/"+rel
            theme_paths[name]=resource
            property_records=[]
            for assignment in obj.get("assignments",[]):
                start,end=_assignment_byte_span(text,assignment["line"],assignment["col"],assignment["property"])
                property_records.append({"property":assignment["property"],"value":assignment["decoded_value"],"source_span":{"file":obj["source_span"]["file"],"start_line":assignment["line"],"end_line":assignment["line"],"start_byte":start,"end_byte":end}})
            atlas={}; bitmap=props.get("bitmap",""); bitmap_error=""
            if bitmap and bitmap_resolver is not None:
                normalized=bitmap.replace("onverse/data/live_assets/","~/data/live_assets/")
                result=bitmap_resolver.resolve(normalized)
                if result.get("resource_path"):
                    relative=result["source_relative_path"]
                    atlas={"resource_path":result["resource_path"],"source_relative_path":relative,"source_sha256":bitmap_resolver.records[relative]["source_sha256"]}
                    if props.get("hasbitmaparray")=="1" or name in source_profile["slider"]["profile_names"]:
                        try:
                            atlas["rectangles"]=bitmap_rectangles(bitmap_resolver.source_root/relative); atlas["evidence"]=ATLAS_EVIDENCE; atlas["source_profile"] = source_profile; atlas["source_profile_sha256"] = hashlib.sha256(source_profile_path.read_bytes()).hexdigest()
                            staged_img = output / "assets/live_assets" / relative
                            # TODO: Clear delimiter separator pixels outside valid slices to prevent bilinear bleed
                            if staged_img.exists():
                                clear_bitmap_array_separators(staged_img, atlas["rectangles"])
                            atlas_rel=f"atlases/{safe}"
                            atlas["slices"]=write_atlas_resources(bitmap_resolver.source_root/relative,output/atlas_rel,atlas["resource_path"],resource_prefix+"/"+atlas_rel)
                        except ValueError as exc: bitmap_error=str(exc)
                else: bitmap_error=result.get("diagnostic","unresolved bitmap")
            elif bitmap: bitmap_error="profile bitmap requires read-only source asset root"
            # Profile icon/track state bindings use the exact decoded atlas indices.
            extra_resources=[]; extra_bindings=[]
            slices=atlas.get("slices",[])
            if name in ("GuiCheckBoxProfile","GuiRadioProfile") and len(slices)==4:
                for index in range(4):extra_resources.append(f'[ext_resource type="Texture2D" path="{slices[index]["resource_path"]}" id="Check{index}"]')
                for icon,index in (("unchecked",0),("checked",1),("unchecked_disabled",2),("checked_disabled",2)):
                    extra_bindings.append(f'CheckBox/icons/{icon} = ExtResource("Check{index}")')
                    extra_bindings.append(f'CheckBox/icons/radio_{icon} = ExtResource("Check{index}")')
                for icon,index in (("held_unchecked",2),("held_checked",3)):
                    extra_bindings.append(f'CheckBox/icons/{icon} = ExtResource("Check{index}")')
                atlas["state_mapping"]={"unchecked":0,"checked":1,"depressed_unchecked":2,"depressed_checked":3,"disabled":2}
            if name in source_profile["slider"]["profile_names"] and len(slices)==5:
                track_rel=f"atlases/{safe}/track.png"
                left,right=compose_slider_track(bitmap_resolver.source_root/atlas["source_relative_path"],atlas["rectangles"],output/track_rel)
                extra_resources.extend([f'[ext_resource type="Texture2D" path="{resource_prefix}/{track_rel}" id="SliderTrack"]',f'[ext_resource type="Texture2D" path="{slices[3]["resource_path"]}" id="SliderNormal"]',f'[ext_resource type="Texture2D" path="{slices[4]["resource_path"]}" id="SliderHover"]'])
                resource_at=body.index('[resource]')
                body[resource_at:resource_at]=['[sub_resource type="StyleBoxTexture" id="SliderRail"]','texture = ExtResource("SliderTrack")',f'texture_margin_left = {left}',f'texture_margin_right = {right}','[sub_resource type="StyleBoxEmpty" id="SliderEmpty"]']
                extra_bindings.extend(['HSlider/styles/slider = SubResource("SliderRail")','HSlider/styles/grabber_area = SubResource("SliderEmpty")','HSlider/styles/grabber_area_highlight = SubResource("SliderEmpty")','HSlider/icons/grabber = ExtResource("SliderNormal")','HSlider/icons/grabber_highlight = ExtResource("SliderHover")','HSlider/icons/grabber_disabled = ExtResource("SliderNormal")'])
                # Native HSlider draws transparent zero-size resources; reusable
                # script draws the real source thumb with intentional overflow.
                body[body.index('[resource]'):body.index('[resource]')]=['[sub_resource type="ImageTexture" id="SliderBlank"]']
                extra_bindings.extend(['HSlider/styles/slider = SubResource("SliderEmpty")','HSlider/icons/grabber = SubResource("SliderBlank")','HSlider/icons/grabber_highlight = SubResource("SliderBlank")','HSlider/icons/grabber_disabled = SubResource("SliderBlank")'])
                atlas["state_mapping"]={"track_left":0,"track_center":1,"track_right":2,"thumb_normal":3,"thumb_hover":4}
            if len(slices)==source_profile["scroll"]["rectangle_count"]:
                # TODO: TGE GuiScrollCtrl 39-slice roles: track=15, thumb=[6,9,12] (top cap, middle, bottom cap)
                for axis,cls,arrow0,arrow1,page,thumb in (("v","VScrollBar",0,3,15,[6,9,12]),("h","HScrollBar",18,21,33,[24,27,30])):
                    for icon,base in (("decrement",arrow0),("increment",arrow1)):
                        for suffix,state in (("",0),("_highlight",1),("_pressed",1)):
                            eid=f"{axis}_{icon}_{state}"
                            line=f'[ext_resource type="Texture2D" path="{slices[base+state]["resource_path"]}" id="{eid}"]'
                            if line not in extra_resources:extra_resources.append(line)
                            extra_bindings.append(f'{cls}/icons/{icon}{suffix} = ExtResource("{eid}")')
                    page_id=f"{axis}_page"
                    extra_resources.append(f'[ext_resource type="Texture2D" path="{slices[page]["resource_path"]}" id="{page_id}"]')
                    skin_resources=[f'[sub_resource type="StyleBoxTexture" id="{axis}_track"]',f'texture = ExtResource("{page_id}")']
                    extra_bindings.extend([f'{cls}/styles/scroll = SubResource("{axis}_track")',f'{cls}/styles/scroll_focus = SubResource("{axis}_track")'])
                    for suffix,state in (("",0),("_highlight",1),("_pressed",1)):
                        thumb_rel=f"atlases/{safe}/{axis}_thumb_{state}.png"; thumb_id=f"{axis}_thumb_{state}"; style_id=f"{axis}_grabber{suffix}"
                        first,last=compose_scroll_thumb(bitmap_resolver.source_root/atlas["source_relative_path"],atlas["rectangles"],[i+state for i in thumb],axis=="v",output/thumb_rel)
                        line=f'[ext_resource type="Texture2D" path="{resource_prefix}/{thumb_rel}" id="{thumb_id}"]'
                        if line not in extra_resources:extra_resources.append(line)
                        skin_resources.extend([f'[sub_resource type="StyleBoxTexture" id="{style_id}"]',f'texture = ExtResource("{thumb_id}")',f'texture_margin_{"top" if axis=="v" else "left"} = {first}',f'texture_margin_{"bottom" if axis=="v" else "right"} = {last}'])
                        extra_bindings.append(f'{cls}/styles/grabber{suffix} = SubResource("{style_id}")')
                    body[body.index('[resource]'):body.index('[resource]')]=skin_resources
                atlas["state_mapping"]={"up":0,"down":3,"v_page":15,"v_thumb":[6,9,12],"left":18,"right":21,"h_page":33,"h_thumb":[24,27,30],"resize":36,"states":["normal","highlight","disabled"]}
            if extra_resources or extra_bindings:
                body[1:1]=extra_resources
                body.extend(extra_bindings)
                dest.write_text("\n".join(body)+"\n",encoding="utf-8")
            profile_records.append({"name":name,"base_profile":obj.get("base_profile") or ("GuiDefaultProfile" if name!="GuiDefaultProfile" and "GuiDefaultProfile" in declarations else ""),"effective_properties":props,"atlas":atlas,"bitmap_error":bitmap_error,"source_file":obj["source_span"]["file"],"source_span":obj["source_span"],"properties":property_records,"source_sha256":hashlib.sha256(profile_file.read_bytes()).hexdigest(),"theme":rel,"theme_sha256":hashlib.sha256(dest.read_bytes()).hexdigest(),"fallback_font":props.get("fonttype",""),"source_profile_inputs_status":"hash_verified" if profile_inputs_complete and not mismatches else "input_set_incomplete_or_mismatched","source_profile_inputs":profile_inputs})
            if props.get("fonttype"):
                diagnostics.append({"code":"UI-PROFILE-001","severity":"warning","rule":"font_face_fallback","file":obj["source_span"]["file"],"line":obj["source_span"]["start_line"],"message":f"Torque font face {props['fonttype']} requests the named SystemFont with explicit platform font fallback"})
    return theme_paths,profile_records,diagnostics


def convert_corpus(source_root: str | Path, output_dir: str | Path, project_root: str | Path, *, resource_prefix: str | None = None, source_asset_root: str | Path | None = None, screens: list[str] | None = None) -> dict[str, Any]:
    source = Path(source_root).resolve(); output = Path(output_dir).resolve(); project = Path(project_root).resolve()
    if not source.is_dir(): raise FileNotFoundError(source)
    if source_asset_root is not None:
        asset_root = Path(source_asset_root).resolve(strict=True)
        if output.is_relative_to(asset_root) or asset_root.is_relative_to(output):
            raise ValueError("conversion output must not overlap the read-only source asset tree")
    if output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError("conversion output must not overlap the read-only source tree")
    if output.is_relative_to(project):
        inferred_prefix = "res://" + output.relative_to(project).as_posix()
        if resource_prefix and resource_prefix.rstrip("/") != inferred_prefix:
            raise ValueError("resource_prefix conflicts with the output directory inside project_root")
        resource_prefix = inferred_prefix
    elif not resource_prefix or not resource_prefix.startswith("res://"):
        raise ValueError("output outside project_root requires --resource-prefix naming its installed res:// location")
    resource_prefix = resource_prefix.rstrip("/")
    bitmap_resolver = TorqueBitmapResolver(source_asset_root, output, resource_prefix) if source_asset_root is not None else None
    all_gui_files = sorted(source.rglob("*.gui"), key=lambda p: p.as_posix().casefold())
    roots_global: dict[str, list[str]] = collections.defaultdict(list)
    callbacks_global: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for candidate in all_gui_files:
        try: global_text=candidate.read_text(encoding="utf-8")
        except (OSError,UnicodeError): continue
        global_rel=_source_relative(candidate,source)
        global_callbacks,_=_callback_blocks(global_text)
        global_mask,_=_code_mask(global_text); global_func=re.search(r"(?m)^\s*function\b",global_mask)
        global_object_text=global_text[:global_func.start()] if global_func else global_text
        global_decls=TorqueGuiParser(TorqueLexer(global_object_text,file_path=global_rel).tokens,file_path=global_rel).parse_file()
        for obj in global_decls:
            if not obj.get("is_profile") and obj.get("name"):
                roots_global[obj["name"]].append(global_rel)
        for fn in global_callbacks:
            fn["source_file"]=global_rel
            callbacks_global[fn["name"].partition("::")[0]].append(fn)
    for owner, functions in list(callbacks_global.items()):
        unique={}
        for fn in functions:
            key=(fn["name"], re.sub(r"\s+", " ", fn["body"]).strip())
            if key not in unique:
                fn["source_files"]=[fn["source_file"]]
                unique[key]=fn
            elif fn["source_file"] not in unique[key]["source_files"]:
                unique[key]["source_files"].append(fn["source_file"])
        callbacks_global[owner]=[unique[key] for key in sorted(unique)]
    requested = {Path(item).as_posix().casefold() for item in (screens or [])}
    dependency_screens=set()
    if requested:
        for owner_name, callbacks in callbacks_global.items():
            if not roots_global.get(owner_name): continue
            if any(any(path.casefold() in requested for path in fn.get("source_files",[fn.get("source_file","")])) for fn in callbacks):
                dependency_screens.update(path.casefold() for path in roots_global[owner_name])
    selected = requested | dependency_screens
    gui_files = [p for p in all_gui_files if not requested or _source_relative(p, source).casefold() in selected]
    if requested:
        found = {_source_relative(p, source).casefold() for p in all_gui_files}
        missing = sorted(requested - found)
        if missing: raise FileNotFoundError("requested screen(s) not found: " + ", ".join(missing))
    output.mkdir(parents=True, exist_ok=True)
    scenes_dir, ir_dir, scripts_dir = output / "scenes", output / "ir", output / "callbacks"
    for path in (scenes_dir, ir_dir, scripts_dir): path.mkdir(parents=True, exist_ok=True)
    profile_themes, profile_records, profile_diagnostics = _compile_profiles(source, output, resource_prefix, bitmap_resolver)
    classes, properties, callback_counts, diagnostics = collections.Counter(), collections.Counter(), collections.Counter(), []
    files_with_parse_errors = 0
    file_records = []; total_objects = total_assignments = 0
    for gui in gui_files:
        relative = _source_relative(gui, source)
        selected_stem=Path(relative).as_posix().replace("/","__")[:-4]
        for stale in scenes_dir.glob(selected_stem+"__*.tscn"):
            stale.unlink()
        for stale in scripts_dir.glob(selected_stem+"__*.gd"):
            stale.unlink()
        source_bytes = gui.read_bytes()
        digest = hashlib.sha256(source_bytes).hexdigest()
        source_valid_utf8=True
        try: text=source_bytes.decode("utf-8",errors="strict")
        except UnicodeDecodeError as exc:
            source_valid_utf8=False
            text=source_bytes.decode("utf-8",errors="replace")
            diagnostics.append({"code":"UI-SRC-001","severity":"error","rule":"invalid_utf8","file":relative,"line":source_bytes[:exc.start].count(b"\n")+1,"byte_offset":exc.start,"message":"GUI source is not valid UTF-8; original byte hash retained and scene generation is blocked"})
            files_with_parse_errors += 1
        callback_matches,callback_scan_diags = _callback_blocks(text)
        # The callback scanner keeps source line spans; split at first function
        # declaration for the existing object parser.
        code_mask,_ = _code_mask(text)
        function_match = re.search(r"(?m)^\s*function\b", code_mask)
        object_text = text[:function_match.start()] if function_match else text
        lexer = TorqueLexer(object_text, file_path=relative)
        parser = TorqueGuiParser(lexer.tokens, file_path=relative)
        declarations = parser.parse_file()
        for declaration in declarations:
            _add_byte_spans(declaration, text)
        local_diags = list(lexer.diagnostics) + list(parser.diagnostics) + callback_scan_diags
        if any(item.get("severity") == "error" for item in local_diags):
            files_with_parse_errors += 1
        profiles = [d for d in declarations if d.get("is_profile")]
        roots = [d for d in declarations if not d.get("is_profile")]
        relative_stem = Path(relative).as_posix().replace("/", "__")[:-4]
        related_controls: set[str] = set()
        def collect_names(node: dict[str, Any], names: set[str]) -> None:
            effective = {key.lower(): value.get("decoded_value", "") for key, value in node.get("effective_properties", {}).items()}
            name = node.get("name") or effective.get("internalname", "")
            if name: names.add(re.sub(r"[^A-Za-z0-9_]", "_", name))
            for child in node.get("children", []): collect_names(child,names)
        callback_records = []; bound_callback_names=set()
        for fn in callback_matches:
            callback_counts["discovered"] += 1
            namespace=fn["name"].partition("::")[0]
            callback_records.append({k:v for k,v in fn.items() if k != "body"} | {"body":fn["body"],"namespace":namespace,"disposition":"blocked_unbound"})
        command_records=[]
        for d in declarations:
            def count_node(node):
                nonlocal total_assignments, total_objects
                classes[node["class"]] += 1
                total_objects += 1
                for assignment in node.get("assignments", []):
                    properties[assignment["property"]] += 1
                    total_assignments += 1
                    if assignment["property"].lower() in {"command","altcommand","rightmousecommand","closecommand","helpcommand"} and assignment["decoded_value"].strip():
                        command=assignment["decoded_value"].strip()
                        span_start,span_end=_assignment_byte_span(text,assignment["line"],assignment["col"],assignment["property"])
                        command_records.append({"property":assignment["property"],"value":command,"registry_key":command_registry_key(command),"control":node.get("name"),"source_span":{"file":relative,"start_line":assignment["line"],"end_line":assignment["line"],"start_byte":span_start,"end_byte":span_end},"disposition":"registry_bound" if command_registry_key(command) else "unsupported_inert"})
                for child in node.get("children", []): count_node(child)
            count_node(d)
        root_scenes = []; processed_callback_bytes=set()
        roots_by_name=collections.Counter(root.get("name") or "" for root in roots)
        for i, root in enumerate(roots if source_valid_utf8 else []):
            root_name=root.get("name") or ""
            root_callbacks=[fn for fn in callbacks_global.get(root_name, []) if len(roots_global.get(root_name, [])) == 1]
            # The file that declares the container keeps its own callbacks when another file redefines one.
            root_callbacks.sort(key=lambda fn: fn.get("source_file",relative) != relative)
            related_controls=set(); collect_names(root,related_controls)
            callbacks_gd=[]; translated_callbacks=[]; seen_gd_names={}
            for fn in root_callbacks:
                if fn.get("source_file",relative) != relative:
                    callback_counts["discovered"] += 1
                    callback_records.append({k:v for k,v in fn.items() if k != "body"} | {"body":fn["body"],"namespace":fn["name"].partition("::")[0],"disposition":"blocked_unbound"})
                gd_name=_gd_identifier(fn["name"].partition("::")[-1])
                if gd_name in seen_gd_names:
                    # Original bug kept visible, not blocking: Directory_Casino.gui redefines Directory_IceFall_Container::onWake
                    # (directoryGUI.cs execs it after Directory_IceFall.gui). The declaring file's definition stays; the foreign one is inert.
                    foreign_redefinition = fn.get("source_file",relative) != relative
                    local_diags.append({"code":"UI-CB-008","severity":"warning" if foreign_redefinition else "error","rule":"duplicate_generated_callback_name","file":relative,"line":fn["start_line"],"start_byte":fn["start_byte"],"end_byte":fn["end_byte"],"message":f"Callback name {fn['name']} collides with {seen_gd_names[gd_name]} after GDScript name normalization"})
                    record=next(item for item in callback_records if item["name"]==fn["name"] and item["start_byte"]==fn["start_byte"] and item.get("source_file",relative)==fn.get("source_file",relative))
                    record["disposition"]="unsupported_inert"
                    processed_callback_bytes.add(fn["start_byte"]); callback_counts["blocked"]+=1
                    continue
                seen_gd_names[gd_name]=fn["name"]
                gd,cb_diags=_safe_callback(fn,fn.get("source_file",relative),None,related_controls)
                local_diags.extend({**item,"file":fn.get("source_file",relative),"start_byte":fn["start_byte"],"end_byte":fn["end_byte"]} for item in cb_diags)
                record=next(item for item in callback_records if item["name"]==fn["name"] and item["start_byte"]==fn["start_byte"] and item.get("source_file",relative)==fn.get("source_file",relative))
                record["disposition"]="transpiled" if gd else "unsupported_inert"
                processed_callback_bytes.add(fn["start_byte"])
                if gd:
                    callback_counts["transpiled"]+=1; callbacks_gd.append(gd); translated_callbacks.append(fn); bound_callback_names.add(fn["name"])
                else: callback_counts["blocked"]+=1
            stem = relative_stem
            gen = GodotSceneGenerator(root, base_project_dir=project, bitmap_resolver=bitmap_resolver, profile_themes=profile_themes, profile_data={record["name"]:record for record in profile_records})
            tscn = gen.generate()
            stem = relative_stem
            suffix = re.sub(r"[^A-Za-z0-9_]", "_", root.get("name") or str(i+1))
            scene_rel = f"scenes/{stem}__{suffix}.tscn"
            scene_path = output / scene_rel
            script_rel = f"callbacks/{stem}__{suffix}.gd"
            script_path = output / script_rel
            # Preserve all callbacks in sidecar IR; only emit executable funcs
            # whose full body met the exact supported grammar.
            script_path.parent.mkdir(parents=True, exist_ok=True)
            script_path.write_text("extends Control\n\n" + "\n\n".join(callbacks_gd) + ("\n" if callbacks_gd else ""), encoding="utf-8")
            script_res = resource_prefix + "/" + script_rel
            patched = _patch_scene(tscn, script_res, bool(callbacks_gd))
            connected = _callback_connections(root, gen.nodes, translated_callbacks) if callbacks_gd else []
            if connected: patched += "\n" + "\n".join(connected) + "\n"
            local_diags.extend(gen.diagnostics)
            # Publish a screen only after its own blocking gate passes. Its IR
            # and diagnostics remain in the inventory when publication fails.
            if not any(item.get("severity") == "error" for item in local_diags):
                scene_path.parent.mkdir(parents=True, exist_ok=True); scene_path.write_text(patched, encoding="utf-8")
                root_scenes.append({"scene":scene_rel,"scene_sha256":hashlib.sha256(patched.encode()).hexdigest(),"callback_script":script_rel,"callback_script_sha256":hashlib.sha256(script_path.read_bytes()).hexdigest(),"class":root["class"],"name":root["name"]})
        for fn in callback_matches:
            if fn["start_byte"] not in processed_callback_bytes and fn["name"].partition("::")[0] not in roots_global:
                callback_counts["blocked"]+=1
                owner=fn["name"].partition("::")[0]
                ambiguous=roots_by_name[owner] > 1
                local_diags.append({"code":"UI-CB-007","severity":"error","rule":"callback_root_ambiguous" if ambiguous else "callback_root_unresolved","file":relative,"line":fn["start_line"],"start_byte":fn["start_byte"],"end_byte":fn["end_byte"],"message":f"Callback owner namespace {owner} matches multiple serialized roots" if ambiguous else f"Callback owner namespace {owner} does not match a serialized root"})
            elif fn["start_byte"] not in processed_callback_bytes:
                callback_counts["cross_file_resolved"] += 1
        for command in command_records:
            pass # Commands are registry metadata; unsupported syntax remains inert and non-blocking.
        record = {"source_file":relative,"source_sha256":digest,"source_span":{"file":relative,"start_line":1,"end_line":len(text.splitlines()),"start_byte":0,"end_byte":len(text.encode("utf-8"))},
                  "profiles":profiles,"roots":roots,"callbacks":callback_records,"commands":command_records,"scenes":root_scenes,"diagnostics":local_diags}
        ir_path = ir_dir / (Path(relative).as_posix().replace("/", "__") + ".json")
        ir_path.write_text(json.dumps(record, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        file_records.append({"source_file":relative,"source_sha256":digest,"ir":ir_path.relative_to(output).as_posix(),"ir_sha256":hashlib.sha256(ir_path.read_bytes()).hexdigest(),"declarations":len(declarations),"profiles":len(profiles),"roots":len(roots),"callback_count":len(callback_matches),"scenes":root_scenes,"diagnostics":local_diags})
        diagnostics.extend(local_diags)
    error_count=sum(1 for item in diagnostics if item.get("severity")=="error")
    summary = {"schema_version":1,"source_root":str(source),"files":len(gui_files),"files_with_parse_errors":files_with_parse_errors,
               "objects":total_objects,"assignments":total_assignments,"class_counts":dict(sorted(classes.items())),"property_counts":dict(sorted(properties.items())),
               "callbacks":dict(callback_counts),"diagnostic_counts":dict(sorted(collections.Counter(d["code"] for d in diagnostics).items())),
               "publishable":error_count==0,"screens": {row["source_file"]: {"blocking_diagnostics":sum(1 for d in row["diagnostics"] if d.get("severity")=="error"),"publishable":not any(d.get("severity")=="error" for d in row["diagnostics"])} for row in file_records}, "coverage":{"discovered_gui_files":len(all_gui_files),"selected_gui_files":len(gui_files),"dependency_screens":sorted(dependency_screens),"generated_scenes":sum(len(row["scenes"]) for row in file_records),"blocking_diagnostics":error_count,"callbacks":dict(callback_counts)},
               "files_manifest":file_records,"profiles":profile_records,"diagnostics":profile_diagnostics+diagnostics,
               "staged_assets": [bitmap_resolver.records[key] for key in sorted(bitmap_resolver.records)] if bitmap_resolver else []}
    manifest_path=output/"ui_conversion_manifest.json"; manifest_path.write_text(json.dumps(summary,indent=2,ensure_ascii=False,sort_keys=True)+"\n",encoding="utf-8")
    summary["manifest_path"]=str(manifest_path); summary["manifest_sha256"]=hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    return summary


def main() -> int:
    parser=argparse.ArgumentParser(description=__doc__)
    project_root = Path(__file__).resolve().parents[2]
    parser.add_argument("source_root"); parser.add_argument("output_dir",nargs="?",default=str(project_root/"generated"/"ui_conversion")); parser.add_argument("--project-root",default=str(project_root)); parser.add_argument("--resource-prefix"); parser.add_argument("--source-asset-root",help="read-only root containing Torque data/live_assets files"); parser.add_argument("--screens",nargs="+",help="publish only these GUI paths relative to source_root; each screen has an independent blocking gate"); parser.add_argument("--allow-incomplete",action="store_true",help="return success after writing an inventory that contains blocking diagnostics")
    args=parser.parse_args(); result=convert_corpus(args.source_root,args.output_dir,args.project_root,resource_prefix=args.resource_prefix,source_asset_root=args.source_asset_root,screens=args.screens)
    print(json.dumps({k:v for k,v in result.items() if k not in ("files_manifest","diagnostics")},indent=2,ensure_ascii=False,sort_keys=True))
    return 0 if result["files"] and (result["publishable"] or args.allow_incomplete) else 1

if __name__ == "__main__": raise SystemExit(main())
