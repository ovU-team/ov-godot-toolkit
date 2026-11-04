#include "strict_json.hpp"

#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/variant.hpp>

#include <cstdint>
#include <limits>

namespace godot {
namespace {

bool valid_utf8(const PackedByteArray &bytes) {
    int64_t cursor = 0;
    const int64_t size = bytes.size();
    while (cursor < size) {
        const uint8_t lead = bytes[cursor];
        if (lead < 0x80) { ++cursor; continue; }
        int count = 0;
        uint8_t low = 0x80, high = 0xbf;
        if (lead >= 0xc2 && lead <= 0xdf) count = 1;
        else if (lead >= 0xe0 && lead <= 0xef) {
            count = 2;
            if (lead == 0xe0) low = 0xa0;
            if (lead == 0xed) high = 0x9f;
        } else if (lead >= 0xf0 && lead <= 0xf4) {
            count = 3;
            if (lead == 0xf0) low = 0x90;
            if (lead == 0xf4) high = 0x8f;
        } else return false;
        if (cursor + count >= size || bytes[cursor + 1] < low || bytes[cursor + 1] > high) return false;
        for (int index = 2; index <= count; ++index) {
            if (bytes[cursor + index] < 0x80 || bytes[cursor + index] > 0xbf) return false;
        }
        cursor += count + 1;
    }
    return true;
}

void append_utf8(PackedByteArray &bytes, uint32_t point) {
    if (point <= 0x7f) {
        bytes.append(static_cast<uint8_t>(point));
    } else if (point <= 0x7ff) {
        bytes.append(static_cast<uint8_t>(0xc0 | (point >> 6)));
        bytes.append(static_cast<uint8_t>(0x80 | (point & 0x3f)));
    } else if (point <= 0xffff) {
        bytes.append(static_cast<uint8_t>(0xe0 | (point >> 12)));
        bytes.append(static_cast<uint8_t>(0x80 | ((point >> 6) & 0x3f)));
        bytes.append(static_cast<uint8_t>(0x80 | (point & 0x3f)));
    } else {
        bytes.append(static_cast<uint8_t>(0xf0 | (point >> 18)));
        bytes.append(static_cast<uint8_t>(0x80 | ((point >> 12) & 0x3f)));
        bytes.append(static_cast<uint8_t>(0x80 | ((point >> 6) & 0x3f)));
        bytes.append(static_cast<uint8_t>(0x80 | (point & 0x3f)));
    }
}

class Parser {
    String text;
    int64_t at = 0;
    int64_t depth = 0;
    int64_t max_depth;
    bool valid = true;

    void space() {
        while (at < text.length()) {
            const char32_t c = text[at];
            if (c != ' ' && c != '\t' && c != '\n' && c != '\r') break;
            ++at;
        }
    }

    int hex(char32_t c) const {
        if (c >= '0' && c <= '9') return static_cast<int>(c - '0');
        if (c >= 'a' && c <= 'f') return static_cast<int>(c - 'a' + 10);
        if (c >= 'A' && c <= 'F') return static_cast<int>(c - 'A' + 10);
        return -1;
    }

    bool hex4(uint32_t &value) {
        if (at + 4 > text.length()) return false;
        value = 0;
        for (int i = 0; i < 4; ++i) {
            const int digit = hex(text[at++]);
            if (digit < 0) return false;
            value = (value << 4) | static_cast<uint32_t>(digit);
        }
        return true;
    }

    String string_token() {
        if (at >= text.length() || text[at] != '"') { valid = false; return String(); }
        ++at;
        PackedByteArray decoded;
        while (at < text.length()) {
            char32_t c = text[at++];
            if (c == '"') {
                if (decoded.is_empty()) return String();
                return String::utf8(reinterpret_cast<const char *>(decoded.ptr()), decoded.size());
            }
            if (c < 0x20) { valid = false; return String(); }
            if (c != '\\') { append_utf8(decoded, static_cast<uint32_t>(c)); continue; }
            if (at >= text.length()) { valid = false; return String(); }
            c = text[at++];
            switch (c) {
                case '"': decoded.append('"'); break;
                case '\\': decoded.append('\\'); break;
                case '/': decoded.append('/'); break;
                case 'b': decoded.append(8); break;
                case 'f': decoded.append(12); break;
                case 'n': decoded.append('\n'); break;
                case 'r': decoded.append('\r'); break;
                case 't': decoded.append('\t'); break;
                case 'u': {
                    uint32_t point = 0;
                    if (!hex4(point)) { valid = false; return String(); }
                    if (point >= 0xd800 && point <= 0xdbff) {
                        if (at + 2 > text.length() || text[at++] != '\\' || text[at++] != 'u') {
                            valid = false; return String();
                        }
                        uint32_t low = 0;
                        if (!hex4(low) || low < 0xdc00 || low > 0xdfff) { valid = false; return String(); }
                        point = 0x10000 + ((point - 0xd800) << 10) + (low - 0xdc00);
                    } else if (point >= 0xdc00 && point <= 0xdfff) {
                        valid = false; return String();
                    }
                    // Godot's reference JSON string decoder replaces escaped NUL with U+FFFD.
                    append_utf8(decoded, point == 0 ? 0xfffd : point);
                    break;
                }
                default: valid = false; return String();
            }
        }
        valid = false;
        return String();
    }

    bool number_token(Variant &result) {
        const int64_t start = at;
        if (at < text.length() && text[at] == '-') ++at;
        if (at >= text.length()) return false;
        if (text[at] == '0') {
            ++at;
            if (at < text.length() && text[at] >= '0' && text[at] <= '9') return false;
        } else if (text[at] >= '1' && text[at] <= '9') {
            while (at < text.length() && text[at] >= '0' && text[at] <= '9') ++at;
        } else return false;
        bool floating = false;
        if (at < text.length() && text[at] == '.') {
            floating = true;
            ++at;
            const int64_t digits = at;
            while (at < text.length() && text[at] >= '0' && text[at] <= '9') ++at;
            if (digits == at) return false;
        }
        if (at < text.length() && (text[at] == 'e' || text[at] == 'E')) {
            floating = true;
            ++at;
            if (at < text.length() && (text[at] == '+' || text[at] == '-')) ++at;
            const int64_t digits = at;
            while (at < text.length() && text[at] >= '0' && text[at] <= '9') ++at;
            if (digits == at) return false;
        }
        const String raw = text.substr(start, at - start);
        if (floating || raw == String("-0") || raw.length() > 16) {
            result = raw.to_float();
        } else {
            result = raw.to_int();
        }
        return true;
    }

    Variant container(bool object_mode) {
        ++at;
        space();
        Dictionary object;
        Array array;
        const char32_t ending = object_mode ? '}' : ']';
        if (at < text.length() && text[at] == ending) { ++at; return object_mode ? Variant(object) : Variant(array); }
        while (valid && at < text.length()) {
            space();
            if (object_mode) {
                if (at >= text.length() || text[at] != '"') { valid = false; break; }
                const String key = string_token();
                space();
                if (!valid || object.has(key) || at >= text.length() || text[at] != ':') { valid = false; break; }
                ++at;
                object[key] = value();
            } else {
                array.append(value());
            }
            space();
            if (at < text.length() && text[at] == ending) {
                ++at;
                return object_mode ? Variant(object) : Variant(array);
            }
            if (at >= text.length() || text[at] != ',') break;
            ++at;
        }
        valid = false;
        return Variant();
    }

public:
    Parser(const String &input, int64_t nesting_limit) : text(input), max_depth(nesting_limit) {}
    Variant value() {
        space();
        if (at >= text.length() || depth >= max_depth) { valid = false; return Variant(); }
        ++depth;
        Variant result;
        const char32_t c = text[at];
        if (c == '{') result = container(true);
        else if (c == '[') result = container(false);
        else if (c == '"') result = string_token();
        else if (text.substr(at, 4) == String("true")) { at += 4; result = true; }
        else if (text.substr(at, 5) == String("false")) { at += 5; result = false; }
        else if (text.substr(at, 4) == String("null")) { at += 4; result = Variant(); }
        else if (!number_token(result)) valid = false;
        --depth;
        return result;
    }
    void finish() { space(); }
    bool is_valid() const { return valid && at == text.length(); }
};

Dictionary failure() {
    Dictionary result; result["ok"] = false; result["value"] = Variant(); return result;
}

PackedByteArray truncate_at_raw_nul(const PackedByteArray &bytes) {
    int64_t length = 0;
    while (length < bytes.size() && bytes[length] != 0) ++length;
    return length == bytes.size() ? bytes : bytes.slice(0, length);
}

} // namespace

void OVStrictJSON::_bind_methods() {
    ClassDB::bind_static_method("OVStrictJSON", D_METHOD("parse", "bytes", "max_bytes", "max_depth"),
        &OVStrictJSON::parse, DEFVAL(65536), DEFVAL(128));
}

Dictionary OVStrictJSON::parse(const PackedByteArray &bytes, int64_t max_bytes, int64_t max_depth) {
    if (max_bytes < 0 || max_depth < 1 || max_depth > 128 || bytes.is_empty()
            || bytes.size() > max_bytes || !valid_utf8(bytes)) return failure();
    // Godot's source String conversion truncates at raw NUL after logging; preserve
    // that parser result without asking the engine's conversion path to emit a diagnostic.
    const PackedByteArray normalized = truncate_at_raw_nul(bytes);
    Parser parser(normalized.get_string_from_utf8(), max_depth);
    Variant value = parser.value();
    parser.finish();
    if (!parser.is_valid()) return failure();
    Dictionary result; result["ok"] = true; result["value"] = value; return result;
}

} // namespace godot
