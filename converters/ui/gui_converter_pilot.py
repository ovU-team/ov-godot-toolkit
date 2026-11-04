import sys, os, json, re, hashlib, math, shutil, tempfile
from pathlib import Path

# --- Torque Lexer -------------------------------------------------------------

class TorqueToken:
    def __init__(self, kind, value, line, col):
        self.kind = kind
        self.value = value
        self.line = line
        self.col = col

    def to_dict(self):
        return {"kind": self.kind, "value": self.value, "line": self.line, "col": self.col}

class TorqueLexer:
    TOKEN_RE = re.compile(
        r'(?P<WHITESPACE>\s+)|'
        r'(?P<LINE_COMMENT>//[^\n]*)|'
        r'(?P<BLOCK_COMMENT>/\*.*?\*/)|'
        r'(?P<STRING>"(?:\\.|[^"\\])*")|'
        r'(?P<SYMBOL>[\[\]{}();=:,])|'
        r'(?P<IDENT>[A-Za-z_0-9$:%~./\\]+)'
    , re.DOTALL)

    def __init__(self, text, file_path=""):
        self.text = text
        self.file_path = file_path
        self.tokens = []
        self.diagnostics = []
        self._tokenize()

    def _tokenize(self):
        line = 1
        line_start = 0
        pos = 0
        while pos < len(self.text):
            m = self.TOKEN_RE.match(self.text, pos)
            if not m:
                col = pos - line_start + 1
                bad_char = self.text[pos]
                self.diagnostics.append({
                    "code": "SYN-001",
                    "severity": "error",
                    "rule": "unrecognized_character",
                    "file": self.file_path,
                    "line": line,
                    "col": col,
                    "message": f"Unrecognized character '{bad_char}' at line {line}, col {col}",
                    "disposition": "syntax_error"
                })
                pos += 1
                continue
            kind = m.lastgroup
            val = m.group(kind)
            col = pos - line_start + 1
            newlines = val.count('\n')
            if newlines > 0:
                line += newlines
                line_start = pos + val.rfind('\n') + 1

            if kind not in ('WHITESPACE', 'LINE_COMMENT', 'BLOCK_COMMENT'):
                self.tokens.append(TorqueToken(kind, val, line, col))
            pos = m.end()

# --- String Decoding & Escaping (EH-C01) ---------------------------------------

def decode_torque_string(raw_str):
    if raw_str.startswith('"') and raw_str.endswith('"') and len(raw_str) >= 2:
        inner = raw_str[1:-1]
    else:
        inner = raw_str
    out = []
    i = 0
    while i < len(inner):
        if inner[i] == '\\' and i + 1 < len(inner):
            c = inner[i + 1]
            if c == '"':
                out.append('"')
                i += 2
            elif c == '\\':
                out.append('\\')
                i += 2
            elif c == 'n':
                out.append('\n')
                i += 2
            elif c == 't':
                out.append('\t')
                i += 2
            else:
                out.append('\\' + c)
                i += 2
        else:
            out.append(inner[i])
            i += 1
    return "".join(out)

def serialize_godot_string(decoded_str):
    # Escape backslashes, double quotes, and newlines for Godot .tscn text format
    escaped = decoded_str.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')
    return f'"{escaped}"'

# --- Torque AST & Parser ------------------------------------------------------

class TorqueGuiParser:
    def __init__(self, tokens, file_path=""):
        self.tokens = tokens
        self.file_path = file_path
        self.pos = 0
        self.diagnostics = []
        self.assignment_counter = 0

    def peek(self, offset=0):
        idx = self.pos + offset
        if idx < len(self.tokens):
            return self.tokens[idx]
        return None

    def consume(self, expected_kind=None, expected_val=None):
        tok = self.peek()
        if not tok:
            self.diagnostics.append({
                "code": "SYN-002",
                "severity": "error",
                "rule": "unexpected_eof",
                "file": self.file_path,
                "line": -1,
                "col": -1,
                "message": "Unexpected end of file while parsing",
                "disposition": "fatal"
            })
            return None
        if expected_kind and tok.kind != expected_kind:
            self.diagnostics.append({
                "code": "SYN-003",
                "severity": "error",
                "rule": "unexpected_token_kind",
                "file": self.file_path,
                "line": tok.line,
                "col": tok.col,
                "message": f"Expected {expected_kind}, got {tok.kind} ('{tok.value}')",
                "disposition": "syntax_error"
            })
        if expected_val and tok.value != expected_val:
            self.diagnostics.append({
                "code": "SYN-004",
                "severity": "error",
                "rule": "unexpected_token_value",
                "file": self.file_path,
                "line": tok.line,
                "col": tok.col,
                "message": f"Expected '{expected_val}', got '{tok.value}'",
                "disposition": "syntax_error"
            })
        self.pos += 1
        return tok

    def _is_assignment_start(self, offset=0):
        t0 = self.peek(offset)
        if not t0 or t0.kind != "IDENT":
            return False
        if t0.value == "new":
            return False
        t1 = self.peek(offset + 1)
        if not t1:
            return False
        if t1.value == "=":
            return True
        if t1.value == "[":
            k = offset + 2
            while self.peek(k) and self.peek(k).value != "]":
                k += 1
            if self.peek(k) and self.peek(k).value == "]":
                if self.peek(k + 1) and self.peek(k + 1).value == "=":
                    return True
        if t1.value == ";":
            return True
        return False

    def parse_file(self):
        declarations = []
        while self.peek():
            tok = self.peek()
            if tok.kind == "IDENT" and tok.value == "new":
                obj = self.parse_object()
                if obj:
                    declarations.append(obj)
            else:
                self.diagnostics.append({
                    "code": "SYN-005",
                    "severity": "error",
                    "rule": "unexpected_top_level_token",
                    "file": self.file_path,
                    "line": tok.line,
                    "col": tok.col,
                    "message": f"Unexpected token '{tok.value}' at top level",
                    "disposition": "syntax_error"
                })
                self.pos += 1
        return declarations

    def parse_object(self):
        start_tok = self.consume("IDENT", "new")
        if not start_tok:
            return None
        start_line = start_tok.line
        start_col = start_tok.col

        cls_tok = self.consume("IDENT")
        if not cls_tok:
            return None
        class_name = cls_tok.value

        obj_name = ""
        base_name = ""
        # Handle (name) or (name : base)
        if self.peek() and self.peek().value == "(":
            self.consume("SYMBOL", "(")
            name_parts = []
            while self.peek() and self.peek().value not in (":", ")"):
                name_parts.append(self.consume().value)
            obj_name = " ".join(name_parts).strip('"')

            if self.peek() and self.peek().value == ":":
                self.consume("SYMBOL", ":")
                base_parts = []
                while self.peek() and self.peek().value != ")":
                    base_parts.append(self.consume().value)
                base_name = " ".join(base_parts).strip('"')
            self.consume("SYMBOL", ")")

        # Handle optional trailing : BaseName
        if self.peek() and self.peek().value == ":":
            self.consume("SYMBOL", ":")
            base_tok = self.consume("IDENT")
            if base_tok:
                base_name = base_tok.value

        if not self.peek() or self.peek().value != "{":
            self.diagnostics.append({
                "code": "SYN-006",
                "severity": "error",
                "rule": "expected_body_open",
                "file": self.file_path,
                "line": self.peek().line if self.peek() else -1,
                "col": self.peek().col if self.peek() else -1,
                "message": f"Expected '{{' to open body of {class_name}",
                "disposition": "fatal"
            })
            return None
        self.consume("SYMBOL", "{")

        assignments = []
        effective_properties = {}
        duplicates = []
        children = []

        while self.peek() and self.peek().value != "}":
            if self.peek().value == "new":
                child = self.parse_object()
                if child:
                    children.append(child)
                continue

            if self.peek().value == ";":
                self.consume("SYMBOL", ";")
                continue

            if self.peek().value == "=":
                bad_eq = self.consume("SYMBOL", "=")
                self.diagnostics.append({
                    "code": "SYN-007",
                    "severity": "error",
                    "rule": "unexpected_token",
                    "file": self.file_path,
                    "line": bad_eq.line,
                    "col": bad_eq.col,
                    "message": "Unexpected token '=' at statement start",
                    "disposition": "syntax_error"
                })
                continue

            key_tok = self.consume("IDENT")
            if not key_tok:
                bad_tok = self.consume()
                self.diagnostics.append({
                    "code": "SYN-007",
                    "severity": "error",
                    "rule": "unexpected_token_in_body",
                    "file": self.file_path,
                    "line": bad_tok.line if bad_tok else -1,
                    "col": bad_tok.col if bad_tok else -1,
                    "message": f"Unexpected token '{bad_tok.value if bad_tok else 'EOF'}' in body of {class_name}",
                    "disposition": "syntax_error"
                })
                continue
            key = key_tok.value

            # Handle array subscript fillColors[0]
            if self.peek() and self.peek().value == "[":
                self.consume("SYMBOL", "[")
                idx_tok = self.consume()
                self.consume("SYMBOL", "]")
                if idx_tok:
                    key = f"{key}[{idx_tok.value}]"

            if self.peek() and self.peek().value == "=":
                self.consume("SYMBOL", "=")
                # Check empty assignment: key = ;
                if not self.peek() or self.peek().value in (";", "}", "new"):
                    if self.peek() and self.peek().value == ";":
                        semi_tok = self.consume("SYMBOL", ";")
                        self.diagnostics.append({
                            "code": "SYN-007",
                            "severity": "error",
                            "rule": "empty_property_value",
                            "file": self.file_path,
                            "line": semi_tok.line,
                            "col": semi_tok.col,
                            "message": f"Property '{key}' assigned empty value before ';'",
                            "disposition": "syntax_error"
                        })
                    else:
                        end_tok = self.peek()
                        self.diagnostics.append({
                            "code": "SYN-007",
                            "severity": "error",
                            "rule": "unterminated_property_assignment",
                            "file": self.file_path,
                            "line": end_tok.line if end_tok else key_tok.line,
                            "col": end_tok.col if end_tok else key_tok.col,
                            "message": f"Expected value and ';' for property '{key}' before '{end_tok.value if end_tok else 'EOF'}'",
                            "disposition": "syntax_error"
                        })
                    continue

                val_tok = self.consume()
                if val_tok.kind not in ("STRING", "IDENT"):
                    self.diagnostics.append({
                        "code": "SYN-011",
                        "severity": "error",
                        "rule": "invalid_property_value_token",
                        "file": self.file_path,
                        "line": val_tok.line,
                        "col": val_tok.col,
                        "message": f"Invalid token '{val_tok.value}' at start of value for property '{key}'",
                        "disposition": "syntax_error"
                    })
                    while self.peek() and self.peek().value not in (";", "}", "new"):
                        if self._is_assignment_start(0):
                            break
                        self.consume()
                    if self.peek() and self.peek().value == ";":
                        self.consume("SYMBOL", ";")
                    continue

                val_parts = [val_tok.value]

                if self.peek() and self.peek().value == ";":
                    self.consume("SYMBOL", ";")
                elif self._is_assignment_start(0):
                    next_tok = self.peek()
                    self.diagnostics.append({
                        "code": "SYN-008",
                        "severity": "error",
                        "rule": "merged_property_assignment",
                        "file": self.file_path,
                        "line": next_tok.line,
                        "col": next_tok.col,
                        "message": f"Missing ';' after value for property '{key}' before assignment to '{next_tok.value}'",
                        "disposition": "syntax_error"
                    })
                elif not self.peek() or self.peek().value in ("}", "new"):
                    end_tok = self.peek()
                    self.diagnostics.append({
                        "code": "SYN-007",
                        "severity": "error",
                        "rule": "unterminated_property_assignment",
                        "file": self.file_path,
                        "line": end_tok.line if end_tok else val_tok.line,
                        "col": end_tok.col if end_tok else val_tok.col,
                        "message": f"Missing ';' after value for property '{key}' before '{end_tok.value if end_tok else 'EOF'}'",
                        "disposition": "syntax_error"
                    })
                else:
                    extra_tok = self.peek()
                    self.diagnostics.append({
                        "code": "SYN-009",
                        "severity": "error",
                        "rule": "malformed_property_assignment",
                        "file": self.file_path,
                        "line": extra_tok.line,
                        "col": extra_tok.col,
                        "message": f"Unexpected token '{extra_tok.value}' after value for property '{key}' (expected ';')",
                        "disposition": "syntax_error"
                    })
                    while self.peek() and self.peek().value not in (";", "}", "new"):
                        if self._is_assignment_start(0):
                            break
                        self.consume()
                    if self.peek() and self.peek().value == ";":
                        self.consume("SYMBOL", ";")

                raw_lexeme = " ".join(val_parts)
                decoded_val = decode_torque_string(raw_lexeme)

                self.assignment_counter += 1
                record = {
                    "property": key,
                    "raw_value": decoded_val,
                    "raw_lexeme": raw_lexeme,
                    "decoded_value": decoded_val,
                    "line": key_tok.line,
                    "col": key_tok.col,
                    "order": self.assignment_counter
                }
                assignments.append(record)

                # Check duplicate assignment
                if key in effective_properties:
                    prior = effective_properties[key]
                    dup_entry = {
                        "property": key,
                        "line": key_tok.line,
                        "col": key_tok.col,
                        "prior_line": prior["line"],
                        "prior_col": prior["col"],
                        "prior_value": prior["decoded_value"],
                        "new_value": decoded_val
                    }
                    duplicates.append(dup_entry)
                    self.diagnostics.append({
                        "code": "SEM-001",
                        "severity": "info",
                        "rule": "duplicate_property_assignment",
                        "file": self.file_path,
                        "line": key_tok.line,
                        "col": key_tok.col,
                        "message": f"Duplicate property '{key}' assigned at line {key_tok.line} (overwrites line {prior['line']})",
                        "disposition": "retained_lossless"
                    })
                effective_properties[key] = record

            elif self.peek() and self.peek().value == ";":
                self.consume("SYMBOL", ";")
                self.assignment_counter += 1
                record = {
                    "property": key,
                    "raw_value": "1",
                    "raw_lexeme": "1",
                    "decoded_value": "1",
                    "line": key_tok.line,
                    "col": key_tok.col,
                    "order": self.assignment_counter
                }
                assignments.append(record)
                effective_properties[key] = record
            else:
                unexpected_tok = self.peek()
                self.diagnostics.append({
                    "code": "SYN-010",
                    "severity": "error",
                    "rule": "missing_assignment_operator",
                    "file": self.file_path,
                    "line": unexpected_tok.line if unexpected_tok else key_tok.line,
                    "col": unexpected_tok.col if unexpected_tok else key_tok.col,
                    "message": f"Expected '=' or ';' after property '{key}', found '{unexpected_tok.value if unexpected_tok else 'EOF'}'",
                    "disposition": "syntax_error"
                })
                while self.peek() and self.peek().value not in (";", "}", "new"):
                    if self._is_assignment_start(0):
                        break
                    self.consume()
                if self.peek() and self.peek().value == ";":
                    self.consume("SYMBOL", ";")

        end_tok = self.consume("SYMBOL", "}")
        if self.peek() and self.peek().value == ";":
            self.consume("SYMBOL", ";")

        end_line = end_tok.line if end_tok else start_line
        end_col = end_tok.col if end_tok else start_col

        return {
            "type": "TorqueGuiObject",
            "class": class_name,
            "name": obj_name,
            "base_profile": base_name,
            "is_profile": class_name == "GuiControlProfile",
            "source_span": {
                "file": self.file_path,
                "start_line": start_line,
                "start_col": start_col,
                "end_line": end_line,
                "end_col": end_col
            },
            "assignments": assignments,
            "effective_properties": effective_properties,
            "duplicates": duplicates,
            "children": children
        }

# --- Property Semantic Taxonomy (EH-C02) --------------------------------------

SEMANTIC_TAXONOMY = {
    # handled: Converted by the generated Godot controls or runtime.
    'altcommand': 'handled',
    'bitmap': 'handled',
    'canclose': 'handled',
    'canmove': 'handled',
    'closecommand': 'handled',
    'columns': 'handled',
    'command': 'handled',
    'extent': 'handled',
    'horizsizing': 'handled',
    'hscrollbar': 'handled',
    'ignoremouse': 'handled',
    'internalname': 'handled',
    'justify': 'handled',
    'maxlength': 'handled',
    'maxpopupheight': 'handled',
    'password': 'handled',
    'passwordmask': 'handled',
    'position': 'handled',
    'profile': 'handled',
    'range': 'handled',
    'rightmousecommand': 'handled',
    'selectedtab': 'handled',
    'stackingtype': 'handled',
    'tablabel': 'handled',
    'text': 'handled',
    'ticks': 'handled',
    'tooltip': 'handled',
    'value': 'handled',
    'vertsizing': 'handled',
    'visible': 'handled',
    'vscrollbar': 'handled',
    'wrap': 'handled',
    # These fields describe editor serialization, not player interactions.
    'cansave': 'metadata',
    'cansavedynamicfields': 'metadata',
    'tooltipprofile': 'cosmetic_ignored',
    'accelerator': 'retained_unimplemented',
    'allowcolorchars': 'retained_unimplemented',
    'autobottom': 'retained_unimplemented',
    'background': 'retained_unimplemented',
    'bevel': 'retained_unimplemented',
    'bgcolor': 'retained_unimplemented',
    'bottomtabs': 'retained_unimplemented',
    'buttontype': 'retained_unimplemented',
    'canmaximize': 'retained_unimplemented',
    'canminimize': 'retained_unimplemented',
    'childmargin': 'retained_unimplemented',
    'clipcolumntext': 'retained_unimplemented',
    'constantthumbheight': 'retained_unimplemented',
    'enumerate': 'retained_unimplemented',
    'fillcolor': 'retained_unimplemented',
    'fillcolors': 'retained_unimplemented',
    'fitparentwidth': 'retained_unimplemented',
    'flashicon': 'retained_unimplemented',
    'fontcolor': 'retained_unimplemented',
    'glowtexture': 'retained_unimplemented',
    'groupnum': 'retained_unimplemented',
    'hashelp': 'retained_unimplemented',
    'helpcommand': 'retained_unimplemented',
    'historysize': 'retained_unimplemented',
    'horizstacking': 'retained_unimplemented',
    'hovertime': 'retained_unimplemented',
    'iconsize': 'retained_unimplemented',
    'labeloffset': 'retained_unimplemented',
    'leftscroll': 'retained_unimplemented',
    'linespacing': 'retained_unimplemented',
    'linktype': 'retained_unimplemented',
    'margins': 'retained_unimplemented',
    'maxchars': 'retained_unimplemented',
    'minextent': 'retained_unimplemented',
    'minsize': 'retained_unimplemented',
    'normalicon': 'retained_unimplemented',
    'onverseurl': 'retained_unimplemented',
    'opaque': 'retained_unimplemented',
    'padding': 'retained_unimplemented',
    'resizecell': 'retained_unimplemented',
    'resizeheight': 'retained_unimplemented',
    'resizewidth': 'retained_unimplemented',
    'seloffset': 'retained_unimplemented',
    'selspace': 'retained_unimplemented',
    'sinkallkeyevents': 'retained_unimplemented',
    'stackvisible': 'retained_unimplemented',
    'stickbottom': 'retained_unimplemented',
    'tabicon': 'retained_unimplemented',
    'tabsize': 'retained_unimplemented',
    'tabtooltip': 'retained_unimplemented',
    'textoffset': 'retained_unimplemented',
    'tile': 'retained_unimplemented',
    'useinactivestate': 'retained_unimplemented',
    'usevariable': 'retained_unimplemented',
    'variable': 'retained_unimplemented',
    'vertstacking': 'retained_unimplemented',
    'willfirstrespond': 'retained_unimplemented',
    # behavioral: Changes game behavior and remains blocking until source logic is translated.
    'curset': 'behavioral',
    'housename': 'behavioral',
    'tabcomplete': 'behavioral',
    # metadata: Preserved as inert source metadata.
    'class': 'metadata',
    'superclass': 'metadata',
    # retained_unimplemented: Recognized Torque value retained in the IR; not converted.
    'admintextcolor': 'retained_unimplemented',
    'applyfiltertochildren': 'retained_unimplemented',
    'boostticks': 'retained_unimplemented',
    'camerazrot': 'retained_unimplemented',
    'centertexture': 'retained_unimplemented',
    'climbrate': 'retained_unimplemented',
    'commmanagertextcolor': 'retained_unimplemented',
    'devtextcolor': 'retained_unimplemented',
    'distancefade': 'retained_unimplemented',
    'done': 'retained_unimplemented',
    'fadeintime': 'retained_unimplemented',
    'fadeouttime': 'retained_unimplemented',
    'forcefov': 'retained_unimplemented',
    'framecolor': 'retained_unimplemented',
    'friendtextcolor': 'retained_unimplemented',
    'fullradius': 'retained_unimplemented',
    'gamemode': 'retained_unimplemented',
    'guidetextcolor': 'retained_unimplemented',
    'hittexture': 'retained_unimplemented',
    'maxspeed': 'retained_unimplemented',
    'pettextcolor': 'retained_unimplemented',
    'pptextcolor': 'retained_unimplemented',
    'showfill': 'retained_unimplemented',
    'showframe': 'retained_unimplemented',
    'sidetexture': 'retained_unimplemented',
    'superguidetextcolor': 'retained_unimplemented',
    'textcolor': 'retained_unimplemented',
    'timetolive': 'retained_unimplemented',
    'verticaloffset': 'retained_unimplemented',
    'waittime': 'retained_unimplemented',
    # unsupported: Torque feature has no direct generated Godot equivalent.
    'bitmapbase': 'unsupported',
    'hasbitmaparray': 'unsupported',
    'soundbuttondown': 'unsupported',
    'soundbuttonover': 'unsupported',
}
SEMANTIC_TAXONOMY_REASONS = {
    key: (
        "The converter maps this property to a generated Godot control or runtime action."
        if disposition == "handled" else
        "The value is retained in provenance; it does not change this screen's Godot interaction."
        if disposition == "cosmetic_ignored" else
        "This property changes game behavior and needs source-specific logic that is not translated here."
        if disposition == "behavioral" else
        "The value is preserved as inert metadata because it has no direct generated control mapping."
        if disposition == "metadata" else
        "The Torque feature is retained in IR because this converter has no equivalent."
    ) for key, disposition in SEMANTIC_TAXONOMY.items()
}

def classify_property(prop_key):
    base_p = prop_key.split("[")[0].lower()
    return SEMANTIC_TAXONOMY.get(base_p, "unclassified")

def property_disposition_reason(prop_key):
    base_p = prop_key.split("[")[0].lower()
    return SEMANTIC_TAXONOMY_REASONS.get(base_p, "Unknown properties fail closed until explicitly classified.")

def command_registry_key(command):
    """Parse one call with literal arguments; never evaluate Torque expressions."""
    match = re.fullmatch(r'\s*([A-Za-z_$][\w$:]*(?:\.[A-Za-z_]\w*)?)\s*\((.*)\)\s*;?\s*', command, re.S)
    if not match: return ""
    name=match.group(1).split("::")[-1].lower(); raw=match.group(2).strip(); args=[]
    # Quote-aware split rejects empty/trailing parameters and nested calls.
    parts=[]; start=0; quoted=False; escaped=False
    for index,ch in enumerate(raw):
        if quoted:
            if escaped: escaped=False
            elif ch=="\\": escaped=True
            elif ch=='"': quoted=False
        elif ch=='"': quoted=True
        elif ch==',': parts.append(raw[start:index].strip()); start=index+1
        elif ch in '();': return ""
    if quoted or escaped: return ""
    if raw: parts.append(raw[start:].strip())
    for value in parts:
        if re.fullmatch(r'"(?:\\.|[^"\\])*"',value): args.append(decode_torque_string(value))
        elif value.lower() in ("true","false"): args.append(value.lower()=="true")
        elif re.fullmatch(r"-?\d+",value): args.append(int(value))
        elif re.fullmatch(r"-?(?:\d+\.\d*|\d*\.\d+)",value): args.append(float(value))
        elif name=="directorygui.showregion" and value in {"Hub","Penthouse","Island","Paradise","Burning","Forest","AncientMoon","Candyland","Games","Events"}: args.append(value)
        else: return ""
    return name+":"+json.dumps(args,ensure_ascii=False,separators=(",",":"))

# --- Godot Scene Generator ----------------------------------------------------

class TorqueBitmapResolver:
    """Resolve and stage read-only archive bitmaps under a stable output path."""

    SUPPORTED_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".tga", ".webp")
    TORQUE_PREFIX = "~/data/live_assets/"

    def __init__(self, source_asset_root, output_asset_root, resource_prefix):
        self.source_root = Path(source_asset_root).resolve(strict=True)
        if not self.source_root.is_dir():
            raise ValueError("source asset root must be a directory")
        self.output_root = Path(output_asset_root).resolve()
        if self.source_root.is_relative_to(self.output_root) or self.output_root.is_relative_to(self.source_root):
            raise ValueError("staged asset output must not overlap the read-only source asset tree")
        self.resource_prefix = resource_prefix.rstrip("/")
        self._index = {}
        self.records = {}
        self._build_index()

    def _build_index(self):
        for current, directories, filenames in os.walk(self.source_root, followlinks=False):
            current_path = Path(current)
            directories[:] = sorted(
                name for name in directories
                if not (current_path / name).is_symlink()
            )
            for filename in sorted(filenames):
                source_path = current_path / filename
                if source_path.is_symlink() or source_path.suffix.casefold() not in self.SUPPORTED_EXTENSIONS:
                    continue
                resolved = source_path.resolve(strict=True)
                if not resolved.is_relative_to(self.source_root):
                    continue
                relative = source_path.relative_to(self.source_root).as_posix()
                self._index.setdefault(relative.casefold(), []).append((relative, resolved))
        for candidates in self._index.values():
            candidates.sort(key=lambda item: item[0])

    def handles(self, raw_path):
        return str(raw_path).replace("\\", "/").startswith((self.TORQUE_PREFIX, "onverse/data/live_assets/"))

    def resolve(self, raw_path):
        normalized = str(raw_path).replace("\\", "/")
        if normalized.startswith("onverse/data/live_assets/"):
            normalized = self.TORQUE_PREFIX + normalized[len("onverse/data/live_assets/"):]
        if not normalized.startswith(self.TORQUE_PREFIX):
            return {"resource_path": ""}
        relative = normalized[len(self.TORQUE_PREFIX):]
        parts = relative.split("/")
        if not relative or any(part in ("", ".", "..") for part in parts):
            return self._failure(
                "unsafe_bitmap_path", f"Torque bitmap path rejected as unsafe: {raw_path}", "error", "unsafe_path"
            )
        suffix = Path(relative).suffix.casefold()
        state_suffix = ""
        for state in ("_h", "_d", "_i"):
            for extension in self.SUPPORTED_EXTENSIONS:
                if relative.casefold().endswith(extension + state):
                    # Torque appends the state after the complete base path
                    # (for example button.png_h); archives store it before
                    # the extension (button_h.png).
                    base_without_state = relative[: -len(state)]
                    relative = base_without_state[: -len(extension)] + state + extension
                    suffix = extension
                    state_suffix = state
                    break
            if state_suffix:
                break
            if not suffix and relative.casefold().endswith(state):
                # Most Torque GUI files omit the base extension and append
                # the state to that extensionless value (for example button_h).
                break
        if suffix and suffix not in self.SUPPORTED_EXTENSIONS:
            return self._failure(
                "unsupported_bitmap_format",
                f"Torque bitmap format is unsupported for client staging: {raw_path}",
                "warning",
                "asset_unsupported",
            )

        keys = [relative.casefold()] if suffix else [
            (relative + extension + state_suffix).casefold() for extension in self.SUPPORTED_EXTENSIONS
        ]
        matches = [entry for key in keys for entry in self._index.get(key, [])]
        # Case-insensitive archive lookup can only choose a file if the match is unique.
        unique = {entry[0]: entry for entry in matches}
        if len(unique) > 1:
            return self._failure(
                "ambiguous_bitmap_asset",
                f"Torque bitmap reference is ambiguous in source archive: {raw_path}",
                "error",
                "asset_ambiguous",
            )
        if not unique:
            return self._failure(
                "missing_bitmap_asset",
                f"Referenced bitmap '{raw_path}' is missing from source assets; omitted from ext_resource",
                "warning",
                "asset_missing",
            )

        matched_relative, source_path = next(iter(unique.values()))
        cached_record = self.records.get(matched_relative)
        if cached_record is not None:
            return {
                "resource_path": cached_record["resource_path"],
                "source_relative_path": matched_relative,
            }
        destination_relative = Path("assets/live_assets") / Path(matched_relative)
        destination = self.output_root / destination_relative
        if not destination.resolve().is_relative_to(self.output_root):
            return self._failure(
                "unsafe_bitmap_output_path",
                f"Staged bitmap destination escaped output root: {matched_relative}",
                "error",
                "unsafe_output_path",
            )
        data = source_path.read_bytes()
        source_hash = hashlib.sha256(data).hexdigest()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        output_hash = hashlib.sha256(destination.read_bytes()).hexdigest()
        if source_hash != output_hash:
            return self._failure(
                "staged_bitmap_hash_mismatch",
                f"Staged bitmap hash differs from source: {matched_relative}",
                "error",
                "asset_copy_mismatch",
            )
        resource_path = self.resource_prefix + "/" + destination_relative.as_posix()
        self.records[matched_relative] = {
            "source_relative_path": matched_relative,
            "source_sha256": source_hash,
            "staged_output": destination_relative.as_posix(),
            "staged_output_sha256": output_hash,
            "resource_path": resource_path,
        }
        return {"resource_path": resource_path, "source_relative_path": matched_relative}

    @staticmethod
    def _failure(rule, message, severity, disposition):
        return {
            "resource_path": "",
            "diagnostic": message,
            "rule": rule,
            "severity": severity,
            "disposition": disposition,
        }

class GodotSceneGenerator:
    CLASS_MAPPING = {
        "GuiControl": "Control",
        "GuiWindowCtrl": "Panel",
        "GuiChatTransWindowCtrl": "Panel",
        "GuiChatTransTextEditCtrl": "LineEdit",
        "GuiStackControl": "Control",
        "GuiTextCtrl": "Label",
        "GuiTextEditCtrl": "LineEdit",
        "GuiButtonCtrl": "Button",
        "GuiBitmapCtrl": "TextureRect",
        "GuiBitmapButtonCtrl": "TextureButton",
        "GuiChunkedBitmapCtrl": "TextureRect",
        "GuiFadeinBitmapCtrl": "TextureRect",
        "GuiScrollCtrl": "Control",
        "GuiSliderCtrl": "HSlider",
        "GuiCheckBoxCtrl": "CheckBox",
        "GuiPopUpMenuCtrl": "OptionButton",
        "GuiTabCtrl": "Control",
        "GuiTabPageCtrl": "Control",
        "GuiTextListCtrl": "Control",
        "GuiMLTextCtrl": "RichTextLabel",
        "GuiMLTextFadeinCtrl": "RichTextLabel",
        "GuiDragDropCtrl": "Control",
        "GameTSCtrl": "Control",
        "GuiOnverseHud": "Control",
        "GuiReticle": "Control",
        "GuiPowerupStackControl": "Control",
        "GuiSpeedometerHud": "Control",
        # Onverse custom subclasses whose serialized widget data has a direct
        # Godot interaction model. Their richer Torque behavior remains
        # reported by the corpus converter unless explicitly transpiled.
        "GuiOnverseHouseButtonCtrl": "Button",
        "GuiOnverseURLButtonCtrl": "TextureButton",
        "GuiBitmapSetButtonCtrl": "TextureButton",
        "GuiGlowScrollCtrl": "Control",
        "GuiInputCtrl": "LineEdit",
        "GuiHealthBarHud": "ProgressBar",
        "GuiProgressCtrl": "ProgressBar",
        "GuiFrameSetCtrl": "GridContainer",
        "GuiDirectoryTreeCtrl": "Tree",
        "GuiTreeViewCtrl": "Tree",
        "GuiDirectoryFileListCtrl": "ItemList"
    }

    def __init__(self, root_obj, base_project_dir=None, bitmap_resolver=None, profile_themes=None, profile_data=None):
        self.root_obj = root_obj
        if base_project_dir:
            self.base_project_dir = Path(base_project_dir)
        else:
            self.base_project_dir = Path(__file__).resolve().parent.parent
        self.ext_resources = []
        self.sub_resources = []
        self.nodes = []
        self.diagnostics = []
        self.ledger = {
            "handled": 0,
            "behavioral": 0,
            "implemented": 0,
            "structural": 0,
            "metadata": 0,
            "retained_unimplemented": 0,
            "unsupported": 0,
            "cosmetic_ignored": 0,
            "unclassified": 0,
            "disabled_unavailable": 0,
            "entries": []
        }
        self.used_sibling_paths = set()
        self._internal_name_counts = {}
        def count_internal(node):
            for key,record in node.get("effective_properties",{}).items():
                if key.lower()=="internalname":
                    value=record["decoded_value"]
                    self._internal_name_counts[value]=self._internal_name_counts.get(value,0)+1
            for child in node.get("children",[]):count_internal(child)
        count_internal(root_obj)
        self.bitmap_resolver = bitmap_resolver
        self.profile_themes = profile_themes or {}
        self.profile_data = profile_data or {}

    def _property_disposition(self, key, value, torque_class, godot_class):
        """A name in the taxonomy is not evidence that this instance was mapped."""
        base=key.split("[")[0].lower(); category=classify_property(key)
        noops={
            "allowcolorchars":{"0"}, "background":{"0"}, "bgcolor":{"0 0 0 0"},
            "canmaximize":{"0"}, "canminimize":{"0"}, "clipcolumntext":{"0"},
            "constantthumbheight":{"0"}, "enumerate":{"0"}, "groupnum":{"-1"},
            "hashelp":{"0"}, "horizstacking":{"Left to Right"}, "labeloffset":{"0 0"},
            "maxchars":{"-1"}, "resizewidth":{"0"}, "resizeheight":{"0"},
            "seloffset":{"0 0"}, "selspace":{"0 0"}, "sinkallkeyevents":{"0"},
            "stackvisible":{"1"}, "tile":{"0"}, "useinactivestate":{"0"},
            "usevariable":{"0"}, "vertstacking":{"Top to Bottom"},
        }
        if value in noops.get(base,set()):
            return "cosmetic_ignored", "Serialized inactive/default value has no enabled effect: "+base+"="+value
        mapped={"minextent","minsize","onverseurl","buttontype","bottomtabs","tabtooltip","tabsize","iconsize","margins","bevel","labeloffset","seloffset","selspace","tabicon","variable"}
        if base in mapped:
            return "handled", "Mapped to generated control layout, input, tooltip, or source URL metadata consumed by the application."
        classes={"password":{"LineEdit"},"passwordmask":{"LineEdit"},"maxlength":{"LineEdit","Label","Button","OptionButton","Panel"},"range":{"HSlider"},"ticks":{"HSlider"},"value":{"HSlider","CheckBox"},"maxpopupheight":{"OptionButton"},"selectedtab":{"Control"},"wrap":{"Label","RichTextLabel","TextureRect"},"hscrollbar":{"Control"},"vscrollbar":{"Control"},"justify":{"Label","Button","LineEdit"},"canmove":{"Panel"},"canclose":{"Panel"},"stackingtype":{"Control"},"bitmap":{"TextureRect","TextureButton"},"text":{"Label","RichTextLabel","Button","LineEdit","OptionButton","CheckBox","Panel"}}
        if base=="tabcomplete" and torque_class=="GuiChatTransTextEditCtrl":
            return "disabled_unavailable", "Local chat accepts text; player-name completion requires remote player discovery and is explicitly unavailable."
        if base in ("curset","housename") and torque_class in ("GuiOnverseHouseButtonCtrl","GuiBitmapSetButtonCtrl"):
            return "disabled_unavailable", "Housing and instance bitmap-set actions require remote ownership/availability; button is explicitly disabled in this local MVP."
        if base in ("normalicon","flashicon") and torque_class in ("GuiGlowScrollCtrl","GuiScrollCtrl"):
            return "handled", "Source tab normal/alert icons staged and consumed by source tab adapter."
        if base=="glowtexture" and torque_class=="GuiGlowScrollCtrl":
            return "cosmetic_ignored", "Source bottom-glow decoration is retained in IR; base scroll arrows and thumb remain source-skinned."
        if base=="linespacing" and torque_class in ("GuiMLTextCtrl","GuiMLTextFadeinCtrl"):
            return "handled", "Mapped to RichTextLabel line_separation."
        if base=="accelerator" and value.lower()=="escape":
            return "handled", "Mapped to scoped unhandled-key activation for an enabled registered source button."
        if base=="linktype" and torque_class=="GuiOnverseURLButtonCtrl" and value in ("FULL_URL", "POI"):
            return "handled", "Source URL and link kind retained for typed application navigation or verified POI binding."
        if torque_class in ("GuiScrollCtrl","GuiGlowScrollCtrl") and base in ("childmargin","willfirstrespond","stickbottom","autobottom","leftscroll"):
            return "handled", "Source scroll client margin, focus and scrolling policies mapped by reusable scroll adapter."
        if base=="hovertime":
            return "cosmetic_ignored", "Only the tooltip delay differs; tooltip content and source delay remain in IR."
        if base in ("padding","childmargin","horizstacking","vertstacking","stackingtype") and torque_class in ("GuiStackControl","GuiPowerupStackControl"):
            return "metadata", "Serialized absolute positions/extents preserved; dynamic stack relayout deferred until source requests it."
        if base in classes and godot_class not in classes[base]:
            return "retained_unimplemented", "Property has no implemented mapping for "+torque_class
        if base in ("columns","resizecell","fitparentwidth") and torque_class=="GuiTextListCtrl":
            return "handled", "Source pixel column offsets and dynamic row/parent width policy mapped by reusable text-list adapter."
        if base in ("resizeheight","hashelp","helpcommand") and torque_class in ("GuiWindowCtrl","GuiChatTransWindowCtrl"):
            return "handled", "Mapped to source window resize grip or source help glyph/registered command."
        if base=="historysize" and godot_class=="LineEdit" and value.isdigit():
            return "handled", "Bounded local submitted-text history; Up/Down traverse exactly this configured maximum."
        if base=="columns" and not value.isdigit():
            return "retained_unimplemented", "Torque pixel column offsets require a table adapter; ItemList max_columns is not equivalent."
        if base in ("horizsizing","vertsizing") and value.lower() not in {"left","right","center","width","relative","top","bottom","middle","height"}:
            return "retained_unimplemented", "Unknown Torque sizing mode: "+value
        if base in ("hscrollbar","vscrollbar") and value.lower() not in {"never","alwaysoff","dynamic","always","alwayson"}:
            return "retained_unimplemented", "Unknown scrollbar mode: "+value
        return category, property_disposition_reason(key)

    def _resolve_bitmap_path(self, raw_path, line=0):
        if not raw_path:
            return ""
        if self.bitmap_resolver is not None and self.bitmap_resolver.handles(raw_path):
            result = self.bitmap_resolver.resolve(raw_path)
            if result.get("diagnostic"):
                self.diagnostics.append({
                    "code": "AST-001",
                    "severity": result.get("severity", "warning"),
                    "rule": result["rule"],
                    "file": self.root_obj["source_span"]["file"],
                    "line": line,
                    "col": 0,
                    "message": result["diagnostic"],
                    "disposition": result.get("disposition", "asset_missing"),
                })
            return str(result.get("resource_path", ""))
        base = raw_path.split("/")[-1].replace(".png", "")
        known = {
            "loading": "res://assets/ui/loading.png",
            "background": "res://assets/ui/background.png",
            "exit": "res://assets/ui/exit.png",
            "exit_h": "res://assets/ui/exit_h.png",
            "exit_d": "res://assets/ui/exit_d.png",
            "exit_i": "res://assets/ui/exit_i.png",
            "disconnect": "res://assets/ui/disconnect.png",
            "disconnect_h": "res://assets/ui/disconnect_h.png",
            "disconnect_d": "res://assets/ui/disconnect_d.png",
            "disconnect_i": "res://assets/ui/disconnect_i.png",
            "hash_marks": "res://assets/ui/hash_marks.png",
            "macCursor": "res://assets/ui/macCursor.png",
            "onverseWindow": "res://assets/ui/onverseWindow.png",
            "osxWindow": "res://assets/ui/osxWindow.png",
            "cc_pp_get_vip": "res://assets/ui/cc_pp_get_vip.png"
        }
        target_path = known.get(base, f"res://assets/ui/{base}.png")
        disk_path = self.base_project_dir / target_path.replace("res://", "")
        if disk_path.exists():
            return target_path
        self.diagnostics.append({
            "code": "AST-001",
            "severity": "warning",
            "rule": "missing_bitmap_asset",
            "file": self.root_obj["source_span"]["file"],
            "line": line,
            "col": 0,
            "message": f"Referenced bitmap '{raw_path}' is not present in project assets; omitted from ext_resource",
            "disposition": "asset_missing"
        })
        return ""

    def _get_or_add_ext_resource(self, res_type, path):
        for idx, r in enumerate(self.ext_resources):
            if r["path"] == path and r["type"] == res_type:
                return idx + 1
        idx = len(self.ext_resources) + 1
        self.ext_resources.append({"id": f"{idx}_{res_type.lower()}", "type": res_type, "path": path})
        return idx

    def generate(self):
        if not self.root_obj:
            return ""

        self._walk_node(self.root_obj, parent_path=None, parent_is_container=False, node_index=0, parent_extent=None)
        return self._render_tscn()

    def _has_profile(self, obj, profile_name):
        eff = obj.get("effective_properties", {})
        for k, v in eff.items():
            if k.lower() == "profile" and v.get("decoded_value") == profile_name:
                return True
        for ch in obj.get("children", []):
            if self._has_profile(ch, profile_name):
                return True
        return False

    def _parse_vec2(self, raw_str, prop_name, line):
        parts = raw_str.strip().split()
        if len(parts) != 2:
            self.diagnostics.append({
                "code": "GEO-001",
                "severity": "error",
                "rule": "malformed_geometry_vector",
                "file": self.root_obj["source_span"]["file"],
                "line": line,
                "col": 0,
                "message": f"Malformed vector for '{prop_name}': expected 2 components, got {len(parts)} ('{raw_str}')",
                "disposition": "fallback_default"
            })
            return 0.0, 0.0, False
        try:
            vx, vy = float(parts[0]), float(parts[1])
            if not math.isfinite(vx) or not math.isfinite(vy):
                self.diagnostics.append({
                    "code": "GEO-004",
                    "severity": "error",
                    "rule": "non_finite_vector_component",
                    "file": self.root_obj["source_span"]["file"],
                    "line": line,
                    "col": 0,
                    "message": f"Non-finite component in '{prop_name}': '{raw_str}'",
                    "disposition": "fallback_default"
                })
                return 0.0, 0.0, False
            if prop_name.lower() == "extent" and (vx < 0 or vy < 0):
                self.diagnostics.append({
                    "code": "GEO-003",
                    "severity": "error",
                    "rule": "negative_extent_value",
                    "file": self.root_obj["source_span"]["file"],
                    "line": line,
                    "col": 0,
                    "message": f"Negative extent components not permitted: '{raw_str}'",
                    "disposition": "fallback_default"
                })
                return 0.0, 0.0, False
            return vx, vy, True
        except ValueError:
            self.diagnostics.append({
                "code": "GEO-002",
                "severity": "error",
                "rule": "non_numeric_vector_component",
                "file": self.root_obj["source_span"]["file"],
                "line": line,
                "col": 0,
                "message": f"Non-numeric component in '{prop_name}': '{raw_str}'",
                "disposition": "fallback_default"
            })
            return 0.0, 0.0, False

    def _walk_node(self, obj, parent_path, parent_is_container, node_index, parent_extent=None):
        t_cls = obj["class"]
        g_cls = self.CLASS_MAPPING.get(t_cls, "Control")
        if t_cls not in self.CLASS_MAPPING:
            self.diagnostics.append({
                "code": "MAP-001",
                "severity": "warning",
                "rule": "unmapped_torque_class",
                "file": obj["source_span"]["file"],
                "line": obj["source_span"]["start_line"],
                "col": 0,
                "message": f"Torque class '{t_cls}' has no direct Godot equivalent; mapped to Control fallback",
                "disposition": "fallback_control"
            })

        eff_props = obj.get("effective_properties", {})
        # Case-insensitive lookup helper for effective properties
        # Normalize once per object. GUI trees contain many repeated lookups;
        # this avoids rescanning the same dictionary for each property.
        effective_by_lower = {k.lower(): v for k, v in eff_props.items()}
        def get_eff(key):
            k_low = key.lower()
            return effective_by_lower.get(k_low)

        internal_name_record = get_eff("internalName")
        node_name = obj["name"] or (internal_name_record["decoded_value"] if internal_name_record else None) or f"{g_cls}_{node_index}"
        node_name = re.sub(r"[^A-Za-z0-9_]", "_", node_name)
        if not node_name:
            node_name = f"Node_{node_index}"

        sibling_key = (parent_path, node_name)
        if sibling_key in self.used_sibling_paths:
            self.diagnostics.append({
                "code": "CLI-002",
                "severity": "error",
                "rule": "sibling_node_path_collision",
                "file": obj["source_span"]["file"],
                "line": obj["source_span"]["start_line"],
                "col": obj["source_span"]["start_col"],
                "message": f"Sibling node path collision: node '{node_name}' already exists under parent '{parent_path}'",
                "disposition": "collision_detected"
            })
        self.used_sibling_paths.add(sibling_key)

        node_def = {
            "name": node_name,
            "type": g_cls,
            "parent": parent_path,
            "attributes": []
        }

        # Preserve source-authored names where possible and attach the source
        # class as inspectable metadata for generic/custom compatibility nodes.
        node_def["attributes"].append(f'metadata/torque_class = {serialize_godot_string(t_cls)}')

        # Vector parsing (case-insensitive for position and extent)
        pos_x, pos_y, has_pos = 0.0, 0.0, False
        ext_w, ext_h, has_ext = 0.0, 0.0, False

        pos_rec = get_eff("position")
        if pos_rec:
            pos_x, pos_y, has_pos = self._parse_vec2(pos_rec["decoded_value"], "position", pos_rec["line"])

        ext_rec = get_eff("Extent")
        if ext_rec:
            ext_w, ext_h, has_ext = self._parse_vec2(ext_rec["decoded_value"], "Extent", ext_rec["line"])

        # Geometry Translation Contract
        if not parent_path:
            node_def["attributes"].append('layout_mode = 3')
            node_def["attributes"].append('anchors_preset = 15')
            node_def["attributes"].append('anchor_right = 1.0')
            node_def["attributes"].append('anchor_bottom = 1.0')
            node_def["attributes"].append('grow_horizontal = 2')
            node_def["attributes"].append('grow_vertical = 2')
            if has_ext:
                node_def["attributes"].append(f'metadata/torque_source_extent = Vector2({ext_w}, {ext_h})')
        elif parent_is_container:
            node_def["attributes"].append('layout_mode = 2')
            if has_ext and parent_is_container != "tabs":
                node_def["attributes"].append(f'metadata/torque_source_extent = Vector2({ext_w}, {ext_h})')
        else:
            node_def["attributes"].append('layout_mode = 0')
            if has_pos and has_ext:
                offset_right = pos_x + ext_w
                offset_bottom = pos_y + ext_h
                if not math.isfinite(offset_right) or not math.isfinite(offset_bottom):
                    affected = []
                    if not math.isfinite(offset_right):
                        affected.append(f"offset_right (pos_x={pos_x} + ext_w={ext_w})")
                    if not math.isfinite(offset_bottom):
                        affected.append(f"offset_bottom (pos_y={pos_y} + ext_h={ext_h})")
                    overflow_msg = ", ".join(affected)
                    self.diagnostics.append({
                        "code": "GEO-005",
                        "severity": "error",
                        "rule": "derived_geometry_overflow",
                        "file": self.root_obj["source_span"]["file"],
                        "line": ext_rec["line"] if ext_rec else (pos_rec["line"] if pos_rec else obj["source_span"]["start_line"]),
                        "col": 0,
                        "message": f"Derived child geometry offset overflow on node '{node_name}': {overflow_msg}",
                        "disposition": "fatal"
                    })
                else:
                    node_def["attributes"].append(f'offset_left = {pos_x}')
                    node_def["attributes"].append(f'offset_top = {pos_y}')
                    node_def["attributes"].append(f'offset_right = {offset_right}')
                    node_def["attributes"].append(f'offset_bottom = {offset_bottom}')
                    node_def["attributes"].append(f'metadata/torque_source_extent = Vector2({ext_w}, {ext_h})')
            elif has_pos:
                node_def["attributes"].append(f'offset_left = {pos_x}')
                node_def["attributes"].append(f'offset_top = {pos_y}')
            elif has_ext:
                node_def["attributes"].append(f'metadata/torque_source_extent = Vector2({ext_w}, {ext_h})')

        if has_pos:
            node_def["attributes"].append(f'metadata/torque_source_position = Vector2({pos_x}, {pos_y})')
        if parent_extent:
            node_def["attributes"].append(f'metadata/torque_source_parent_extent = Vector2({parent_extent[0]}, {parent_extent[1]})')
        for prop in ("horizSizing","vertSizing"):
            rec=get_eff(prop)
            if rec:node_def["attributes"].append(f'metadata/torque_{prop.lower()} = {serialize_godot_string(rec["decoded_value"])}')
        if g_cls in ("Label","Button","CheckBox","OptionButton"):
            node_def["attributes"].append('clip_text = true')
        if g_cls == "OptionButton":
            node_def["attributes"].append('fit_to_longest_item = false')
        minimum_rec=get_eff("minExtent") or get_eff("minSize")
        if minimum_rec and not parent_is_container:
            mx,my,valid=self._parse_vec2(minimum_rec["decoded_value"],minimum_rec["property"],minimum_rec["line"])
            if valid:
                node_def["attributes"][:]=[v for v in node_def["attributes"] if not v.startswith("custom_minimum_size =")]
                node_def["attributes"].append(f'metadata/torque_minimum_extent = Vector2({mx}, {my})')

        # Visibility (case-insensitive)
        vis_rec = get_eff("Visible")
        if vis_rec and vis_rec["decoded_value"] == "0":
            node_def["attributes"].append('visible = false')

        # Unique name in owner
        if internal_name_record and self._internal_name_counts.get(internal_name_record["decoded_value"],0)==1:
            node_def["attributes"].append('unique_name_in_owner = true')

        # Text (using safe Godot string serializer)
        txt_rec = get_eff("text")
        if txt_rec and g_cls in ("Label", "Button", "LineEdit", "OptionButton", "CheckBox", "RichTextLabel"):
            text_value=txt_rec["decoded_value"]
            if g_cls=="RichTextLabel":
                from ui_profiles import convert_torque_markup
                # TODO: Convert Torque ML text markup with font scaling (0.75x ratio)
                paragraphs=[]
                prefix=next(iter(self.profile_themes.values()),"res://generated/legacy_ui/themes/").rsplit("/themes/",1)[0]+"/fonts"
                text_value,markup_diagnostics=convert_torque_markup(text_value,self.bitmap_resolver,font_scale=0.75,paragraphs_out=paragraphs,font_resource_prefix=prefix)
                self.diagnostics.extend({"code":"UI-TEXT-001","file":obj["source_span"]["file"],"line":txt_rec["line"],**item} for item in markup_diagnostics)
                states={(tuple(row["shadow_offset"]),row["shadow_color"]) for row in paragraphs if row["text"]}
                if len(states)>1:
                    node_def["type"]="Control"
                    script_idx=self._get_or_add_ext_resource("Script","res://scripts/converted_gui_ml_text.gd")
                    node_def["attributes"].extend([f'script = ExtResource("{self.ext_resources[script_idx-1]["id"]}")',
                        'paragraphs = Array[Dictionary]('+json.dumps(paragraphs)+')'])
                else:
                    node_def["attributes"].extend(['bbcode_enabled = true','scroll_active = false'])
                    if states:
                        offset,color=next(iter(states))
                        rgba=[int(color[index:index+2],16)/255 for index in (1,3,5)]
                        rgba.append(int(color[7:9],16)/255 if len(color)==9 else 1.0)
                        if offset==(0,0):rgba[3]=0.0
                        node_def["attributes"].extend(['theme_override_colors/font_shadow_color = Color('+', '.join(map(str,rgba))+')',
                            f'theme_override_constants/shadow_offset_x = {offset[0]}',f'theme_override_constants/shadow_offset_y = {offset[1]}',
                            'theme_override_constants/shadow_outline_size = 0'])
            ser_txt = serialize_godot_string(text_value)
            if node_def["type"]!="Control" or g_cls!="RichTextLabel":
                node_def["attributes"].append(f'text = {ser_txt}')

        # Justify mapping on Label (EH-C02)
        just_rec = get_eff("justify")
        if just_rec and g_cls == "Label":
            j_val = just_rec["decoded_value"].lower()
            if j_val == "center":
                node_def["attributes"].append('horizontal_alignment = 1')
            elif j_val == "right":
                node_def["attributes"].append('horizontal_alignment = 2')
            elif j_val == "left":
                node_def["attributes"].append('horizontal_alignment = 0')

        # Secret password
        pwd_rec = get_eff("password")
        if g_cls == "LineEdit" and pwd_rec and pwd_rec["decoded_value"] == "1":
            node_def["attributes"].append('secret = true')
            mask_rec=get_eff("passwordMask")
            mask=(mask_rec["decoded_value"][:1] if mask_rec and mask_rec["decoded_value"] else "*")
            node_def["attributes"].append(f'secret_character = {serialize_godot_string(mask)}')

        # MaxLength on LineEdit (EH-C02)
        max_len_rec = get_eff("maxLength")
        if g_cls == "LineEdit" and max_len_rec and max_len_rec["decoded_value"].isdigit():
            node_def["attributes"].append(f'max_length = {int(max_len_rec["decoded_value"])}')

        if g_cls == "HSlider":
            range_rec, value_rec, ticks_rec = get_eff("range"), get_eff("value"), get_eff("ticks")
            if range_rec:
                parts = range_rec["decoded_value"].split()
                try:
                    if len(parts) == 2:
                        low, high = map(float, parts)
                        if math.isfinite(low) and math.isfinite(high) and high >= low:
                            node_def["attributes"].extend([f"min_value = {low}", f"max_value = {high}"])
                except ValueError:
                    pass
            if value_rec:
                try: node_def["attributes"].append(f'value = {float(value_rec["decoded_value"])}')
                except ValueError: pass
            if ticks_rec and ticks_rec["decoded_value"].isdigit():
                node_def["attributes"].extend([f'tick_count = {int(ticks_rec["decoded_value"])}', 'ticks_on_borders = true'])

        if t_cls == "GuiProgressCtrl":
            node_def["attributes"].append('show_percentage = false')

        tooltip_rec=get_eff("tooltip")
        if tooltip_rec:
            node_def["attributes"].append(f'tooltip_text = {serialize_godot_string(tooltip_rec["decoded_value"])}')
        if get_eff("ignoreMouse") and get_eff("ignoreMouse")["decoded_value"] == "1":
            node_def["attributes"].append("mouse_filter = 2")
        if g_cls in ("Label","RichTextLabel") and get_eff("wrap") and get_eff("wrap")["decoded_value"] == "1":
            node_def["attributes"].append("autowrap_mode = 2")
        if g_cls == "ItemList" and get_eff("columns") and get_eff("columns")["decoded_value"].isdigit():
            node_def["attributes"].append(f'max_columns = {max(1,int(get_eff("columns")["decoded_value"]))}')
        if g_cls == "OptionButton" and get_eff("maxPopupHeight") and get_eff("maxPopupHeight")["decoded_value"].isdigit():
            node_def["attributes"].append(f'metadata/torque_max_popup_height = {int(get_eff("maxPopupHeight")["decoded_value"])}')
        if g_cls == "ScrollContainer":
            for torque_name, godot_name in (("hScrollBar","horizontal_scroll_mode"),("vScrollBar","vertical_scroll_mode")):
                scroll_rec=get_eff(torque_name)
                if scroll_rec:
                    mode={"never":0,"alwaysoff":0,"dynamic":1,"always":2,"alwayson":2}.get(scroll_rec["decoded_value"].lower())
                    if mode is not None: node_def["attributes"].append(f"{godot_name} = {mode}")

        if g_cls == "TabContainer":
            selected = get_eff("selectedTab")
            if selected and selected["decoded_value"].isdigit():
                node_def["attributes"].append(f'current_tab = {int(selected["decoded_value"])}')
        tab_label = get_eff("tabLabel")
        if tab_label:
            node_def["attributes"].append(f'metadata/torque_tab_label = {serialize_godot_string(tab_label["decoded_value"])}')

        if g_cls == "TabContainer" and get_eff("bottomTabs"):
            node_def["attributes"].append(f'tabs_position = {1 if get_eff("bottomTabs")["decoded_value"]=="1" else 0}')
        if g_cls in ("Button","TextureButton") and get_eff("buttonType") and get_eff("buttonType")["decoded_value"]=="ToggleButton":
            node_def["attributes"].append('toggle_mode = true')
        if get_eff("tabTooltip"):
            node_def["attributes"].append(f'metadata/torque_tab_tooltip = {serialize_godot_string(get_eff("tabTooltip")["decoded_value"])}')
        if g_cls in ("HBoxContainer","VBoxContainer"):
            padding=get_eff("padding")
            if padding and padding["decoded_value"].isdigit(): node_def["attributes"].append(f'theme_override_constants/separation = {int(padding["decoded_value"])}')

        if g_cls=="RichTextLabel" and get_eff("lineSpacing"):
            rec=get_eff("lineSpacing")
            if rec["decoded_value"].lstrip("-").isdigit():
                # TODO: Account for font-native leading when scaling lineSpacing to prevent overflow
                sep = max(0, int(round(float(rec["decoded_value"]) * 0.75 - 1)))
                if sep > 0:
                    node_def["attributes"].append(f'theme_override_constants/line_separation = {sep}')
        if get_eff("accelerator"):
            node_def["attributes"].append(f'metadata/torque_accelerator = {serialize_godot_string(get_eff("accelerator")["decoded_value"])}')
        # Window style
        prof_rec = get_eff("Profile")
        if prof_rec and prof_rec["decoded_value"] in self.profile_themes:
            theme_path = self.profile_themes[prof_rec["decoded_value"]]
            theme_idx = self._get_or_add_ext_resource("Theme", theme_path)
            node_def["attributes"].append(f'theme = ExtResource("{self.ext_resources[theme_idx - 1]["id"]}")')
        profile = self.profile_data.get(prof_rec["decoded_value"], {}) if prof_rec else {}
        if prof_rec and self.profile_data and not profile:
            self.diagnostics.append({"code":"UI-PROFILE-003","severity":"error","rule":"missing_required_profile","file":obj["source_span"]["file"],"line":prof_rec["line"],"message":"Required profile is unresolved: "+prof_rec["decoded_value"]})
        profile_props = profile.get("effective_properties", {})
        if g_cls=="LineEdit" and profile_props.get("numbersonly")=="1":
            script_idx=self._get_or_add_ext_resource("Script","res://scripts/converted_gui_numeric_edit.gd")
            node_def["attributes"].append(f'script = ExtResource("{self.ext_resources[script_idx-1]["id"]}")')
            self.diagnostics.append({"code":"UI-NUMERIC-001","severity":"warning","rule":"numeric_ascii_digits_only","file":obj["source_span"]["file"],"line":obj["source_span"]["start_line"],"message":"numbersOnly supports ASCII digits and empty editing state; sign, decimal and exponent semantics are not implemented"})
        if g_cls=="CheckBox" and profile.get("atlas",{}).get("slices"):
            script_idx=self._get_or_add_ext_resource("Script","res://scripts/converted_gui_checkbox.gd")
            node_def["attributes"].append(f'script = ExtResource("{self.ext_resources[script_idx-1]["id"]}")')
        if t_cls == "GuiTextCtrl":
            for source_flag, metadata_flag in (("autosizewidth", "torque_auto_size_width"), ("autosizeheight", "torque_auto_size_height")):
                if profile_props.get(source_flag) == "1":
                    node_def["attributes"].append(f'metadata/{metadata_flag} = true')
        if profile_props.get("justify") and g_cls in ("Label", "Button", "LineEdit") and not just_rec:
            alignment={"left":0,"center":1,"right":2}.get(profile_props["justify"].lower())
            if alignment is not None:
                node_def["attributes"].append(f'{"alignment" if g_cls in ("Button","LineEdit") else "horizontal_alignment"} = {alignment}')
        if profile_props.get("cankeyfocus") == "0":
            node_def["attributes"].append("focus_mode = 0")
        if profile_props.get("opaque") == "1" and g_cls == "Control":
            # The runtime installs a background child without changing source geometry.
            node_def["attributes"].append(f'metadata/torque_fill_color = {serialize_godot_string(profile_props.get("fillcolor", "0 0 0 0"))}')
        if t_cls in ("GuiWindowCtrl", "GuiChatTransWindowCtrl"):
            self.sub_resources.append({"id":f"Empty_{len(self.nodes)}","type":"StyleBoxEmpty","lines":[]})
            node_def["attributes"].append(f'theme_override_styles/panel = SubResource("Empty_{len(self.nodes)}")')

        if t_cls == "GuiTabCtrl":
            script_idx=self._get_or_add_ext_resource("Script","res://scripts/converted_gui_tabs.gd")
            node_def["attributes"].append(f'script = ExtResource("{self.ext_resources[script_idx-1]["id"]}")')
            for src,dst,default in (("tabSize","tab_size","64 20"),("margins","margins","0 0"),("selOffset","selected_offset","0 0"),("selSpace","selected_space","0 0"),("labelOffset","label_offset","0 0"),("IconSize","icon_size","0 0")):
                rec=get_eff(src); raw=rec["decoded_value"] if rec else default
                try:
                    x,y=map(float,raw.split()); node_def["attributes"].append(f'{dst} = Vector2({x}, {y})')
                except ValueError: pass
            node_def["attributes"].append('bottom_tabs = '+str(bool(get_eff("bottomTabs") and get_eff("bottomTabs")["decoded_value"]=="1")).lower())
            if get_eff("bevel") and get_eff("bevel")["decoded_value"].isdigit(): node_def["attributes"].append('bevel = '+get_eff("bevel")["decoded_value"])
            if get_eff("selectedTab") and get_eff("selectedTab")["decoded_value"].isdigit(): node_def["attributes"].append('current_tab = '+get_eff("selectedTab")["decoded_value"])
            for src,dst in (("fillcolor","fill_color"),("bordercolor","border_color")):
                raw=profile_props.get(src,"0 0 0 0").split()
                if len(raw)==3: raw.append("255")
                node_def["attributes"].append(f'{dst} = Color('+', '.join(str(float(v)/255) for v in raw)+')')
            atlas=profile.get("atlas",{})
            if atlas.get("rectangles"):
                tx=self._get_or_add_ext_resource("Texture2D",atlas["resource_path"])
                node_def["attributes"].extend([f'atlas_texture = ExtResource("{self.ext_resources[tx-1]["id"]}")','rectangles = Array[Rect2](['+', '.join('Rect2('+', '.join(map(str,r))+')' for r in atlas["rectangles"])+'])'])
            elif profile_props.get("bitmap"):
                self.diagnostics.append({"code":"UI-PROFILE-005","severity":"error","rule":"tab_atlas_semantics_unresolved","file":obj["source_span"]["file"],"line":prof_rec["line"],"message":profile.get("bitmap_error","missing tab atlas")})
        for prop,dest in (("variable","torque_variable"),("tabTooltip","torque_tab_tooltip")):
            if get_eff(prop): node_def["attributes"].append(f'metadata/{dest} = {serialize_godot_string(get_eff(prop)["decoded_value"])}')
        icon_rec=get_eff("tabIcon") or get_eff("normalIcon")
        if icon_rec:
            path=self._resolve_bitmap_path(icon_rec["decoded_value"],icon_rec["line"])
            if path:
                tx=self._get_or_add_ext_resource("Texture2D",path)
                node_def["attributes"].append(f'metadata/torque_tab_icon = ExtResource("{self.ext_resources[tx-1]["id"]}")')
        if get_eff("flashIcon"):
            path=self._resolve_bitmap_path(get_eff("flashIcon")["decoded_value"],get_eff("flashIcon")["line"])
            if path:
                tx=self._get_or_add_ext_resource("Texture2D",path)
                node_def["attributes"].append(f'metadata/torque_tab_alert_icon = ExtResource("{self.ext_resources[tx-1]["id"]}")')
        if t_cls in ("GuiScrollCtrl","GuiGlowScrollCtrl"):
            script_idx=self._get_or_add_ext_resource("Script","res://scripts/converted_gui_scroll.gd")
            node_def["attributes"].append(f'script = ExtResource("{self.ext_resources[script_idx-1]["id"]}")')
            node_def["attributes"].append('clip_contents = true')
            for src,dst in (("childMargin","child_margin"),):
                rec=get_eff(src)
                if rec:
                    try:
                        x,y=map(float,rec["decoded_value"].split());node_def["attributes"].append(f'{dst} = Vector2({x}, {y})')
                    except ValueError:pass
            for src,dst in (("leftScroll","left_scroll"),("stickBottom","stick_bottom"),("autoBottom","auto_bottom"),("willFirstRespond","will_first_respond")):
                rec=get_eff(src)
                if rec:node_def["attributes"].append(f'{dst} = '+str(rec["decoded_value"]=="1").lower())
            for src,dst in (("hScrollBar","horizontal_mode"),("vScrollBar","vertical_mode")):
                rec=get_eff(src)
                if rec:
                    mode={"never":0,"alwaysoff":0,"dynamic":1,"always":2,"alwayson":2}.get(rec["decoded_value"].lower())
                    if mode is not None:node_def["attributes"].append(f'{dst} = {mode}')
            if profile.get("atlas",{}).get("rectangles"):
                rects=profile["atlas"]["rectangles"]
                scroll_roles = profile["atlas"].get("source_profile", {}).get("scroll", {})
                vertical_roles = scroll_roles.get("vertical", [])
                horizontal_roles = scroll_roles.get("horizontal", [])
                if len(rects) != scroll_roles.get("rectangle_count") or len(vertical_roles) != 6 or len(horizontal_roles) != 6:
                    self.diagnostics.append({"code":"UI-PROFILE-006","severity":"error","rule":"scroll_atlas_semantics_unresolved","message":"Missing source-profile scrollbar roles"})
                else:
                    tx=self._get_or_add_ext_resource("Texture2D",profile["atlas"]["resource_path"])
                    node_def["attributes"].extend([f'atlas_texture = ExtResource("{self.ext_resources[tx-1]["id"]}")','rectangles = Array[Rect2](['+', '.join('Rect2('+', '.join(map(str,r))+')' for r in rects)+'])','vertical_roles = PackedInt32Array('+', '.join(map(str,vertical_roles))+')','horizontal_roles = PackedInt32Array('+', '.join(map(str,horizontal_roles))+')',f'vertical_thickness = {rects[vertical_roles[2]][2]}',f'horizontal_thickness = {rects[horizontal_roles[2]][3]}'])
            elif profile_props.get("bitmap"):
                self.diagnostics.append({"code":"UI-PROFILE-006","severity":"error","rule":"scroll_atlas_semantics_unresolved","file":obj["source_span"]["file"],"line":prof_rec["line"],"message":profile.get("bitmap_error","missing scroll atlas")})
        if g_cls=="HSlider" and profile:
            rects=profile.get("atlas",{}).get("rectangles",[])
            if len(rects)==5:
                script_idx=self._get_or_add_ext_resource("Script","res://scripts/converted_gui_slider.gd")
                tx=self._get_or_add_ext_resource("Texture2D",profile["atlas"]["resource_path"])
                node_def["attributes"].extend([f'script = ExtResource("{self.ext_resources[script_idx-1]["id"]}")',f'atlas_texture = ExtResource("{self.ext_resources[tx-1]["id"]}")','rectangles = Array[Rect2](['+', '.join('Rect2('+', '.join(map(str,r))+')' for r in rects)+'])'])
            else:
                self.diagnostics.append({"code":"UI-PROFILE-007","severity":"error","rule":"slider_atlas_semantics_unresolved","file":obj["source_span"]["file"],"line":prof_rec["line"],"message":profile.get("bitmap_error","slider requires five source rectangles")})
        if t_cls=="GuiTextListCtrl":
            script_idx=self._get_or_add_ext_resource("Script","res://scripts/converted_gui_text_list.gd")
            node_def["attributes"].append(f'script = ExtResource("{self.ext_resources[script_idx-1]["id"]}")')
            columns=get_eff("columns")
            if columns:
                values=columns["decoded_value"].split()
                if all(v.lstrip("-").isdigit() for v in values):node_def["attributes"].append('column_offsets = PackedInt32Array('+', '.join(values)+')')
                else:self.diagnostics.append({"code":"UI-TABLE-001","severity":"error","rule":"invalid_pixel_columns","file":obj["source_span"]["file"],"line":columns["line"],"message":"Text-list columns must be source integer pixel offsets"})
            for src,dst in (("fitParentWidth","fit_parent_width"),("resizeCell","resize_cell")):
                rec=get_eff(src)
                if rec:node_def["attributes"].append(f'{dst} = '+str(rec["decoded_value"]=="1").lower())
        if g_cls=="LineEdit" and get_eff("historySize"):
            rec=get_eff("historySize")
            if rec["decoded_value"].isdigit():node_def["attributes"].append(f'metadata/torque_history_size = {int(rec["decoded_value"])}')
        # Bitmaps
        bmp_rec = get_eff("bitmap")
        if bmp_rec and g_cls in ("TextureRect", "TextureButton"):
            line_no = bmp_rec["line"]
            b_path = self._resolve_bitmap_path(bmp_rec["decoded_value"], line=line_no)
            if b_path:
                tex_idx = self._get_or_add_ext_resource("Texture2D", b_path)
                res_id = self.ext_resources[tex_idx - 1]["id"]
                if g_cls == "TextureRect":
                    node_def["attributes"].append('expand_mode = 1')
                    node_def["attributes"].append(f'texture = ExtResource("{res_id}")')
                    if t_cls == "GuiChunkedBitmapCtrl":
                        node_def["attributes"].append('expand_mode = 1')
                        node_def["attributes"].append('stretch_mode = 6')
                    elif t_cls == "GuiFadeinBitmapCtrl":
                        node_def["attributes"].append('expand_mode = 1')
                        node_def["attributes"].append('stretch_mode = 5')
                elif g_cls == "TextureButton":
                    node_def["attributes"].extend(['ignore_texture_size = true', 'stretch_mode = 0'])
                    node_def["attributes"].append(f'texture_normal = ExtResource("{res_id}")')
                    h_path = self._resolve_bitmap_path(bmp_rec["decoded_value"] + "_h", line=line_no)
                    d_path = self._resolve_bitmap_path(bmp_rec["decoded_value"] + "_d", line=line_no)
                    i_path = self._resolve_bitmap_path(bmp_rec["decoded_value"] + "_i", line=line_no)
                    if h_path:
                        h_idx = self._get_or_add_ext_resource("Texture2D", h_path)
                        node_def["attributes"].append(f'texture_hover = ExtResource("{self.ext_resources[h_idx - 1]["id"]}")')
                    if d_path:
                        d_idx = self._get_or_add_ext_resource("Texture2D", d_path)
                        node_def["attributes"].append(f'texture_pressed = ExtResource("{self.ext_resources[d_idx - 1]["id"]}")')
                    if i_path:
                        i_idx = self._get_or_add_ext_resource("Texture2D", i_path)
                        node_def["attributes"].append(f'texture_disabled = ExtResource("{self.ext_resources[i_idx - 1]["id"]}")')

        url_rec=get_eff("onverseURL")
        if url_rec:
            node_def["attributes"].append(f'metadata/torque_onverse_url = {serialize_godot_string(url_rec["decoded_value"])}')
        link_rec = get_eff("linkType")
        if link_rec:
            node_def["attributes"].append(f'metadata/torque_link_type = {serialize_godot_string(link_rec["decoded_value"])}')
        # Command strings preserved as metadata without execution (case-insensitive)
        for cmd_alias in ("command", "altcommand", "rightmousecommand", "closecommand"):
            cmd_rec = get_eff(cmd_alias)
            if cmd_rec:
                ser_cmd = serialize_godot_string(cmd_rec["decoded_value"])
                node_def["attributes"].append(f'metadata/torque_{cmd_alias} = {ser_cmd}')
                key = command_registry_key(cmd_rec["decoded_value"])
                if key:
                    node_def["attributes"].append(f'metadata/torque_{cmd_alias}_key = {serialize_godot_string(key)}')

        # Accounting Ledger across all raw assignments
        for record in obj.get("assignments", []):
            p_key = record["property"]
            category, disposition_reason = self._property_disposition(p_key, record["decoded_value"], t_cls, g_cls)
            self.ledger[category] += 1
            self.ledger["entries"].append({
                "property": p_key,
                "raw_lexeme": record["raw_lexeme"],
                "decoded_value": record["decoded_value"],
                "category": category,
                "reason": disposition_reason,
                "control": node_name,
                "class": t_cls,
                "line": record["line"],
                "col": record["col"],
                "order": record["order"]
            })
            if category == "disabled_unavailable":
                node_def["attributes"].append(f'metadata/torque_unavailable_{p_key.lower()} = {serialize_godot_string(disposition_reason)}')
                if g_cls in ("Button","TextureButton"):
                    node_def["attributes"].extend(['disabled = true',f'metadata/torque_disabled_feature = {serialize_godot_string(disposition_reason)}',f'tooltip_text = {serialize_godot_string("Unavailable in local MVP") }'])
                self.diagnostics.append({"code":"UI-MVP-001","severity":"warning","rule":"explicitly_unavailable_feature","file":obj["source_span"]["file"],"line":record["line"],"property":p_key,"message":disposition_reason})
            elif category == "unsupported":
                self.diagnostics.append({
                    "code": "SEM-002",
                    "severity": "warning",
                    "rule": "unsupported_torque_feature",
                    "file": obj["source_span"]["file"],
                    "line": record["line"],
                    "col": record["col"],
                    "message": f"Property '{p_key}' has no Godot equivalent; retained in IR only",
                    "disposition": "retained_unimplemented"
                })
            elif category == "unclassified":
                self.diagnostics.append({
                    "code": "SEM-003",
                    "severity": "error",
                    "rule": "unclassified_property",
                    "file": obj["source_span"]["file"],
                    "line": record["line"],
                    "col": record["col"],
                    "message": f"Property '{p_key}' is unclassified in semantic taxonomy",
                    "disposition": "loss_detected"
                })
            elif category == "behavioral":
                self.diagnostics.append({
                    "code": "SEM-005",
                    "severity": "error",
                    "rule": "unimplemented_behavioral_property",
                    "file": obj["source_span"]["file"],
                    "line": record["line"],
                    "col": record["col"],
                    "message": f"Behavioral property '{p_key}' requires source-specific game logic",
                    "disposition": "blocking_behavioral_gap"
                })
            elif category == "retained_unimplemented":
                self.diagnostics.append({
                    "code": "SEM-004",
                    "severity": "error",
                    "rule": "retained_unimplemented_property",
                    "file": obj["source_span"]["file"],
                    "line": record["line"],
                    "col": record["col"],
                    "message": f"Property '{p_key}' is retained in IR but not converted to Godot scene properties",
                    "disposition": "retained_unimplemented"
                })

        self.nodes.append(node_def)
        current_path = node_name if not parent_path else f"{parent_path}/{node_name}"
        if parent_path is None:
            current_path = "."

        if t_cls in ("GuiWindowCtrl", "GuiChatTransWindowCtrl") and profile:
            atlas=profile.get("atlas", {}); rects=atlas.get("rectangles", [])
            window_roles = atlas.get("source_profile", {}).get("window", {})
            if len(rects) != window_roles.get("rectangle_count"):
                self.diagnostics.append({"code":"UI-PROFILE-004","severity":"error","rule":"window_atlas_semantics_unresolved","file":obj["source_span"]["file"],"line":prof_rec["line"],"message":"Window requires the binary-backed 26-rectangle atlas: "+profile.get("bitmap_error",str(len(rects))+" rectangles")})
            else:
                tex_idx=self._get_or_add_ext_resource("Texture2D",atlas["resource_path"])
                script_idx=self._get_or_add_ext_resource("Script","res://scripts/converted_gui_window_frame.gd")
                rect_literal="Array[Rect2](["+", ".join("Rect2("+", ".join(map(str,rect))+")" for rect in rects)+"])"
                colors=[profile_props.get(f"fillcolors[{i}]",profile_props.get("fillcolor","0 0 0 0")) for i in range(4)]
                if profile_props.get("gradient") != "1": colors=colors[:1]
                color_literal="PackedColorArray("+", ".join(", ".join(str(float(v)/255) for v in (c.split()+["255"] if len(c.split())==3 else c.split())) for c in colors)+")"
                self.nodes.append({"name":f"{node_name}_Frame","type":"Control","parent":current_path,"attributes":["anchor_right = 1.0","anchor_bottom = 1.0","mouse_filter = 2",f'script = ExtResource("{self.ext_resources[script_idx-1]["id"]}")',f'atlas_texture = ExtResource("{self.ext_resources[tex_idx-1]["id"]}")',f'rectangles = {rect_literal}',f'fill_colors = {color_literal}',f'expected_rectangles = {window_roles["rectangle_count"]}', 'active_title = PackedInt32Array('+', '.join(map(str,window_roles['active_title']))+')', 'inactive_title = PackedInt32Array('+', '.join(map(str,window_roles['inactive_title']))+')', 'borders = PackedInt32Array('+', '.join(map(str,window_roles['borders']))+')']})

        if t_cls in ("GuiWindowCtrl", "GuiChatTransWindowCtrl"):
            can_move = get_eff("canMove") and get_eff("canMove")["decoded_value"] == "1"
            can_close = get_eff("canClose") and get_eff("canClose")["decoded_value"] == "1"
            window_rects=profile.get("atlas",{}).get("rectangles",[])
            title_height = float(window_rects[17][3]) if len(window_rects)==26 else 26.0
            aux_parent = "." if parent_path is None else f"{parent_path}/{node_name}"
            if can_move:
                self.nodes.append({"name":f"{node_name}_TitleBar","type":"Control","parent":aux_parent,"attributes":["anchor_right = 1.0", f"offset_bottom = {title_height}", "mouse_filter = 0", f'metadata/torque_drag_window = {serialize_godot_string(node_name)}']})
                title_rec=get_eff("text")
                title=title_rec["decoded_value"] if title_rec else ""
                self.nodes.append({"name":f"{node_name}_Title","type":"Label","parent":f"{aux_parent}/{node_name}_TitleBar","attributes":[f'text = {serialize_godot_string(title)}','anchor_right = 1.0','anchor_bottom = 1.0',f'offset_left = {profile_props.get("textoffset","0 0").split()[0]}',f'offset_top = {profile_props.get("textoffset","0 0").split()[-1]}',f'offset_right = {-30.0}','mouse_filter = 2']})
            if can_close:
                close_attrs=[f'text = {serialize_godot_string("×")}',f'metadata/torque_window_close = {serialize_godot_string(node_name)}']
                close_attrs.extend([f'offset_left = {max(0.0,ext_w-26)}','offset_top = 1.0',f'offset_right = {ext_w}', 'offset_bottom = 25.0'])
                close_type="Button"
                rects=profile.get("atlas",{}).get("rectangles",[])
                if len(rects)==26:
                    close_type="TextureButton"; close_attrs=[f'metadata/torque_window_close = {serialize_godot_string(node_name)}', 'ignore_texture_size = true']
                    width,height=rects[0][2:]; tx=self._get_or_add_ext_resource("Texture2D",profile["atlas"]["resource_path"])
                    for index,state in enumerate(("normal","hover","pressed")):
                        sid=f"Close_{len(self.nodes)}_{state}"
                        # TODO: filter_clip = true on window Close AtlasTexture prevents edge sampling bleed
                        self.sub_resources.append({"id":sid,"type":"AtlasTexture","lines":[f'atlas = ExtResource("{self.ext_resources[tx-1]["id"]}")','region = Rect2('+', '.join(map(str,rects[index]))+')','filter_clip = true']})
                        close_attrs.append(f'texture_{state} = SubResource("{sid}")')
                    close_attrs.extend(['anchor_left = 1.0','anchor_right = 1.0',f'offset_left = {-width-4}',f'offset_right = {-4}',f'offset_top = {max(0,(title_height-height)/2)}',f'offset_bottom = {max(0,(title_height-height)/2)+height}'])
                self.nodes.append({"name":f"{node_name}_Close","type":close_type,"parent":aux_parent,"attributes":close_attrs})

            if get_eff("resizeHeight") and get_eff("resizeHeight")["decoded_value"]=="1":
                self.nodes.append({"name":f"{node_name}_ResizeGrip","type":"Control","parent":aux_parent,"attributes":['anchor_right = 1.0','anchor_top = 1.0','anchor_bottom = 1.0','offset_top = -6.0','mouse_default_cursor_shape = 6',f'metadata/torque_resize_window = {serialize_godot_string(node_name)}']})
            if get_eff("hasHelp") and get_eff("hasHelp")["decoded_value"]=="1" and len(window_rects)==26:
                help_attrs=['ignore_texture_size = true'];width,height=window_rects[12][2:]
                tx=self._get_or_add_ext_resource("Texture2D",profile["atlas"]["resource_path"])
                for index,state in enumerate(("normal","hover","pressed")):
                    sid=f"Help_{len(self.nodes)}_{state}"
                    # TODO: filter_clip = true on window Help AtlasTexture prevents edge sampling bleed
                    self.sub_resources.append({"id":sid,"type":"AtlasTexture","lines":[f'atlas = ExtResource("{self.ext_resources[tx-1]["id"]}")','region = Rect2('+', '.join(map(str,window_rects[12+index]))+')','filter_clip = true']})
                    help_attrs.append(f'texture_{state} = SubResource("{sid}")')
                help_attrs.extend(['anchor_left = 1.0','anchor_right = 1.0',f'offset_left = {-2*width-6}',f'offset_right = {-width-6}',f'offset_top = {max(0,(title_height-height)/2)}',f'offset_bottom = {max(0,(title_height-height)/2)+height}'])
                help_rec=get_eff("helpCommand")
                if help_rec:
                    key=command_registry_key(help_rec["decoded_value"])
                    if key:help_attrs.append(f'metadata/torque_command_key = {serialize_godot_string(key)}')
                self.nodes.append({"name":f"{node_name}_Help","type":"TextureButton","parent":aux_parent,"attributes":help_attrs})

        is_container_now = False
        for idx, ch in enumerate(obj.get("children", [])):
            self._walk_node(ch, parent_path=current_path, parent_is_container=is_container_now, node_index=idx + 1, parent_extent=(ext_w,ext_h) if has_ext else parent_extent)

    def _render_tscn(self):
        lines = ['[gd_scene format=3]', '']
        for ext in self.ext_resources:
            lines.append(f'[ext_resource type="{ext["type"]}" path="{ext["path"]}" id="{ext["id"]}"]')
        if self.ext_resources:
            lines.append('')
        for sub in self.sub_resources:
            lines.append(f'[sub_resource type="{sub["type"]}" id="{sub["id"]}"]')
            for l in sub["lines"]:
                lines.append(l)
            lines.append('')
        for n in self.nodes:
            if n["parent"] is None:
                lines.append(f'[node name="{n["name"]}" type="{n["type"]}"]')
            else:
                lines.append(f'[node name="{n["name"]}" type="{n["type"]}" parent="{n["parent"]}"]')
            for a in n["attributes"]:
                lines.append(a)
            lines.append('')
        return "\n".join(lines)

# --- Top-Level Pipeline Runner ------------------------------------------------

# --- SLI-003 travel directory bundle -----------------------------------------

DIRECTORY_REGION_FILES = (
    "Directory_Hub_Region.gui",
    "Directory_Penthouse_Region.gui",
    "Directory_Island_Region.gui",
    "Directory_Paradise_Region.gui",
    "Directory_Burning_Region.gui",
    "Directory_Forest_Region.gui",
    "Directory_AncientMoon_Region.gui",
    "Directory_Candyland_Region.gui",
    "Directory_Games_Region.gui",
    "Directory_Events_Region.gui",
)



class DirectoryBundleError(Exception):
    """An ambiguity in the bounded directory source that must stop generation."""


def _directory_diag(code, rule, file_path, line, message, severity="error"):
    return {
        "code": code,
        "severity": severity,
        "rule": rule,
        "file": str(file_path),
        "line": int(line),
        "col": 1,
        "message": message,
        "disposition": "fatal" if severity == "error" else "retained_unimplemented",
    }


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _image_dimensions(path):
    """Read PNG/JPEG dimensions without decoding pixels or external tools."""
    path = Path(path)
    with path.open("rb") as image:
        header = image.read(24)
        if header.startswith(b"\x89PNG\r\n\x1a\n") and len(header) >= 24:
            return [int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")]
        if not header.startswith(b"\xff\xd8"):
            return None
        image.seek(2)
        while True:
            prefix = image.read(1)
            if not prefix:
                return None
            if prefix != b"\xff":
                continue
            marker = image.read(1)
            while marker == b"\xff":
                marker = image.read(1)
            if not marker or marker in (b"\xd8", b"\xd9"):
                continue
            length_bytes = image.read(2)
            if len(length_bytes) != 2:
                return None
            segment_length = int.from_bytes(length_bytes, "big")
            if marker[0] in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
                dimensions = image.read(5)
                if len(dimensions) != 5:
                    return None
                height = int.from_bytes(dimensions[1:3], "big")
                width = int.from_bytes(dimensions[3:5], "big")
                return [width, height]
            image.seek(segment_length - 2, 1)


def _source_relative(path, source_dir):
    try:
        return str(Path(path).resolve().relative_to(Path(source_dir).resolve()))
    except ValueError:
        return Path(path).name


def _find_gui_property(declarations, name):
    wanted = name.lower()

    def walk(obj):
        for key, record in obj.get("effective_properties", {}).items():
            if key.lower() == wanted:
                return record
        for child in obj.get("children", []):
            found = walk(child)
            if found:
                return found
        return None

    for declaration in declarations:
        found = walk(declaration)
        if found:
            return found
    return None


def _count_gui_assignments(obj):
    return len(obj.get("assignments", [])) + sum(
        _count_gui_assignments(child) for child in obj.get("children", [])
    )


def _directory_controls(gui_name, declarations, locations, regions, map_name):
    """Collect bitmap-descendant buttons with source geometry and inert actions."""
    loc_by_url = {str(loc["location_name"]).casefold(): loc for loc in locations}
    region_ids = {str(region["region_id"]) for region in regions}
    output = []

    def prop(obj, key):
        return next((value for name, value in obj.get("effective_properties", {}).items() if name.casefold() == key.casefold()), None)

    def find_map_owners(node, ancestry=()):
        for child in node.get("children", []):
            bitmap = prop(child, "bitmap")
            if bitmap and Path(bitmap["decoded_value"]).name.casefold() == map_name.casefold():
                yield node, child, ancestry
            yield from find_map_owners(child, ancestry + (node,))

    for root in declarations:
        for owner, map_node, ancestry in find_map_owners(root):
            map_pos = prop(map_node, "position")
            map_extent = prop(map_node, "Extent")
            try:
                mx, my = (float(x) for x in map_pos["decoded_value"].split()) if map_pos else (0.0, 0.0)
                mw, mh = (float(x) for x in map_extent["decoded_value"].split()) if map_extent else (0.0, 0.0)
            except (ValueError, TypeError):
                mx = my = mw = mh = float("nan")

            owner_visible = all(
                not ((prop(ancestor, "Visible") or {}).get("decoded_value") == "0")
                for ancestor in (*ancestry, owner)
            )

            def visit(node, ancestor_x=0.0, ancestor_y=0.0, ancestor_visible=True):
                pos = prop(node, "position")
                visible_rec = prop(node, "Visible")
                visible = ancestor_visible and not (visible_rec and visible_rec["decoded_value"] == "0")
                try:
                    x, y = (float(v) for v in pos["decoded_value"].split()) if pos else (0.0, 0.0)
                except (ValueError, TypeError):
                    x = y = float("nan")
                if node is not map_node and node.get("class", "").endswith("ButtonCtrl"):
                    extent_rec = prop(node, "Extent")
                    try:
                        width, height = (float(v) for v in extent_rec["decoded_value"].split()) if extent_rec else (float("nan"), float("nan"))
                    except (ValueError, TypeError):
                        width = height = float("nan")
                    command, alt_command, url = prop(node, "Command"), prop(node, "AltCommand"), prop(node, "onverseURL")
                    action = None
                    if command:
                        match = re.fullmatch(r"DirectoryGUI\.showRegion\(([A-Za-z_][A-Za-z_0-9]*)\);", command["decoded_value"].strip())
                        if match and match.group(1) in region_ids:
                            action = {"kind": "region", "region_id": match.group(1)}
                    if url:
                        match = re.match(r"^ONVERSE://location/([^/]+)(?:/|$)", url["decoded_value"], re.I)
                        if match and match.group(1).casefold() in loc_by_url:
                            location = loc_by_url[match.group(1).casefold()]
                            action = {"kind": "location", "location_id": location["location_id"], "onverse_url": url["decoded_value"]}
                    geometry = [mx, my, mw, mh, x, y, width, height, ancestor_x, ancestor_y]
                    valid = all(math.isfinite(value) for value in geometry) and mw > 0 and mh > 0 and width > 0 and height > 0
                    if not valid:
                        raise DirectoryBundleError(f"Invalid hotspot geometry in {gui_name} at line {node['source_span']['start_line']}")
                    local_x, local_y = ancestor_x + x - mx, ancestor_y + y - my
                    if local_x < 0 or local_y < 0 or local_x + width > mw or local_y + height > mh:
                        raise DirectoryBundleError(f"Hotspot geometry is outside map bounds in {gui_name} at line {node['source_span']['start_line']}")
                    output.append({
                        "class": node["class"], "gui_file": gui_name,
                        "source_span": node["source_span"], "position": [local_x, local_y],
                        "extent": [width, height], "source_visible": visible,
                        "tooltip": (prop(node, "ToolTip") or {}).get("decoded_value", ""),
                        "command": command, "alt_command": alt_command, "onverseURL": url,
                        "action": action,
                    })
                for child in node.get("children", []):
                    visit(child, ancestor_x + x, ancestor_y + y, visible)
            # In the recovered GUIs the map and hotspot controls are siblings.
            # Normalize every sibling descendant against the bitmap's own
            # position while preserving inherited visibility and nested offsets.
            for child in owner.get("children", []):
                visit(child, 0.0, 0.0, owner_visible)
            output.append({
                "kind": "map_geometry", "gui_file": gui_name,
                "source_span": map_node["source_span"], "position": [mx, my],
                "extent": [mw, mh],
                "transform": {"generated_map_origin": [72.0, 40.0], "scale": [1.0, 1.0]},
            })
    return output


def _parse_directory_gui(path):
    """Parse one directory GUI through the same lexer/parser as normal mode."""
    text = Path(path).read_text(encoding="utf-8", errors="strict")
    # GUI files carry Torque callback functions after the serialized object
    # block. The bounded GUI parser consumes declarations only; retain line
    # numbering while excluding that executable tail from the parse input.
    object_text = re.split(r"(?m)^\s*function\b", text, maxsplit=1)[0]
    lexer = TorqueLexer(object_text, file_path=path.name)
    parser = TorqueGuiParser(lexer.tokens, file_path=path.name)
    declarations = parser.parse_file()
    return text, declarations, lexer.diagnostics + parser.diagnostics


def _split_call_arguments(argument_text):
    """Split a bounded Torque call while respecting quoted strings and escapes."""
    parts, current, quoted, escaped = [], [], False, False
    for char in argument_text:
        if quoted:
            current.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
            current.append(char)
        elif char == ',':
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    if quoted:
        raise DirectoryBundleError("Unterminated quoted directory registration argument")
    parts.append("".join(current).strip())
    return parts


def _strip_torque_comment(line):
    quoted = False
    escaped = False
    for index, char in enumerate(line):
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char == "/" and index + 1 < len(line) and line[index + 1] == "/":
            return line[:index]
    return line


def _extract_directory_registrations(cs_path, source_dir):
    """Extract exact addRegion/addLocation calls from one named function only."""
    cs_path = Path(cs_path)
    text = cs_path.read_text(encoding="utf-8", errors="strict")
    source_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    lines = text.splitlines()
    start = next(
        (i for i, line in enumerate(lines)
         if re.search(r"^\s*function\s+DirectoryGUI::initializeActiveDirectoryList\s*\(", line)),
        None,
    )
    if start is None:
        raise DirectoryBundleError("directoryGUI.cs has no initializeActiveDirectoryList function")

    depth = 0
    end = None
    for index in range(start, len(lines)):
        code = _strip_torque_comment(lines[index])
        # The approved source has braces only for the function body. Counting
        # them here bounds extraction and avoids harvesting later functions.
        depth += code.count("{") - code.count("}")
        if index > start and depth == 0:
            end = index
            break
    if end is None:
        raise DirectoryBundleError("initializeActiveDirectoryList has no closing brace")

    call_re = re.compile(
        r"^\s*%this\.(addRegion|addLocation)\s*\((.*)\)\s*;\s*$"
    )
    regions, locations = [], []
    for line_index in range(start, end + 1):
        raw_line = lines[line_index]
        stripped_line = _strip_torque_comment(raw_line)
        match = call_re.match(stripped_line)
        if not match:
            if re.search(r"%this\s*\.\s*add(?:Region|Location)\b", stripped_line):
                raise DirectoryBundleError(f"Malformed directory registration at line {line_index + 1}: {raw_line.strip()}")
            continue
        kind, argument_text = match.groups()
        parts = _split_call_arguments(argument_text)
        expected = 2 if kind == "addRegion" else 3
        if len(parts) not in (expected, expected + 1):
            raise DirectoryBundleError(
                f"{kind} at line {line_index + 1} has {len(parts)} arguments; "
                f"expected {expected} or {expected + 1}"
            )
        col = raw_line.find("%this") + 1
        span = {
            "file": _source_relative(cs_path, source_dir),
            "start_line": line_index + 1,
            "start_col": max(col, 1),
            "end_line": line_index + 1,
            "end_col": len(raw_line) + 1,
        }
        base = {
            "source_file": _source_relative(cs_path, source_dir),
            "source_line": line_index + 1,
            "source_text": raw_line.strip(),
            "source_sha256": source_hash,
            "source_span": span,
        }
        if kind == "addRegion":
            region_name, directory_ui = parts[:2]
            if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", region_name) or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", directory_ui):
                raise DirectoryBundleError(f"Invalid addRegion identifier at line {line_index + 1}")
            item = dict(base)
            item.update({
                "region_id": region_name,
                "directory_ui": directory_ui,
                "dependencies": _split_directory_dependencies(parts[2:]),
            })
            regions.append(item)
        else:
            location_id, location_name, directory_ui = parts[:3]
            if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", directory_ui):
                raise DirectoryBundleError(f"Invalid addLocation UI identifier at line {line_index + 1}")
            if not re.fullmatch(r"\d+", location_id):
                raise DirectoryBundleError(
                    f"Location ID '{location_id}' at line {line_index + 1} is not numeric"
                )
            if not (location_name.startswith('"') and location_name.endswith('"')):
                raise DirectoryBundleError(
                    f"Location name at line {line_index + 1} must be a quoted string"
                )
            item = dict(base)
            item.update({
                "location_id": int(location_id),
                "location_name": decode_torque_string(location_name),
                "directory_ui": directory_ui,
                "dependencies": _split_directory_dependencies(parts[3:]),
            })
            locations.append(item)
    return regions, locations


def _split_directory_dependencies(parts):
    if not parts:
        return []
    if len(parts) != 1:
        raise DirectoryBundleError("Directory registration has more than one dependency expression")
    expression = parts[0]
    values = [value.strip() for value in re.split(r"\bTAB\b", expression) if value.strip()]
    if any(not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", value) for value in values):
        raise DirectoryBundleError(f"Unsupported directory dependency expression '{expression}'")
    return values


def _validate_directory_registrations(regions, locations):
    diagnostics = []
    checks = (
        ([item["region_id"] for item in regions], "region ID", "DIR-001"),
        ([item["directory_ui"] for item in regions], "region UI", "DIR-002"),
        ([item["location_id"] for item in locations], "location ID", "DIR-003"),
    )
    for values, label, code in checks:
        seen = set()
        for value in values:
            if value in seen:
                diagnostics.append(_directory_diag(code, "duplicate_registration", "directoryGUI.cs", 0, f"Duplicate {label} '{value}'"))
            seen.add(value)
    valid = {item["region_id"] for item in regions} | {item["directory_ui"] for item in regions}
    region_by_name = {item["region_id"]: item for item in regions}
    ui_to_name = {item["directory_ui"]: item["region_id"] for item in regions}
    graph = {item["region_id"]: [] for item in regions}
    for item in regions + locations:
        for dependency in item["dependencies"]:
            if dependency not in valid:
                diagnostics.append(_directory_diag("DIR-004", "unknown_dependency", item["source_file"], item["source_line"], f"Unknown directory dependency '{dependency}'"))
            elif item in regions:
                target = dependency if dependency in region_by_name else ui_to_name.get(dependency)
                if target:
                    graph[item["region_id"]].append(target)
    visiting, visited = set(), set()
    def visit(region_id):
        if region_id in visiting:
            diagnostics.append(_directory_diag("DIR-015", "dependency_cycle", region_by_name[region_id]["source_file"], region_by_name[region_id]["source_line"], f"Directory dependency cycle includes '{region_id}'"))
            return
        if region_id in visited:
            return
        visiting.add(region_id)
        for target in graph[region_id]:
            visit(target)
        visiting.remove(region_id)
        visited.add(region_id)
    for region_id in graph:
        visit(region_id)
    return diagnostics


def _directory_source_root(source_root):
    source_root = Path(source_root)
    # .../onverse/client/locationsystem/ui/directory -> .../onverse
    if len(source_root.parents) >= 4 and source_root.parent.name == "ui" and source_root.parent.parent.name == "locationsystem":
        return source_root.parents[3]
    return source_root.parent


def _directory_registration_graph(cs_path):
    """Return the literal GUI exec allowlist with source provenance."""
    text = Path(cs_path).read_text(encoding="utf-8", errors="strict")
    pattern = re.compile(r'(?m)^\s*exec\s*\(\s*"\./([^"/]+\.gui)"\s*\)\s*;')
    records = []
    for match in pattern.finditer(text):
        line = text.count("\n", 0, match.start()) + 1
        filename = match.group(1)
        records.append({"file": filename, "source_span": {"file": Path(cs_path).name, "start_line": line, "end_line": line}, "source_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()})
    return records


def _directory_find_identity(declarations, identity):
    found = []
    def visit(node):
        if node.get("name") == identity:
            found.append(node)
        for child in node.get("children", []):
            visit(child)
    for declaration in declarations:
        visit(declaration)
    if len(found) != 1:
        raise DirectoryBundleError(f"Expected one declaration named {identity}, found {len(found)}")
    return found[0]


def _area_gui_record(gui_name, identity, declarations, source_tree, locations, regions):
    """Extract source-owned area map, description and map-child controls."""
    owner = _directory_find_identity(declarations, identity)
    def prop(node, key):
        return next((value for name, value in node.get("effective_properties", {}).items() if name.casefold() == key.casefold()), None)
    def vector(node, key, default=None):
        record = prop(node, key)
        if not record:
            return default
        try:
            values = [float(item) for item in record["decoded_value"].split()]
            if len(values) != 2 or not all(math.isfinite(item) for item in values):
                raise ValueError()
            return values
        except (ValueError, TypeError):
            raise DirectoryBundleError(f"Invalid {key} geometry in {gui_name} at line {record.get('line', 0)}")
    maps = []
    def walk(node):
        bitmap = prop(node, "bitmap")
        if node.get("class") == "GuiBitmapCtrl" and bitmap:
            maps.append(node)
        for child in node.get("children", []):
            walk(child)
    walk(owner)
    if not maps:
        raise DirectoryBundleError(f"No primary map under {identity}")
    def map_area(node):
        extent = vector(node, "Extent")
        return extent[0] * extent[1] if extent and min(extent) > 0 else -1.0
    ranked = sorted(((map_area(node), node) for node in maps), key=lambda pair: pair[0], reverse=True)
    if ranked[0][0] <= 0 or (len(ranked) > 1 and math.isclose(ranked[0][0], ranked[1][0])):
        raise DirectoryBundleError(f"Ambiguous primary map under {identity}; {len(maps)} equally sized candidates")
    map_node = ranked[0][1]
    map_bitmap = prop(map_node, "bitmap")
    map_path = Path(map_bitmap["decoded_value"]).name
    map_pos = vector(map_node, "position", [0.0, 0.0])
    map_extent = vector(map_node, "Extent")
    if not map_extent or min(map_extent) <= 0:
        raise DirectoryBundleError(f"Invalid primary map extent in {gui_name} at line {map_node['source_span']['start_line']}")
    controls = []
    icon_paths = set()
    def visit_hotspot(node, ax, ay, visible=True):
        pos = vector(node, "position", [0.0, 0.0])
        shown = prop(node, "Visible")
        visible = visible and not (shown and shown["decoded_value"] == "0")
        x, y = ax + pos[0], ay + pos[1]
        if node is not map_node and node.get("class", "").endswith("ButtonCtrl"):
            extent = vector(node, "Extent")
            if not extent or min(extent) <= 0 or x < -map_extent[0] or y < -map_extent[1] or x + extent[0] > 2.0 * map_extent[0] or y + extent[1] > 2.0 * map_extent[1]:
                raise DirectoryBundleError(f"Invalid hotspot geometry in {gui_name} at line {node['source_span']['start_line']}")
            bitmap = prop(node, "bitmap")
            base = Path(bitmap["decoded_value"]) if bitmap else None
            if base:
                icon_paths.add(base.as_posix())
            target = prop(node, "onverseURL")
            link_type = prop(node, "linkType")
            action = prop(node, "Command")
            controls.append({"source_span": node["source_span"], "position": [x, y], "extent": extent, "source_visible": visible,
                "tooltip": (prop(node, "ToolTip") or {}).get("decoded_value", ""), "bitmap_base": base.as_posix() if base else "",
                "link_type": (link_type or {}).get("decoded_value", ""), "source_target": (target or {}).get("decoded_value", ""),
                "command": (action or {}).get("decoded_value", ""), "house_name": (prop(node, "houseName") or {}).get("decoded_value", ""),
                "profile": (prop(node, "Profile") or {}).get("decoded_value", ""), "class": node.get("class", "")})
        for child in node.get("children", []):
            visit_hotspot(child, x, y, visible)
    for child in map_node.get("children", []):
        visit_hotspot(child, 0.0, 0.0, True)
    description = None
    instance_controls = []
    def inspect_children(node):
        nonlocal description
        if node is not map_node and node.get("class") == "GuiMLTextCtrl":
            text = prop(node, "text")
            if text:
                description = {"text": text["decoded_value"], "raw": text["raw_value"], "raw_lexeme": text["raw_lexeme"], "source_span": node["source_span"], "position": vector(node, "position", [0.0, 0.0]), "extent": vector(node, "Extent", [0.0, 0.0])}
        if node.get("class") in ("GuiBitmapSetButtonCtrl", "GuiTextListCtrl"):
            instance_controls.append({"class": node["class"], "source_span": node["source_span"], "tooltip": (prop(node, "ToolTip") or {}).get("decoded_value", ""), "command": (prop(node, "Command") or {}).get("decoded_value", ""), "disposition": "disabled_offline_server_data_unavailable"})
        for child in node.get("children", []): inspect_children(child)
    inspect_children(owner)
    raw_description = description.get("text", "") if description else ""
    if description:
        import html
        plain = re.sub(r"(?i)<br\s*/?>", "\n", raw_description)
        description["text"] = html.unescape(re.sub(r"<[^>]*>", "", plain))
    return {"gui_file": gui_name, "directory_ui": identity, "source_span": owner["source_span"], "tab_label": (prop(owner, "tabLabel") or {}).get("decoded_value", "Area"),
        "map_file": map_path, "map_source_span": map_node["source_span"], "map_position": map_pos, "map_extent": map_extent,
        "description": description, "poi_controls": controls, "offline_controls": instance_controls, "icon_bases": sorted(icon_paths)}


def _directory_godot_string(value):
    return serialize_godot_string(str(value))


def _directory_scene_text(manifest):
    assets, regions, locations = manifest["assets"], manifest["regions"], manifest["locations"]
    controls = manifest.get("source_controls", [])
    areas = manifest.get("areas", [])
    geometry_by_gui = {item["gui_file"]: item for item in controls if item.get("kind") == "map_geometry"}
    asset_by_id = {item["asset_id"]: item for item in assets}
    def source_extent(gui_file, asset_id):
        geometry = geometry_by_gui.get(gui_file, {})
        extent = geometry.get("extent")
        if extent and len(extent) == 2 and min(extent) > 0:
            return extent
        dimensions = asset_by_id[asset_id].get("source_dimensions")
        if dimensions:
            return dimensions
        raise DirectoryBundleError(f"No source-proven dimensions for map {gui_file}")
    lines = ["[gd_scene format=3]", "", '[ext_resource type="Script" path="res://generated/travel_directory/travel_directory.gd" id="1_script"]']
    resources = {}
    for index, asset in enumerate(assets, 2):
        resources[asset["asset_id"]] = f"{index}_{asset['asset_id']}"
        lines.append(f'[ext_resource type="Texture2D" path="res://generated/travel_directory/assets/{asset["generated_file"]}" id="{resources[asset["asset_id"]]}"]')
    lines += ["", '[sub_resource type="StyleBoxFlat" id="StyleBoxHotspot"]', "bg_color = Color(0, 0, 0, 0)", "border_width_left = 2", "border_width_top = 2", "border_width_right = 2", "border_width_bottom = 2", "border_color = Color(0.35, 0.85, 1, 0.9)", "corner_radius_top_left = 3", "corner_radius_top_right = 3", "corner_radius_bottom_right = 3", "corner_radius_bottom_left = 3", "", '[node name="TravelDirectory" type="Control"]', "anchors_preset = 15", "anchor_right = 1.0", "anchor_bottom = 1.0", "grow_horizontal = 2", "grow_vertical = 2", 'script = ExtResource("1_script")', "",
      '[node name="Background" type="ColorRect" parent="."]', "anchors_preset = 15", "anchor_right = 1.0", "anchor_bottom = 1.0", "grow_horizontal = 2", "grow_vertical = 2", "color = Color(0.035, 0.055, 0.11, 1)", "mouse_filter = 2", "",
      '[node name="Title" type="Label" parent="."]', "offset_left = 24.0", "offset_top = 12.0", "offset_right = 580.0", "offset_bottom = 42.0", 'text = "Onverse Travel Directory"', "theme_override_font_sizes/font_size = 22", "",
      '[node name="Status" type="Label" parent="."]', "anchor_top = 1.0", "anchor_bottom = 1.0", "anchor_right = 1.0", "offset_left = 24.0", "offset_top = -50.0", "offset_right = -124.0", "offset_bottom = -10.0", "autowrap_mode = 3", 'text = "Offline directory ready."', 'metadata/role = "status"', "",
      '[node name="Close" type="Button" parent="."]', "anchor_left = 1.0", "anchor_right = 1.0", "offset_left = -116.0", "offset_top = 12.0", "offset_right = -24.0", "offset_bottom = 42.0", 'text = "Close"', 'metadata/action = "close"', "",
      '[node name="WorldMapView" type="Control" parent="."]', "anchor_left = 0.03", "anchor_top = 0.18", "anchor_right = 0.97", "anchor_bottom = 1.0", "offset_bottom = -60.0", 'metadata/view_id = "world"', "",
      '[node name="WorldMap" type="TextureRect" parent="WorldMapView"]', "offset_left = 72.0", "offset_top = 40.0", f"offset_right = {72 + source_extent('Directory_World.gui', 'world_map')[0]}", f"offset_bottom = {40 + source_extent('Directory_World.gui', 'world_map')[1]}", f'texture = ExtResource("{resources["world_map"]}")', f'metadata/source_extent = Vector2({source_extent("Directory_World.gui", "world_map")[0]}, {source_extent("Directory_World.gui", "world_map")[1]})', "expand_mode = 1", "stretch_mode = 5", "mouse_filter = 2", "",
      '[node name="WorldBack" type="Button" parent="WorldMapView"]', "offset_left = 0.0", "offset_top = 0.0", "offset_right = 124.0", "offset_bottom = 32.0", 'text = "World Map"', 'disabled = true', "",
      '[node name="AllLocations" type="ScrollContainer" parent="WorldMapView"]', "offset_left = 0.0", "offset_top = 360.0", "offset_right = 752.0", "offset_bottom = 424.0", "horizontal_scroll_mode = 0", "vertical_scroll_mode = 1", "",
      '[node name="Items" type="GridContainer" parent="WorldMapView/AllLocations"]', "columns = 4", "size_flags_horizontal = 3", ""]
    for location in locations:
        lines += [f'[node name="Location_{location["location_id"]}" type="Button" parent="WorldMapView/AllLocations/Items"]', "custom_minimum_size = Vector2(180, 28)", f'text = {_directory_godot_string(location["location_name"])}', f'metadata/location_id = {location["location_id"]}', ""]
    for idx, hotspot in enumerate(c for c in controls if c.get("kind") != "map_geometry" and c["gui_file"] == "Directory_World.gui"):
        action = hotspot.get("action")
        node = f"WorldHotspot_{idx}"
        x, y = hotspot["position"]; width, height = hotspot["extent"]
        lines += [f'[node name="{node}" type="Button" parent="WorldMapView"]', f"offset_left = {72+x}", f"offset_top = {40+y}", f"offset_right = {72+x+width}", f"offset_bottom = {40+y+height}", 'flat = true', 'theme_override_styles/hover = SubResource("StyleBoxHotspot")', 'theme_override_styles/focus = SubResource("StyleBoxHotspot")', 'tooltip_text = ' + _directory_godot_string(hotspot.get("tooltip", "")), "focus_mode = 2", "mouse_default_cursor_shape = 2", 'metadata/source_visible = ' + str(hotspot["source_visible"]).lower(), 'metadata/source_hotspot = true', f'metadata/source_position = Vector2({x}, {y})', f'metadata/source_extent = Vector2({width}, {height})']
        if not hotspot["source_visible"]: lines.append("visible = false")
        if action and action["kind"] == "region": lines.append(f'metadata/region_id = {_directory_godot_string(action["region_id"])}')
        elif action and action["kind"] == "location":
            lines.append(f'metadata/location_id = {action["location_id"]}')
            lines.append(f'metadata/source_onverse_url = {_directory_godot_string(action["onverse_url"])}')
        lines.append("")
    for region in regions:
        panel = f'Region_{region["region_id"]}'
        extent = source_extent(f'{region["directory_ui"]}.gui', region["asset_id"])
        lines += [f'[node name="{panel}" type="Control" parent="."]', "anchor_left = 0.03", "anchor_top = 0.18", "anchor_right = 0.97", "anchor_bottom = 1.0", "offset_bottom = -60.0", "visible = false", f'metadata/view_id = {_directory_godot_string(region["region_id"])}', "",
          f'[node name="ViewTitle" type="Label" parent="{panel}"]', "offset_left = 12.0", "offset_top = 0.0", "offset_right = 600.0", "offset_bottom = 34.0", f'text = {_directory_godot_string(region["region_id"] + " Region")}', "",
          f'[node name="Back" type="Button" parent="{panel}"]', "offset_left = 624.0", "offset_top = 0.0", "offset_right = 748.0", "offset_bottom = 32.0", 'text = "Back to World"', 'metadata/action = "world"', "",
          f'[node name="Map" type="TextureRect" parent="{panel}"]', "offset_left = 72.0", "offset_top = 40.0", f"offset_right = {72 + extent[0]}", f"offset_bottom = {40 + extent[1]}", f'texture = ExtResource("{resources[region["asset_id"]]}")', f'metadata/source_extent = Vector2({extent[0]}, {extent[1]})', "expand_mode = 1", "stretch_mode = 5", "mouse_filter = 2", "",
          f'[node name="AllLocations" type="ScrollContainer" parent="{panel}"]', "offset_left = 0.0", "offset_top = 360.0", "offset_right = 752.0", "offset_bottom = 424.0", "horizontal_scroll_mode = 0", "vertical_scroll_mode = 1", "",
          f'[node name="Items" type="GridContainer" parent="{panel}/AllLocations"]', "columns = 4", "size_flags_horizontal = 3", ""]
        region_locations = [loc for loc in locations if region["region_id"] in loc["dependencies"] or region["directory_ui"] in loc["dependencies"]]
        for location in region_locations:
            lines += [f'[node name="Location_{location["location_id"]}" type="Button" parent="{panel}/AllLocations/Items"]', "custom_minimum_size = Vector2(180, 28)", f'text = {_directory_godot_string(location["location_name"])}', f'metadata/location_id = {location["location_id"]}', ""]
        for idx, hotspot in enumerate(c for c in controls if c.get("kind") != "map_geometry" and c["gui_file"] == f'{region["directory_ui"]}.gui'):
            action = hotspot.get("action"); x, y = hotspot["position"]; width, height = hotspot["extent"]
            lines += [f'[node name="Hotspot_{region["region_id"]}_{idx}" type="Button" parent="{panel}"]', f"offset_left = {72+x}", f"offset_top = {40+y}", f"offset_right = {72+x+width}", f"offset_bottom = {40+y+height}", 'flat = true', 'theme_override_styles/hover = SubResource("StyleBoxHotspot")', 'theme_override_styles/focus = SubResource("StyleBoxHotspot")', 'tooltip_text = ' + _directory_godot_string(hotspot.get("tooltip", "")), "focus_mode = 2", "mouse_default_cursor_shape = 2", 'metadata/source_visible = ' + str(hotspot["source_visible"]).lower(), 'metadata/source_hotspot = true', f'metadata/source_position = Vector2({x}, {y})', f'metadata/source_extent = Vector2({width}, {height})']
            if not hotspot["source_visible"]: lines.append("visible = false")
            if action and action["kind"] == "region": lines.append(f'metadata/region_id = {_directory_godot_string(action["region_id"])}')
            elif action and action["kind"] == "location":
                lines.append(f'metadata/location_id = {action["location_id"]}')
                lines.append(f'metadata/source_onverse_url = {_directory_godot_string(action["onverse_url"])}')
            lines.append("")
    # Shared view tabs sit at the top of the source-derived directory canvas.
    for index, (key, label) in enumerate((("world", "World"), ("region", "Region"), ("area", "Area"))):
        lines += [f'[node name="Tab_{key.title()}" type="Button" parent="."]', f"offset_left = {24 + index * 112}.0", "offset_top = 52.0", f"offset_right = {124 + index * 112}.0", "offset_bottom = 84.0", f'text = {_directory_godot_string(label)}', f'metadata/tab = {_directory_godot_string(key)}', ""]
    for area in areas:
        location = area["location"]
        area_name = f'Area_{location["location_id"]}'
        map_asset = next(item for item in assets if item["asset_id"] == area["map_asset_id"])
        lines += [f'[node name="{area_name}" type="Control" parent="."]', "anchor_left = 0.03", "anchor_top = 0.18", "anchor_right = 0.97", "anchor_bottom = 1.0", "offset_bottom = -60.0", "visible = false", f'metadata/view_id = "area"', f'metadata/location_id = {location["location_id"]}', "",
          f'[node name="AreaTitle" type="Label" parent="{area_name}"]', "offset_left = 12.0", "offset_top = 0.0", "offset_right = 560.0", "offset_bottom = 32.0", f'text = {_directory_godot_string(location["location_name"] + " — " + area["tab_label"])}', "",
          f'[node name="Back" type="Button" parent="{area_name}"]', "offset_left = 624.0", "offset_top = 0.0", "offset_right = 748.0", "offset_bottom = 32.0", 'text = "Back to Region"', 'metadata/action = "region"', f'metadata/location_id = {location["location_id"]}', "",
          f'[node name="Description" type="ScrollContainer" parent="{area_name}"]', "offset_left = 12.0", "offset_top = 40.0", "offset_right = 740.0", "offset_bottom = 132.0", "horizontal_scroll_mode = 0", "vertical_scroll_mode = 1", 'metadata/role = "description"', 'metadata/source_raw = ' + _directory_godot_string((area.get("description") or {}).get("raw", "")), "",
          f'[node name="Text" type="RichTextLabel" parent="{area_name}/Description"]', "layout_mode = 2", "size_flags_horizontal = 3", "fit_content = true", "scroll_active = false", "autowrap_mode = 3", "theme_override_font_sizes/normal_font_size = 14", f'text = {_directory_godot_string((area.get("description") or {}).get("text", ""))}', "",
          f'[node name="OfflineInstances" type="Label" parent="{area_name}"]', "offset_left = 12.0", "offset_top = 136.0", "offset_right = 740.0", "offset_bottom = 162.0", "autowrap_mode = 3", 'text = "Instance information unavailable offline."', 'metadata/role = "offline_instance_disposition"', "",
          f'[node name="Map" type="TextureRect" parent="{area_name}"]', "offset_left = 73.0", "offset_top = 170.0", f"offset_right = {73 + area['map_extent'][0]}", f"offset_bottom = {149 + area['map_extent'][1]}", f'texture = ExtResource("{resources[map_asset["asset_id"]]}")', f'metadata/source_extent = Vector2({area["map_extent"][0]}, {area["map_extent"][1]})', "expand_mode = 1", "stretch_mode = 5", "mouse_filter = 2", ""]
        for poi_index, poi in enumerate(area["poi_controls"]):
            icon = poi.get("asset_ids", {})
            px, py = poi["position"]; pw, ph = poi["extent"]
            # TextureButton has no text/style minimum; this preserves tiny source-proven POI extents.
            node_type = "TextureButton"
            lines += [f'[node name="AreaPOI_{location["location_id"]}_{poi_index}" type="{node_type}" parent="{area_name}"]', f"offset_left = {73 + px}", f"offset_top = {149 + py}", f"offset_right = {73 + px + pw}", f"offset_bottom = {149 + py + ph}"]
            lines.append("ignore_texture_size = true")
            for state in ("normal", "hover", "pressed", "disabled"):
                asset_id = icon.get(state)
                if asset_id:
                    prop = "texture_normal" if state == "normal" else "texture_hover" if state == "hover" else "texture_pressed" if state == "pressed" else "texture_disabled"
                    lines.append(f'{prop} = ExtResource("{resources[asset_id]}")')
            if icon:
                lines += ["ignore_texture_size = true", "stretch_mode = 1"]
            else:
                lines += ['metadata/atlas_disposition = "not_decoded_transparent_source_rect"']
            poi_tip = poi["tooltip"] or poi["house_name"]
            lines += ['metadata/source_hotspot = true', f'metadata/source_position = Vector2({px}, {py})', f'metadata/source_extent = Vector2({pw}, {ph})', 'metadata/area_destination = true', 'metadata/location_id = ' + str(location["location_id"]), 'metadata/location_name = ' + _directory_godot_string(location["location_name"]), 'metadata/link_type = ' + _directory_godot_string(poi["link_type"]), 'metadata/source_target = ' + _directory_godot_string(poi["source_target"]), 'metadata/source_tooltip = ' + _directory_godot_string(poi_tip), 'metadata/house_name = ' + _directory_godot_string(poi["house_name"]), 'metadata/source_profile = ' + _directory_godot_string(poi["profile"]), 'tooltip_text = ' + _directory_godot_string(poi_tip), 'metadata/source_visible = ' + str(poi["source_visible"]).lower()]
            if not poi["source_visible"]: lines.append("visible = false")
            lines.append("")
        for offline_index, control in enumerate(area["offline_controls"]):
            lines += [f'[node name="OfflineControl_{location["location_id"]}_{offline_index}" type="Button" parent="{area_name}"]', 'visible = false', 'disabled = true', 'tooltip_text = ' + _directory_godot_string(control["tooltip"]), 'metadata/offline_disposition = "disabled_offline_server_data_unavailable"', ""]
    return "\n".join(lines)


def _directory_script_text(manifest):
    regions = json.dumps(
        [{key: region[key] for key in ("region_id", "directory_ui", "dependencies", "asset_id")} for region in manifest["regions"]],
        ensure_ascii=False, separators=(",", ":"), sort_keys=False,
    )
    locations = json.dumps(
        [{key: location[key] for key in ("location_id", "location_name", "directory_ui", "dependencies")} for location in manifest["locations"]],
        ensure_ascii=False, separators=(",", ":"), sort_keys=False,
    )
    areas = json.dumps([{"location_id": area["location"]["location_id"], "region_ids": area["location"]["dependencies"], "tab_label": area["tab_label"]} for area in manifest.get("areas", [])], separators=(",", ":"))
    return f"""extends Control

signal travel_requested(location_id: int, location_name: String, onverse_url: String)
signal close_requested

const REGIONS: Array = {regions}
const LOCATIONS: Array = {locations}
const AREAS: Array = {areas}

var current_view: String = "world"
var selected_location_id: int = -1
var active_region_id: String = ""
var last_travel_request: Dictionary = {{}}
@onready var status_label: Label = $Status
@onready var world_map_view: Control = $WorldMapView
@onready var tab_region: Button = $Tab_Region
@onready var tab_area: Button = $Tab_Area

signal area_destination_selected(location_id: int, location_name: String, link_type: String, source_target: String)

func _ready() -> void:
    for button in find_children("*", "BaseButton", true, false):
        if button.has_meta("area_destination"):
            button.pressed.connect(func() -> void: _select_area_destination(button))
        elif button.has_meta("region_id"):
            button.pressed.connect(func() -> void: show_region(str(button.get_meta("region_id"))))
        elif button.has_meta("action") and str(button.get_meta("action")) == "world":
            button.pressed.connect(show_world)
        elif button.has_meta("action") and str(button.get_meta("action")) == "region":
            button.pressed.connect(show_active_region)
        elif button.has_meta("action") and str(button.get_meta("action")) == "close":
            button.pressed.connect(func() -> void: close_requested.emit())
        elif button.has_meta("location_id"):
            var source_url: String = str(button.get_meta("source_onverse_url", ""))
            button.pressed.connect(func() -> void:
                var location_id: int = int(button.get_meta("location_id"))
                show_area(location_id)
                request_travel(location_id, source_url)
            )
    ($Tab_World as Button).pressed.connect(show_world)
    get_viewport().size_changed.connect(_layout_all_views)
    tab_region.pressed.connect(show_active_region)
    tab_area.pressed.connect(show_selected_area)
    _layout_all_views()
    show_world()

func _layout_all_views() -> void:
    _layout_directory_view(world_map_view, "WorldMap", true)
    for region in REGIONS:
        var panel: Control = _directory_view_node("Region", region["region_id"])
        if panel != null:
            _layout_directory_view(panel, "Map", true)
    for area in AREAS:
        var area_panel: Control = _directory_view_node("Area", area["location_id"])
        if area_panel != null:
            _layout_directory_view(area_panel, "Map", false)

func _directory_view_node(kind: String, identifier: Variant) -> Control:
    var node_name: String = String("%s_%s" % [kind, str(identifier)])
    return get_node_or_null(NodePath(node_name)) as Control

func _layout_directory_view(view: Control, map_name: String, has_list: bool) -> void:
    var map: TextureRect = view.get_node_or_null(map_name) as TextureRect
    if map == null:
        return
    var source_extent: Vector2 = map.get_meta("source_extent", Vector2(1.0, 1.0)) as Vector2
    if source_extent.x <= 0.0 or source_extent.y <= 0.0:
        return
    var map_top: float = 40.0 if has_list else 170.0
    var list_gap: float = 17.0
    var footer_gap: float = 8.0
    var list_height: float = 64.0
    var available_width: float = maxf(1.0, view.size.x - 16.0)
    var available_height: float = maxf(1.0, view.size.y - map_top - footer_gap - (list_height + list_gap if has_list else 0.0))
    var scale: float = minf(1.0, minf(available_width / source_extent.x, available_height / source_extent.y))
    var map_size: Vector2 = source_extent * scale
    map.position = Vector2(maxf(0.0, (view.size.x - map_size.x) * 0.5), map_top)
    map.size = map_size
    for node: Node in view.get_children():
        if node == map or not node.has_meta("source_hotspot"):
            continue
        var hotspot: Control = node as Control
        if hotspot == null:
            continue
        var source_position: Vector2 = hotspot.get_meta("source_position", Vector2.ZERO) as Vector2
        var source_size: Vector2 = hotspot.get_meta("source_extent", Vector2.ZERO) as Vector2
        hotspot.position = map.position + source_position * scale
        hotspot.size = source_size * scale
    if has_list:
        var list: ScrollContainer = view.get_node_or_null("AllLocations") as ScrollContainer
        if list != null:
            list.position = Vector2(0.0, map.position.y + map.size.y + list_gap)
            list.size = Vector2(view.size.x, maxf(1.0, view.size.y - list.position.y - footer_gap))

func show_world() -> void:
    current_view = "world"
    world_map_view.visible = true
    for region in REGIONS:
        var panel: Control = _directory_view_node("Region", region["region_id"])
        if panel != null:
            panel.visible = false
    for area in AREAS:
        var area_panel: Control = _directory_view_node("Area", area["location_id"])
        if area_panel != null:
            area_panel.visible = false
    tab_region.disabled = active_region_id.is_empty()
    tab_area.disabled = selected_location_id < 0
    status_label.text = "Offline directory ready. Select a region or location."

func show_region(region_id: String) -> bool:
    var known := false
    for region in REGIONS:
        if str(region["region_id"]) == region_id:
            known = true
            break
    if not known:
        status_label.text = "Unknown directory region: " + region_id
        return false
    current_view = region_id
    active_region_id = region_id
    world_map_view.visible = false
    for area in AREAS:
        var area_panel: Control = _directory_view_node("Area", area["location_id"])
        if area_panel != null:
            area_panel.visible = false
    for region in REGIONS:
        var panel: Control = _directory_view_node("Region", region["region_id"])
        if panel != null:
            panel.visible = str(region["region_id"]) == region_id
    status_label.text = "Viewing " + region_id + " region (offline)."
    tab_region.disabled = false
    tab_area.disabled = selected_location_id < 0
    return true

func show_area(location_id: int) -> bool:
    var known: bool = false
    for area in AREAS:
        if int(area["location_id"]) == location_id:
            known = true
            break
    if not known:
        status_label.text = "Unknown directory location: " + str(location_id)
        return false
    selected_location_id = location_id
    for area in AREAS:
        if int(area["location_id"]) == location_id:
            var dependencies: Array = area["region_ids"]
            for dependency_index in range(dependencies.size() - 1, -1, -1):
                for region in REGIONS:
                    if str(region["region_id"]) == str(dependencies[dependency_index]) or str(region["directory_ui"]) == str(dependencies[dependency_index]):
                        active_region_id = str(region["region_id"])
                        break
                if not active_region_id.is_empty():
                    break
            tab_area.text = str(area["tab_label"])
            break
    world_map_view.visible = false
    for region in REGIONS:
        var region_panel: Control = _directory_view_node("Region", region["region_id"])
        if region_panel != null:
            region_panel.visible = false
    for area in AREAS:
        var area_panel: Control = _directory_view_node("Area", area["location_id"])
        if area_panel != null:
            area_panel.visible = int(area["location_id"]) == location_id
        if int(area["location_id"]) == location_id:
            tab_area.text = str(area["tab_label"])
    current_view = "area"
    tab_region.disabled = false
    tab_area.disabled = false
    status_label.text = "Viewing recovered area offline. Instance information unavailable."
    return true

func show_selected_area() -> bool:
    if selected_location_id < 0:
        status_label.text = "No registered area is selected."
        return false
    return show_area(selected_location_id)

func show_active_region() -> bool:
    if not active_region_id.is_empty():
        return show_region(active_region_id)
    for area in AREAS:
        if int(area["location_id"]) == selected_location_id:
            var dependencies: Array = area["region_ids"]
            if not dependencies.is_empty():
                for dependency_index in range(dependencies.size() - 1, -1, -1):
                    for region in REGIONS:
                        if str(region["region_id"]) == str(dependencies[dependency_index]) or str(region["directory_ui"]) == str(dependencies[dependency_index]):
                            return show_region(str(region["region_id"]))
    tab_region.disabled = true
    status_label.text = "No registered region is selected."
    return false

func _select_area_destination(button: BaseButton) -> void:
    var location_id: int = int(button.get_meta("location_id"))
    var location_name: String = str(button.get_meta("location_name"))
    var link_type: String = str(button.get_meta("link_type"))
    var source_target: String = str(button.get_meta("source_target"))
    if link_type == "POI":
        area_destination_selected.emit(location_id, location_name, link_type, source_target)
        status_label.text = "Offline: destination recorded; instance resolution unavailable."
        return
    if link_type == "FULL_URL":
        var destination_id: int = _registered_location_for_url(source_target)
        if destination_id >= 0:
            show_area(destination_id)
            request_travel(destination_id, source_target)
        else:
            status_label.text = "Offline: source destination is not a registered local area."
        return
    status_label.text = "Unsupported source link type preserved: " + link_type

func _registered_location_for_url(source_target: String) -> int:
    var regex: RegEx = RegEx.new()
    regex.compile("(?i)^ONVERSE://location/([^/]+)(?:/|$)")
    var match: RegExMatch = regex.search(source_target)
    if match == null:
        return -1
    var slug: String = match.get_string(1).to_lower()
    for location in LOCATIONS:
        if str(location["location_name"]).to_lower() == slug:
            return int(location["location_id"])
    return -1

func request_travel(location_id: int, source_url: String = "") -> bool:
    for location in LOCATIONS:
        if int(location["location_id"]) == location_id:
            var location_name: String = str(location["location_name"])
            var onverse_url: String = source_url if not source_url.is_empty() else "ONVERSE://location/" + location_name
            var url_provenance: String = "source" if not source_url.is_empty() else "derived"
            last_travel_request = {{"location_id": location_id, "location_name": location_name, "onverse_url": onverse_url, "url_provenance": url_provenance}}
            status_label.text = "Offline: travel unavailable for " + location_name + " (" + url_provenance + " URL: " + onverse_url + ")."
            travel_requested.emit(location_id, location_name, onverse_url)
            return true
    status_label.text = "Unknown directory location: " + str(location_id)
    return false
"""


def _validate_directory_artifacts(scene_text, script_text, manifest):
    """Fail closed when generated script paths do not exist in the scene.

    Generated directory code uses a small set of literal on-ready paths and
    derives Region_/Area_ paths from manifest records. Keeping this check next
    to serialization prevents a valid source conversion from publishing a
    scene that can only fail later at runtime with node-path warnings.
    """
    nodes = set()
    for line in scene_text.splitlines():
        match = re.match(r'^\[node name="([^"]+)" type="[^"]+"(?: parent="([^"]*)")?\]$', line)
        if not match:
            continue
        name, parent = match.groups()
        parent = "" if parent in (None, ".") else parent
        nodes.add(name if not parent else f"{parent}/{name}")
    required = {"TravelDirectory", "Status", "WorldMapView", "WorldMapView/WorldMap", "WorldMapView/AllLocations", "WorldMapView/AllLocations/Items", "Tab_World", "Tab_Region", "Tab_Area", "Close"}
    missing = sorted(required - nodes)
    if missing:
        raise DirectoryBundleError("Generated directory missing literal node paths: " + ", ".join(missing))
    for literal in ("$Status", "$WorldMapView", "$Tab_Region", "$Tab_Area", "$Tab_World"):
        if literal not in script_text:
            raise DirectoryBundleError("Generated directory lost literal node path: " + literal)
    missing_regions = sorted(f"Region_{item['region_id']}" for item in manifest["regions"] if f"Region_{item['region_id']}" not in nodes)
    area_ids = []
    for item in manifest.get("areas", []):
        location = item.get("location", item)
        if isinstance(location, dict) and "location_id" in location:
            area_ids.append(location["location_id"])
    missing_areas = sorted(f"Area_{location_id}" for location_id in area_ids if f"Area_{location_id}" not in nodes)
    if missing_regions or missing_areas:
        raise DirectoryBundleError("Generated directory missing dynamic node paths: " + ", ".join(missing_regions + missing_areas))


def run_directory_bundle(source_dir, output_dir=None, base_project_dir=None, *, include_areas=False):
    """Generate deterministic offline SLI-003 directory artifacts fail-closed."""
    source_root = Path(source_dir).resolve()
    output_root = Path(output_dir).resolve() if output_dir else Path(__file__).resolve().parent.parent
    bundle_root = output_root / "generated" / "travel_directory"
    source_tree = _directory_source_root(source_root).resolve()
    cs_path = source_root / "directoryGUI.cs"
    diagnostics = []
    empty = {"regions": 0, "locations": 0, "areas": 0, "area_gui_files": 0, "assets": 0, "gui_files": 0, "source_assignments": 0}

    def failure(code, rule, path, line, message):
        diagnostics.append(_directory_diag(code, rule, path, line, message))
        return {"ok": False, "bundle_dir": str(bundle_root), "manifest_path": str(bundle_root / "directory_manifest.json"),
                "scene_path": str(bundle_root / "travel_directory.tscn"), "script_path": str(bundle_root / "travel_directory.gd"),
                "accounting": empty, "regions": [], "locations": [], "assets": [], "gui_sources": [], "diagnostics": diagnostics}

    try:
        if not source_root.is_dir():
            return failure("DIR-000", "missing_source_directory", source_root, 0, "Directory source directory does not exist")
        if not cs_path.is_file():
            return failure("DIR-000", "missing_registration_source", cs_path, 0, "directoryGUI.cs does not exist")
        try:
            bundle_root.relative_to(source_tree)
            return failure("DIR-016", "destination_inside_source_tree", bundle_root, 0, "Refusing to write generated output inside recovered source tree")
        except ValueError:
            pass
        regions, locations = _extract_directory_registrations(cs_path, source_root)
    except (DirectoryBundleError, OSError, UnicodeError) as exc:
        line_match = re.search(r"line (\d+)", str(exc))
        return failure("DIR-017", "registration_extraction_error", cs_path, int(line_match.group(1)) if line_match else 0, str(exc))

    diagnostics.extend(_validate_directory_registrations(regions, locations))
    registrations = _directory_registration_graph(cs_path)
    exec_files = {record["file"] for record in registrations}
    gui_paths = [source_root / "Directory_World.gui"] + [source_root / f"{region['directory_ui']}.gui" for region in regions]
    parsed, gui_sources = {}, []
    for gui_path in gui_paths:
        if not gui_path.is_file():
            diagnostics.append(_directory_diag("DIR-005", "missing_gui_source", gui_path.name, 0, f"Required GUI source is missing: {gui_path.name}"))
            continue
        try:
            text, declarations, gui_diags = _parse_directory_gui(gui_path)
        except (OSError, UnicodeError) as exc:
            diagnostics.append(_directory_diag("DIR-006", "gui_read_error", gui_path.name, 0, str(exc)))
            continue
        diagnostics.extend(gui_diags)
        if any(item.get("severity") == "error" for item in gui_diags):
            continue
        parsed[gui_path.name] = (text, declarations)
        lines = text.splitlines()
        callback_match = re.search(r"(?m)^\s*function\b", text)
        object_end_line = text[:callback_match.start()].count("\n") if callback_match else len(lines)
        gui_sources.append({
            "file": _source_relative(gui_path, source_tree),
            "source_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "source_span": {"file": _source_relative(gui_path, source_tree), "start_line": 1, "start_col": 1, "end_line": len(lines), "end_col": len(lines[-1]) + 1 if lines else 1},
            "declarations": declarations,
            "source_assignments": sum(_count_gui_assignments(obj) for obj in declarations),
            "callback_tail": {"excluded": bool(callback_match), "start_line": object_end_line + 1 if callback_match else None, "disposition": "excluded_inert_not_parsed_or_executed" if callback_match else "none"},
            "diagnostic_count": len(gui_diags),
        })
        if not declarations:
            diagnostics.append(_directory_diag("DIR-007", "empty_gui", gui_path.name, 0, f"Required GUI source has no declarations: {gui_path.name}"))

    # Resolve each registered Area identity through the literal exec graph.
    # Filenames are used only as graph entries; the declaration identity is authoritative.
    areas, area_gui_sources, area_asset_specs = [], [], []
    assets, asset_specs = [], []
    asset_root = source_tree / "data/live_assets"
    for gui_name in sorted(exec_files) if include_areas else []:
        gui_path = source_root / gui_name
        if gui_name in parsed:
            continue
        if not gui_path.is_file():
            diagnostics.append(_directory_diag("DIR-029", "missing_exec_gui", gui_name, 0, f"Literal exec target is missing: {gui_name}"))
            continue
        try:
            text, declarations, gui_diags = _parse_directory_gui(gui_path)
        except (OSError, UnicodeError) as exc:
            diagnostics.append(_directory_diag("DIR-030", "exec_gui_read_error", gui_name, 0, str(exc)))
            continue
        diagnostics.extend(gui_diags)
        if any(item.get("severity") == "error" for item in gui_diags):
            continue
        parsed[gui_name] = (text, declarations)
        for declaration in declarations:
            def normalize_area_spans(node):
                if node.get("source_span"):
                    node["source_span"]["file"] = _source_relative(gui_path, source_tree)
                for child in node.get("children", []): normalize_area_spans(child)
            normalize_area_spans(declaration)
        area_gui_sources.append({"file": _source_relative(gui_path, source_tree), "source_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "source_text": text, "declarations": declarations, "source_span": {"file": _source_relative(gui_path, source_tree), "start_line": 1, "start_col": 1, "end_line": len(text.splitlines()), "end_col": len(text.splitlines()[-1]) + 1 if text.splitlines() else 1}})
    for location in locations if include_areas else []:
        candidates = [name for name in exec_files if name in parsed]
        resolved = []
        for gui_name in candidates:
            try:
                declaration = _directory_find_identity(parsed[gui_name][1], location["directory_ui"])
            except DirectoryBundleError as exc:
                if "found 0" in str(exc):
                    continue
                diagnostics.append(_directory_diag("DIR-023", "ambiguous_area_identity", gui_name, 0, str(exc)))
                continue
            resolved.append((gui_name, declaration))
        if len(resolved) != 1:
            diagnostics.append(_directory_diag("DIR-024", "area_identity_resolution", location["source_file"], location["source_line"], f"Expected one executed GUI declaration for {location['directory_ui']}, found {len(resolved)}"))
            continue
        gui_name, _declaration = resolved[0]
        try:
            area = _area_gui_record(gui_name, location["directory_ui"], parsed[gui_name][1], source_tree, locations, regions)
        except DirectoryBundleError as exc:
            line_match = re.search(r"line (\d+)", str(exc))
            diagnostics.append(_directory_diag("DIR-025", "invalid_area_source", gui_name, int(line_match.group(1)) if line_match else 0, str(exc)))
            continue
        map_path = asset_root / "engine/location_map" / area["map_file"]
        if not map_path.is_file():
            diagnostics.append(_directory_diag("DIR-026", "missing_area_map", gui_name, area["map_source_span"]["start_line"], f"Required Area map is missing: {area['map_file']}"))
            continue
        area["map_asset_id"] = f"area_map_{location['location_id']}"
        area["location"] = location
        assets.append({"asset_id": area["map_asset_id"], "source_file": _source_relative(map_path, source_tree), "source_sha256": _sha256_file(map_path), "source_size_bytes": map_path.stat().st_size, "source_dimensions": _image_dimensions(map_path), "generated_file": f"area_{location['location_id']}_{map_path.name}", "source_gui": gui_name})
        asset_specs.append((area["map_asset_id"], map_path))
        for poi in area["poi_controls"]:
            poi["asset_ids"] = {}
            if not poi["bitmap_base"]:
                continue
            bitmap_relative = poi["bitmap_base"].replace("~/data/live_assets/", "", 1)
            base = asset_root / bitmap_relative
            for state, suffix in (("normal", ".png"), ("hover", "_h.png"), ("pressed", "_i.png"), ("disabled", "_d.png")):
                candidate = base if state == "normal" and base.suffix.lower() == ".png" else Path(str(base) + suffix)
                if candidate.is_file():
                    source_identity = hashlib.sha256((_source_relative(candidate, source_tree) + "\0" + state).encode("utf-8")).hexdigest()[:16]
                    asset_id = f"area_icon_{source_identity}"
                    poi["asset_ids"][state] = asset_id
                    generated_file = f"area_icon_{source_identity}.png"
                    existing_asset = next((item for item in assets if item["asset_id"] == asset_id), None)
                    if existing_asset and (existing_asset["generated_file"] != generated_file or existing_asset["source_sha256"] != _sha256_file(candidate)):
                        diagnostics.append(_directory_diag("DIR-033", "area_asset_identity_collision", gui_name, poi["source_span"]["start_line"], f"Asset identity collision for {candidate.name} ({state})"))
                    elif not existing_asset:
                        assets.append({"asset_id": asset_id, "source_file": _source_relative(candidate, source_tree), "source_sha256": _sha256_file(candidate), "source_size_bytes": candidate.stat().st_size, "generated_file": generated_file, "source_gui": gui_name})
                        asset_specs.append((asset_id, candidate))
            if "normal" not in poi["asset_ids"]:
                diagnostics.append(_directory_diag("DIR-027", "missing_icon_states", gui_name, poi["source_span"]["start_line"], f"No source PNG states found for bitmap {poi['bitmap_base']}"))
        areas.append(area)
    if include_areas and len(areas) != len(locations):
        diagnostics.append(_directory_diag("DIR-028", "area_accounting", "directoryGUI.cs", 0, f"Expected {len(locations)} resolved Areas, found {len(areas)}"))
    for area in areas:
        area["source_span"]["file"] = _source_relative(source_root / area["gui_file"], source_tree)
        area["map_source_span"]["file"] = _source_relative(source_root / area["gui_file"], source_tree)
        for nested in [area.get("description")] + area["poi_controls"] + area["offline_controls"]:
            if nested and nested.get("source_span"):
                nested["source_span"]["file"] = _source_relative(source_root / area["gui_file"], source_tree)

    directory_gui_path = source_root / "directoryGUI.gui"
    directory_gui_ir = None
    if directory_gui_path.is_file():
        try:
            shell_text, shell_declarations, shell_diags = _parse_directory_gui(directory_gui_path)
            diagnostics.extend(shell_diags)
            shell_lines = shell_text.splitlines()
            directory_gui_ir = {
                "file": _source_relative(directory_gui_path, source_tree),
                "source_sha256": hashlib.sha256(shell_text.encode("utf-8")).hexdigest(),
                "source_span": {"file": _source_relative(directory_gui_path, source_tree), "start_line": 1, "start_col": 1, "end_line": len(shell_lines), "end_col": len(shell_lines[-1]) + 1 if shell_lines else 1},
                "declarations": shell_declarations,
                "source_assignments": sum(_count_gui_assignments(obj) for obj in shell_declarations),
                "callback_tail": {"excluded": False, "disposition": "none"},
            }
        except (OSError, UnicodeError) as exc:
            diagnostics.append(_directory_diag("DIR-014", "directory_gui_read_error", directory_gui_path.name, 0, str(exc)))
    else:
        diagnostics.append(_directory_diag("DIR-014", "missing_directory_gui", directory_gui_path.name, 0, "Required directoryGUI.gui provenance source is missing"))

    location_map_root = source_tree / "data/live_assets/engine/location_map"
    if not location_map_root.is_dir():
        location_map_root = source_root / "location_map"
    source_controls = []
    for gui_name in ["Directory_World.gui"] + [f"{region['directory_ui']}.gui" for region in regions]:
        if gui_name not in parsed:
            continue
        bitmap_record = _find_gui_property(parsed[gui_name][1], "bitmap")
        if not bitmap_record:
            diagnostics.append(_directory_diag("DIR-008", "missing_map_reference", gui_name, 0, "GUI has no map bitmap reference"))
            continue
        try:
            source_controls.extend(_directory_controls(gui_name, parsed[gui_name][1], locations, regions, Path(bitmap_record["decoded_value"]).name))
        except DirectoryBundleError as exc:
            line_match = re.search(r"line (\d+)", str(exc))
            diagnostics.append(_directory_diag("DIR-031", "invalid_directory_geometry", gui_name, int(line_match.group(1)) if line_match else 0, str(exc)))

    legacy_assets, legacy_asset_specs = [], []
    for gui_name, asset_id in [("Directory_World.gui", "world_map")] + [(f"{region['directory_ui']}.gui", f"region_{region['region_id']}") for region in regions]:
        record = _find_gui_property(parsed.get(gui_name, ("", []))[1], "bitmap")
        if not record:
            continue
        asset_path = location_map_root / Path(record["decoded_value"]).name
        if not asset_path.is_file():
            diagnostics.append(_directory_diag("DIR-009", "missing_map_asset", asset_path.name, record["line"], f"Required map asset is missing: {asset_path.name}"))
            continue
        legacy_assets.append({"asset_id": asset_id, "source_file": _source_relative(asset_path, source_tree), "source_sha256": _sha256_file(asset_path), "source_size_bytes": asset_path.stat().st_size, "source_dimensions": _image_dimensions(asset_path), "generated_file": asset_path.name, "source_gui": gui_name})
        legacy_asset_specs.append((asset_id, asset_path))
    legacy_asset_ids = {item["asset_id"] for item in legacy_assets}
    for region in regions:
        region["asset_id"] = f"region_{region['region_id']}"
        if region["asset_id"] not in legacy_asset_ids:
            diagnostics.append(_directory_diag("DIR-010", "region_asset_accounting", region["source_file"], region["source_line"], f"No copied map asset for region {region['region_id']}"))
    if len(regions) != 10:
        diagnostics.append(_directory_diag("DIR-011", "region_accounting", "directoryGUI.cs", 0, f"Expected 10 regions, extracted {len(regions)}"))
    if len(locations) != 43:
        diagnostics.append(_directory_diag("DIR-012", "location_accounting", "directoryGUI.cs", 0, f"Expected 43 locations, extracted {len(locations)}"))
    if len(gui_sources) != 11:
        diagnostics.append(_directory_diag("DIR-013", "gui_accounting", source_root.name, 0, f"Expected 11 GUI sources, parsed {len(gui_sources)}"))
    assets = legacy_assets + assets
    asset_specs = legacy_asset_specs + asset_specs

    for source_record in gui_sources:
        gui_path = source_root / Path(source_record["file"]).name
        for declaration in source_record["declarations"]:
            def normalize_span(node):
                span = node.get("source_span")
                if span:
                    span["file"] = _source_relative(gui_path, source_tree)
                for child in node.get("children", []):
                    normalize_span(child)
            normalize_span(declaration)
    for control in source_controls:
        control["source_span"]["file"] = _source_relative(source_root / control["gui_file"], source_tree)
    if directory_gui_ir:
        for declaration in directory_gui_ir["declarations"]:
            def normalize_shell_span(node):
                span = node.get("source_span")
                if span:
                    span["file"] = _source_relative(directory_gui_path, source_tree)
                for child in node.get("children", []): normalize_shell_span(child)
            normalize_shell_span(declaration)

    manifest = {
        "schema": "sli-004-area-directory-v1",
        "source": {"directory": _source_relative(source_root, source_tree), "directoryGUI": _source_relative(cs_path, source_tree), "source_sha256": _sha256_file(cs_path), "exec_graph": registrations, "directory_gui": directory_gui_ir},
        "accounting": {"regions": len(regions), "locations": len(locations), "areas": len(areas), "area_gui_files": len(area_gui_sources), "assets": len(assets), "gui_files": len(gui_sources), "source_assignments": sum(item["source_assignments"] for item in gui_sources)},
        "gui_sources": gui_sources, "area_gui_sources": area_gui_sources, "source_controls": source_controls, "regions": regions, "locations": locations, "areas": areas, "assets": assets, "diagnostics": diagnostics,
        "url_provenance": {"source_hotspot": "exact source onverseURL retained", "list_selection": "derived ONVERSE://location/<location_name> when no source hotspot URL"},
    }
    has_errors = any(item["severity"] == "error" for item in diagnostics)
    result = {"ok": not has_errors, "bundle_dir": str(bundle_root), "manifest_path": str(bundle_root / "directory_manifest.json"), "scene_path": str(bundle_root / "travel_directory.tscn"), "script_path": str(bundle_root / "travel_directory.gd"), "accounting": manifest["accounting"], "regions": regions, "locations": locations, "assets": assets, "gui_sources": gui_sources, "diagnostics": diagnostics}
    if has_errors:
        return result
    # Stage the complete artifact set beside the destination, then replace only
    # after all source validation and serialization have succeeded.
    bundle_root.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".travel_directory_stage_", dir=str(bundle_root.parent)))
    backup = None
    try:
        asset_dest = stage / "assets"
        asset_dest.mkdir()
        by_id = {asset["asset_id"]: asset for asset in assets}
        destinations = {}
        for asset_id, asset_path in asset_specs:
            destination_name = by_id[asset_id]["generated_file"]
            previous_source = destinations.get(destination_name)
            source_identity = str(asset_path.resolve())
            if previous_source is not None and previous_source != source_identity:
                raise DirectoryBundleError(f"Generated asset destination collision: {destination_name}")
            destinations[destination_name] = source_identity
            destination_path = asset_dest / destination_name
            if not destination_path.exists():
                shutil.copyfile(asset_path, destination_path)
            copied_hash = _sha256_file(destination_path)
            if copied_hash != by_id[asset_id]["source_sha256"]:
                raise DirectoryBundleError(f"Copied asset hash mismatch for {by_id[asset_id]['source_file']}")
        script_text = _directory_script_text(manifest)
        scene_text = _directory_scene_text(manifest)
        _validate_directory_artifacts(scene_text, script_text, manifest)
        (stage / "directory_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (stage / "travel_directory.gd").write_text(script_text, encoding="utf-8")
        (stage / "travel_directory.tscn").write_text(scene_text, encoding="utf-8")
        if bundle_root.exists():
            backup = Path(tempfile.mkdtemp(prefix=".travel_directory_previous_", dir=str(bundle_root.parent)))
            backup.rmdir()
            bundle_root.rename(backup)
        try:
            stage.rename(bundle_root)
        except Exception:
            if backup is not None and backup.exists() and not bundle_root.exists():
                backup.rename(bundle_root)
                backup = None
            raise
        if backup is not None and backup.exists():
            shutil.rmtree(backup)
            backup = None
    except Exception as exc:
        if stage.exists(): shutil.rmtree(stage)
        return failure("DIR-034", "publication_failed", bundle_root, 0, str(exc))
    return result


def run_pipeline(input_gui_path, output_dir=None, base_project_dir=None):
    input_path = Path(input_gui_path)
    if not input_path.exists():
        raise FileNotFoundError(f"Source file not found: {input_gui_path}")

    try:
        ws_root = Path(__file__).resolve().parent.parent.parent
        norm_source_file = str(input_path.resolve().relative_to(ws_root))
    except Exception:
        norm_source_file = str(input_path)

    with open(input_path, "r", encoding="utf-8", errors="ignore") as f:
        text = f.read()

    lexer = TorqueLexer(text, file_path=norm_source_file)
    parser = TorqueGuiParser(lexer.tokens, file_path=norm_source_file)
    declarations = parser.parse_file()

    if output_dir:
        out_root = Path(output_dir)
    else:
        out_root = Path(__file__).resolve().parent.parent / "generated"

    scenes_dir = out_root / "scenes"
    ir_dir = out_root / "ir"
    scenes_dir.mkdir(parents=True, exist_ok=True)
    ir_dir.mkdir(parents=True, exist_ok=True)

    base_name = input_path.stem

    profiles = [d for d in declarations if d.get("is_profile")]
    gui_roots = [d for d in declarations if not d.get("is_profile")]

    def count_assignments_tree(obj):
        c = len(obj.get("assignments", []))
        for ch in obj.get("children", []):
            c += count_assignments_tree(ch)
        return c
    total_assignments_in_file = sum(count_assignments_tree(d) for d in declarations)

    source_md5 = hashlib.md5(text.encode("utf-8")).hexdigest()
    ir_data = {
        "source_file": norm_source_file,
        "source_file_md5": source_md5,
        "token_count": len(lexer.tokens),
        "total_declarations": len(declarations),
        "profile_count": len(profiles),
        "gui_root_count": len(gui_roots),
        "total_source_assignments": total_assignments_in_file,
        "profiles": profiles,
        "gui_roots": gui_roots,
        "diagnostics": lexer.diagnostics + parser.diagnostics
    }
    ir_file = ir_dir / f"{base_name}.ir.json"
    with open(ir_file, "w", encoding="utf-8") as f:
        json.dump(ir_data, f, indent=2)

    generated_scenes = []
    total_ledger = {
        "implemented": 0,
        "structural": 0,
        "metadata": 0,
        "retained_unimplemented": 0,
        "unsupported": 0,
        "unclassified": 0,
        "entries": []
    }
    all_diagnostics = list(lexer.diagnostics) + list(parser.diagnostics)

    # Reuse the corpus profile compiler/context for files in a recovered source
    # tree. Missing atlases remain unresolved and generator profile gates stay
    # blocking; this API never substitutes guessed style resources.
    profile_themes = {}
    profile_data = {}
    bitmap_resolver = None
    profile_source_root = next((parent for parent in (input_path.parent, *input_path.parents)
                                if (parent / "client/ui/defaultProfiles.cs").is_file()), None)
    if profile_source_root is not None:
        from ui_conversion import _compile_profiles

        asset_root = profile_source_root / "data/live_assets"
        configured_asset_root = os.environ.get("ONVERSE_ASSET_SOURCE_ROOT")
        if configured_asset_root:
            asset_root = Path(configured_asset_root).expanduser().resolve()
        if asset_root.is_dir():
            bitmap_resolver = TorqueBitmapResolver(asset_root, out_root / "assets", "res://converted/assets")
        profile_themes, compiled_profiles, profile_diagnostics = _compile_profiles(
            profile_source_root, out_root, "res://converted", bitmap_resolver
        )
        all_diagnostics.extend(profile_diagnostics)
        profile_data = {record["name"]: record for record in compiled_profiles}

        # Legacy GUI files can carry screen-local declarations. Resolve them
        # over the compiler's shared profile records for the existing renderer.
        local_profiles = {record.get("name"): record for record in profiles if record.get("name")}
        resolving = set()

        def add_local_profile(name):
            if name in profile_data or name not in local_profiles:
                return profile_data.get(name)
            if name in resolving:
                raise ValueError(f"cyclic screen-local profile inheritance: {name}")
            resolving.add(name)
            declaration = local_profiles[name]
            base_name = declaration.get("base_profile") or ""
            base = add_local_profile(base_name) if base_name in local_profiles else profile_data.get(base_name, {})
            values = dict(base.get("effective_properties", {}))
            values.update({key.lower(): value.get("decoded_value", "") for key, value in declaration.get("effective_properties", {}).items()})
            record = {**base, "name": name, "base_profile": base_name, "effective_properties": values,
                      "atlas": base.get("atlas", {}), "bitmap_error": base.get("bitmap_error", "")}
            profile_data[name] = record
            resolving.remove(name)
            return record

        for local_name in local_profiles:
            add_local_profile(local_name)

    # The legacy single-file API retains its original ledger vocabulary. The
    # corpus converter and generator keep the richer semantic taxonomy; this
    # explicit adapter preserves every assignment without hiding blockers.
    legacy_category = {
        "handled": "implemented",
        "behavioral": "retained_unimplemented",
        "disabled_unavailable": "unsupported",
        "implemented": "implemented",
        "structural": "structural",
        "metadata": "metadata",
        "cosmetic_ignored": "metadata",
        "retained_unimplemented": "retained_unimplemented",
        "unsupported": "unsupported",
        "unclassified": "unclassified",
    }
    legacy_structural_properties = {"position", "extent"}

    def legacy_property_category(category, property_name):
        """Keep the old API's geometry bucket without changing generator taxonomy."""
        if property_name.split("[")[0].lower() in legacy_structural_properties and category in {"handled", "implemented"}:
            return "structural"
        return legacy_category.get(category)

    # Classify profile assignments strictly (EH-C02)
    for prof in profiles:
        for record in prof.get("assignments", []):
            p_key = record["property"]
            cat = classify_property(p_key)
            if p_key.lower() in {"fontcolor", "fontcolorhl", "fontcolorna", "fontcolors", "fontsize", "fonttype", "cursorcolor", "opaque", "fillcolor", "fillcolors", "border", "bordercolor", "borderthickness"}:
                cat = "handled"
            legacy_cat = legacy_property_category(cat, p_key)
            if legacy_cat is None:
                raise ValueError(f"No legacy property-ledger mapping for taxonomy category {cat!r}")
            cat = legacy_cat
            total_ledger[cat] += 1
            total_ledger["entries"].append({
                "property": p_key,
                "raw_lexeme": record["raw_lexeme"],
                "decoded_value": record["decoded_value"],
                "category": cat,
                "control": prof["name"] or "Profile",
                "class": prof["class"],
                "line": record["line"],
                "col": record["col"],
                "order": record["order"]
            })
            if cat == "unclassified":
                all_diagnostics.append({
                    "code": "SEM-003",
                    "severity": "error",
                    "rule": "unclassified_property",
                    "file": prof["source_span"]["file"],
                    "line": record["line"],
                    "col": record["col"],
                    "message": f"Profile property '{p_key}' is unclassified in semantic taxonomy",
                    "disposition": "loss_detected"
                })
            elif cat == "unsupported":
                all_diagnostics.append({
                    "code": "SEM-002",
                    "severity": "warning",
                    "rule": "unsupported_torque_feature",
                    "file": prof["source_span"]["file"],
                    "line": record["line"],
                    "col": record["col"],
                    "message": f"Profile property '{p_key}' has no Godot equivalent; retained in IR only",
                    "disposition": "retained_unimplemented"
                })
            elif cat == "retained_unimplemented":
                all_diagnostics.append({
                    "code": "SEM-004",
                    "severity": "error",
                    "rule": "retained_unimplemented_property",
                    "file": prof["source_span"]["file"],
                    "line": record["line"],
                    "col": record["col"],
                    "message": f"Profile property '{p_key}' is retained in IR but not converted to Godot scene properties",
                    "disposition": "retained_unimplemented"
                })

    # Collision detection across emitted scene filenames (EH-C03)
    used_scene_names = set()
    pending_scenes = []

    for idx, root_obj in enumerate(gui_roots):
        root_name = root_obj.get("name") or f"Root_{idx + 1}"
        if len(gui_roots) > 1:
            scene_name = f"{base_name}_{root_name}.tscn"
        else:
            scene_name = f"{base_name}.tscn"

        if scene_name in used_scene_names:
            all_diagnostics.append({
                "code": "CLI-001",
                "severity": "error",
                "rule": "scene_name_collision",
                "file": str(input_path),
                "line": root_obj["source_span"]["start_line"],
                "col": 0,
                "message": f"Duplicate scene destination name collision: '{scene_name}'",
                "disposition": "collision_detected"
            })
            disambig_name = f"{base_name}_{root_name}_{idx + 1}.tscn"
            scene_name = disambig_name
        used_scene_names.add(scene_name)

        scene_path = scenes_dir / scene_name
        generator = GodotSceneGenerator(
            root_obj,
            base_project_dir=base_project_dir,
            bitmap_resolver=bitmap_resolver,
            profile_themes=profile_themes,
            profile_data=profile_data,
        )
        tscn_text = generator.generate()

        pending_scenes.append((scene_name, scene_path, tscn_text, root_name, len(generator.nodes)))

        for key in generator.ledger:
            if key != "entries" and key not in legacy_category:
                raise ValueError(f"No legacy property-ledger mapping for generator category {key!r}")
            # Category totals are rebuilt from entries below so geometry can
            # retain its legacy structural bucket independently of taxonomy.
        for entry in generator.ledger["entries"]:
            legacy_entry = dict(entry)
            mapped = legacy_property_category(legacy_entry["category"], legacy_entry["property"])
            if mapped is None:
                raise ValueError(f"No legacy property-ledger mapping for generator entry category {legacy_entry['category']!r}")
            legacy_entry["category"] = mapped
            total_ledger[mapped] += 1
            total_ledger["entries"].append(legacy_entry)
        all_diagnostics.extend(generator.diagnostics)

    has_errors = any(d["severity"] == "error" for d in all_diagnostics)
    if not has_errors:
        for sc_name, sc_path, sc_text, r_name, obj_count in pending_scenes:
            with open(sc_path, "w", encoding="utf-8") as f:
                f.write(sc_text)
            md5 = hashlib.md5(sc_text.encode("utf-8")).hexdigest()
            generated_scenes.append({
                "scene_name": sc_name,
                "scene_path": str(sc_path),
                "md5": md5,
                "root_name": r_name,
                "object_count": obj_count
            })

    return {
        "ok": not has_errors,
        "input_file": norm_source_file,
        "source_md5": source_md5,
        "total_source_assignments": total_assignments_in_file,
        "declarations_count": len(declarations),
        "profiles_count": len(profiles),
        "gui_roots_count": len(gui_roots),
        "generated_scenes": generated_scenes,
        "ir_file": str(ir_file),
        "property_ledger": total_ledger,
        "diagnostics": all_diagnostics
    }

def _run_corpus_cli():
    from converters.ui.ui_conversion import main as ui_conversion_main
    sys.argv = [sys.argv[0], *sys.argv[2:]]
    return ui_conversion_main()


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--corpus":
        sys.exit(_run_corpus_cli())
    if len(sys.argv) >= 2 and sys.argv[1] == "--travel-directory":
        with_areas = "--with-areas" in sys.argv[3:]
        args = [value for value in sys.argv[2:] if value != "--with-areas"]
        if len(args) < 1 or len(args) > 2:
            print("Usage: gui_converter_pilot.py --travel-directory <directory_source> [output_dir] [--with-areas]")
            sys.exit(2)
        output_root = args[1] if len(args) > 1 else None
        result = run_directory_bundle(args[0], output_dir=output_root, include_areas=with_areas)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        sys.exit(0 if result["ok"] else 1)
    if len(sys.argv) < 2:
        print("Usage: gui_converter_pilot.py <input.gui> [output_dir]")
        print("       gui_converter_pilot.py --corpus <source_root> [output_dir]")
        print("       gui_converter_pilot.py --travel-directory <directory_source> [output_dir] [--with-areas]")
        sys.exit(2)
    out_dir = sys.argv[2] if len(sys.argv) > 2 else None
    res = run_pipeline(sys.argv[1], output_dir=out_dir)
    print(json.dumps(res, indent=2))
    # Fail closed with nonzero exit code on error diagnostics (EH-C03)
    if not res["ok"]:
        sys.exit(1)
    sys.exit(0)
