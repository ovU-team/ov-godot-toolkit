#include "ov_native_codec.hpp"
#include "ov_legacy_protocol.hpp"

#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/variant.hpp>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <limits>
#include <vector>

namespace godot {
namespace {
constexpr uint8_t kVersion = static_cast<uint8_t>(native_core::protocol::version);
constexpr int64_t kHeader = 20, kMaxControl = OVLegacyProtocol::MAX_PACKET_BYTES, kMaxHot = native_core::protocol::max_hot_packet_bytes;
constexpr int64_t kMaxSafe = 9007199254740991LL, kU32 = 4294967295LL;
constexpr double kFloat32Max = 3.402823e38;
struct Opcode { const char *name; uint8_t code; };
constexpr Opcode kOpcodes[] = {{"auth",1},{"join",2},{"world_ready",3},{"travel",4},
    {"chat_send",5},{"action",6},{"response",7},{"roster",8},{"overlay",9},
    {"world_state",10},{"io_command",11},{"graph_patch",12},{"input",16},{"input_ack",17},{"snapshot_chunk",18}};

bool is_hot(const String &kind) { return kind == "input" || kind == "input_ack" || kind == "snapshot_chunk"; }
bool from_server_kind(const String &kind) {
    return kind == "response" || kind == "roster" || kind == "overlay" || kind == "world_state" || kind == "input_ack" || kind == "snapshot_chunk";
}
bool number_type(Variant::Type type) { return type == Variant::INT || type == Variant::FLOAT; }
bool uint_value(const Variant &value, int64_t maximum) {
    return value.get_type() == Variant::INT && int64_t(value) >= 0 && int64_t(value) <= maximum;
}
bool exact_keys(const Dictionary &value, std::initializer_list<const char *> keys) {
    if (value.size() != static_cast<int64_t>(keys.size())) return false;
    for (const char *key : keys) if (!value.has(String(key))) return false;
    return true;
}
bool axes(const Variant &value, int count, bool unit = false) {
    if (value.get_type() != Variant::ARRAY) return false;
    Array array = value;
    if (array.size() != count) return false;
    for (int64_t i = 0; i < array.size(); ++i) {
        Variant component = array[i];
        if (!number_type(component.get_type()) || !std::isfinite(double(component)) ||
            (unit && std::abs(double(component)) > 1.0)) return false;
    }
    return true;
}
// Input command flag byte. Noclip (development free flight) adds bit 2; the
// fly axis is bit 3 (up) or bit 4 (down) and may only be set with noclip.
constexpr uint64_t kJump = 1, kSprint = 2, kNoclip = 4, kFlyUp = 8, kFlyDown = 16;
/** A command is the five base keys, or those plus "noclip": true and an
 * integer "fly" of -1, 0 or 1. */
bool command_valid(const Dictionary &command) {
    const bool noclip = command.size() == 7;
    if (noclip ? !exact_keys(command,{"duration_us","move","look","jump","sprint","noclip","fly"})
               : !exact_keys(command,{"duration_us","move","look","jump","sprint"})) return false;
    if (!uint_value(command["duration_us"],65535) || !axes(command["move"],2,true) || !axes(command["look"],2,true) ||
        command["jump"].get_type()!=Variant::BOOL || command["sprint"].get_type()!=Variant::BOOL) return false;
    if (!noclip) return true;
    const Variant fly = command["fly"];
    return command["noclip"].get_type()==Variant::BOOL && bool(command["noclip"]) &&
           fly.get_type()==Variant::INT && int64_t(fly) >= -1 && int64_t(fly) <= 1;
}
Dictionary result_error(const char *error) { Dictionary out; out["ok"] = false; out["error"] = error; return out; }
Dictionary result_ok(const String &kind, const Dictionary &body, int64_t binding, int64_t generation) {
    Dictionary out; out["ok"] = true; out["type"] = kind; out["body"] = body;
    out["binding"] = binding; out["world_generation"] = generation; return out;
}

class Stream {
public:
    std::vector<uint8_t> data;
    size_t at = 0;
    int values = 0;
    bool valid = true;
    explicit Stream(size_t reserve = 0) { data.reserve(reserve); }
    bool room(size_t width) {
        if (!valid || width > data.size() || at > data.size() - width) { valid = false; return false; }
        return true;
    }
    bool grow(size_t width) {
        if (!valid || width > static_cast<size_t>(kMaxControl) || data.size() > static_cast<size_t>(kMaxControl) - width) { valid = false; return false; }
        data.resize(data.size() + width, 0); return true;
    }
    void put_uint(uint64_t value, int width) {
        if (!grow(static_cast<size_t>(width))) return;
        for (int i = 0; i < width; ++i) data[data.size() - width + i] = static_cast<uint8_t>(value >> (i * 8));
    }
    uint64_t get_uint(int width) {
        if (!room(static_cast<size_t>(width))) return 0;
        uint64_t value = 0;
        for (int i = 0; i < width; ++i) value |= static_cast<uint64_t>(data[at + i]) << (i * 8);
        at += width;
        if (width == 8 && value > static_cast<uint64_t>(INT64_MAX)) valid = false;
        return value;
    }
    uint64_t get_raw(int width) {
        if (!room(static_cast<size_t>(width))) return 0;
        uint64_t value = 0;
        for (int i = 0; i < width; ++i) value |= static_cast<uint64_t>(data[at + i]) << (i * 8);
        at += width;
        return value;
    }
    int64_t get_signed() {
        const uint64_t bits = get_raw(8);
        int64_t value;
        std::memcpy(&value, &bits, sizeof(value));
        return value;
    }
    void put_float(double value, int width) {
        if (!std::isfinite(value) || (width == 4 && std::abs(value) > kFloat32Max)) { valid = false; return; }
        if (width == 4) { float f = static_cast<float>(value); uint32_t bits; std::memcpy(&bits, &f, 4); put_uint(bits, 4); }
        else { uint64_t bits; std::memcpy(&bits, &value, 8); put_uint(bits, 8); }
    }
    double get_float(int width) {
        if (!room(static_cast<size_t>(width))) return 0;
        double value = 0;
        if (width == 4) { uint32_t bits = static_cast<uint32_t>(get_uint(4)); float f; std::memcpy(&f, &bits, 4); value = f; }
        else { uint64_t bits = get_raw(8); std::memcpy(&value, &bits, 8); }
        if (!std::isfinite(value)) valid = false;
        return value;
    }
    void put_value(const Variant &value, int depth = 0) {
        if (!valid || depth > 8 || ++values > 2048) { valid = false; return; }
        switch (value.get_type()) {
            case Variant::NIL: put_uint(0,1); break;
            case Variant::BOOL: put_uint(bool(value) ? 2 : 1,1); break;
            case Variant::INT: put_uint(3,1); put_uint(static_cast<uint64_t>(int64_t(value)),8); break;
            case Variant::FLOAT: put_uint(4,1); put_float(double(value),8); break;
            case Variant::STRING: {
                String text = value;
                if (text.length() > 4096) { valid = false; return; }
                for (int64_t i = 0; i < text.length(); ++i) {
                    uint32_t scalar = static_cast<uint32_t>(text.unicode_at(i));
                    if (scalar > 0x10ffff || (scalar >= 0xd800 && scalar <= 0xdfff)) { valid = false; return; }
                }
                PackedByteArray bytes = text.to_utf8_buffer();
                if (bytes.size() > 4096) { valid = false; return; }
                put_uint(5,1); put_uint(bytes.size(),2);
                if (grow(bytes.size())) for (int64_t i = 0; i < bytes.size(); ++i) data[data.size() - bytes.size() + i] = bytes[i];
                break;
            }
            case Variant::ARRAY: {
                Array array = value;
                if (array.size() > 256) { valid = false; return; }
                put_uint(6,1); put_uint(array.size(),2);
                for (int64_t i = 0; i < array.size() && valid; ++i) put_value(array[i], depth + 1);
                break;
            }
            case Variant::DICTIONARY: {
                Dictionary dict = value;
                if (dict.size() > 64) { valid = false; return; }
                Array raw = dict.keys(); std::vector<String> keys; keys.reserve(raw.size());
                for (int64_t i = 0; i < raw.size(); ++i) {
                    Variant key = raw[i]; if (key.get_type() != Variant::STRING) { valid = false; return; }
                    keys.push_back(String(key));
                }
                std::sort(keys.begin(), keys.end(), [](const String &a, const String &b) { return a < b; });
                put_uint(7,1); put_uint(keys.size(),2);
                for (const String &key : keys) { put_value(Variant(key), depth + 1); put_value(dict[key], depth + 1); if (!valid) return; }
                break;
            }
            default: valid = false;
        }
    }
    Variant get_value(int depth = 0) {
        if (!valid || depth > 8 || ++values > 2048) { valid = false; return Variant(); }
        uint64_t tag = get_uint(1); if (!valid) return Variant();
        switch (tag) {
            case 0: return Variant();
            case 1: return false;
            case 2: return true;
            case 3: return get_signed();
            case 4: return get_float(8);
            case 5: {
                uint64_t size = get_uint(2); if (!valid || size > 4096 || !room(size)) { valid = false; return Variant(); }
                PackedByteArray bytes; bytes.resize(size); for (size_t i=0; i<size; ++i) bytes[i]=data[at+i]; at += size;
                if (!OVNativeCodec::valid_utf8(bytes)) { valid = false; return Variant(); }
                return bytes.get_string_from_utf8();
            }
            case 6: {
                uint64_t count = get_uint(2); if (!valid || count > 256 || !room(count)) { valid = false; return Variant(); }
                Array out; for (uint64_t i=0; i<count && valid; ++i) out.push_back(get_value(depth+1)); return out;
            }
            case 7: {
                uint64_t count = get_uint(2); if (!valid || count > 64 || !room(count * 2)) { valid = false; return Variant(); }
                Dictionary out; String previous; bool has_previous = false;
                for (uint64_t i=0; i<count && valid; ++i) {
                    Variant key = get_value(depth+1);
                    if (!valid || key.get_type() != Variant::STRING) { valid = false; return Variant(); }
                    String current = key; if (has_previous && !(previous < current)) { valid = false; return Variant(); }
                    previous = current; has_previous = true; out[current] = get_value(depth+1);
                }
                return out;
            }
            default: valid = false; return Variant();
        }
    }
    PackedByteArray packed() const { PackedByteArray out; out.resize(data.size()); for (size_t i=0;i<data.size();++i) out[i]=data[i]; return out; }
    void from_packed(const PackedByteArray &bytes) { data.resize(bytes.size()); for (int64_t i=0;i<bytes.size();++i) data[i]=bytes[i]; }
};

bool input_valid(const Dictionary &body) {
    if (!exact_keys(body, {"sequence","client_send_monotonic_us","overlay_ack","commands"}) ||
        !uint_value(body["sequence"],kU32) || !uint_value(body["client_send_monotonic_us"],kMaxSafe) || !uint_value(body["overlay_ack"],kMaxSafe)) return false;
    Variant commands_value = body["commands"]; if (commands_value.get_type()!=Variant::ARRAY) return false;
    Array commands=commands_value; if(commands.size()>16) return false;
    for(int64_t i=0;i<commands.size();++i) {
        Variant command_value=commands[i]; if(command_value.get_type()!=Variant::DICTIONARY) return false;
        if(!command_valid(command_value)) return false;
    }
    return true;
}
void write_input(Stream &s,const Dictionary &body) {
    s.put_uint(int64_t(body["sequence"]),4); s.put_uint(int64_t(body["client_send_monotonic_us"]),8); s.put_uint(int64_t(body["overlay_ack"]),8);
    Array commands=body["commands"]; s.put_uint(commands.size(),1);
    for(int64_t i=0;i<commands.size();++i) { Dictionary c=commands[i]; s.put_uint(int64_t(c["duration_us"]),2); Array m=c["move"], l=c["look"];
        for(int64_t j=0;j<2;++j)s.put_float(double(m[j]),4); for(int64_t j=0;j<2;++j)s.put_float(double(l[j]),4);
        uint64_t flags=(bool(c["jump"])?kJump:0)|(bool(c["sprint"])?kSprint:0);
        if(c.size()==7){const int64_t fly=c["fly"];flags|=kNoclip|(fly>0?kFlyUp:0)|(fly<0?kFlyDown:0);}
        s.put_uint(flags,1); }
}
Dictionary read_input(Stream &s) {
    Dictionary out; out["sequence"]=static_cast<int64_t>(s.get_uint(4)); out["client_send_monotonic_us"]=static_cast<int64_t>(s.get_uint(8)); out["overlay_ack"]=static_cast<int64_t>(s.get_uint(8)); out["commands"]=Array();
    uint64_t count=s.get_uint(1); if(count>16 || !s.room(count*19)){s.valid=false;return Dictionary();}
    Array commands; for(uint64_t i=0;i<count;++i){Dictionary c; c["duration_us"]=static_cast<int64_t>(s.get_uint(2)); Array m,l;
        m.push_back(s.get_float(4));m.push_back(s.get_float(4));l.push_back(s.get_float(4));l.push_back(s.get_float(4));c["move"]=m;c["look"]=l;
        uint64_t flags=s.get_uint(1);
        if((flags&~(kJump|kSprint|kNoclip|kFlyUp|kFlyDown))||((flags&(kFlyUp|kFlyDown))&&!(flags&kNoclip))||(flags&kFlyUp&&flags&kFlyDown)){s.valid=false;return Dictionary();}
        c["jump"]=bool(flags&kJump);c["sprint"]=bool(flags&kSprint);
        if(flags&kNoclip){c["noclip"]=true;c["fly"]=static_cast<int64_t>(flags&kFlyUp?1:(flags&kFlyDown?-1:0));}
        commands.push_back(c);}
    out["commands"]=commands; return out;
}
bool snapshot_valid(const Dictionary &body) {
    if(!exact_keys(body,{"snapshot_id","simulation_tick","simulation_time_us","roster_revision","accepted_input_seq","total_actor_count","chunk_index","chunk_count","world_ready","actors"}))return false;
    for(const char *k:{"snapshot_id","roster_revision","accepted_input_seq"})if(!uint_value(body[k],kU32))return false;
    for(const char *k:{"simulation_tick","simulation_time_us"})if(!uint_value(body[k],kMaxSafe))return false;
    if(!uint_value(body["total_actor_count"],64)||body["world_ready"].get_type()!=Variant::BOOL||body["actors"].get_type()!=Variant::ARRAY)return false;
    int64_t total=body["total_actor_count"];int64_t chunks=std::max<int64_t>(1,(total+5)/6);
    if(!uint_value(body["chunk_index"],chunks-1)||body["chunk_count"].get_type()!=Variant::INT||int64_t(body["chunk_count"])!=chunks)return false;
    int64_t index=body["chunk_index"];Array actors=body["actors"];if(actors.size()!=std::min<int64_t>(6,total-index*6))return false;
    std::vector<int64_t> handles;
    for(int64_t i=0;i<actors.size();++i){if(actors[i].get_type()!=Variant::DICTIONARY)return false;Dictionary a=actors[i];
        if(!exact_keys(a,{"actor_handle","position","yaw_radians","velocity","accepted_input_seq","state_flags","animation"})||!uint_value(a["actor_handle"],64)||int64_t(a["actor_handle"])==0)return false;
        int64_t handle=a["actor_handle"];if(std::find(handles.begin(),handles.end(),handle)!=handles.end())return false;handles.push_back(handle);
        if(!axes(a["position"],3)||!axes(a["velocity"],3)||!number_type(a["yaw_radians"].get_type())||!std::isfinite(double(a["yaw_radians"]))||std::abs(double(a["yaw_radians"]))>kFloat32Max)return false;
        Array velocity=a["velocity"];for(int64_t j=0;j<3;++j)if(std::abs(double(velocity[j]))>kFloat32Max)return false;
        if(!uint_value(a["accepted_input_seq"],kU32)||!uint_value(a["state_flags"],7)||!uint_value(a["animation"],4))return false;
    }
    return true;
}
void write_snapshot(Stream&s,const Dictionary&b){
    s.put_uint(int64_t(b["snapshot_id"]),4);s.put_uint(int64_t(b["simulation_tick"]),8);s.put_uint(int64_t(b["simulation_time_us"]),8);s.put_uint(int64_t(b["roster_revision"]),4);s.put_uint(int64_t(b["accepted_input_seq"]),4);s.put_uint(int64_t(b["total_actor_count"]),2);s.put_uint(int64_t(b["chunk_index"]),1);s.put_uint(int64_t(b["chunk_count"]),1);
    Array actors=b["actors"];s.put_uint(actors.size(),1);s.put_uint(bool(b["world_ready"])?1:0,1);s.put_uint(0,2);
    for(int64_t i=0;i<actors.size();++i){Dictionary a=actors[i];s.put_uint(int64_t(a["actor_handle"]),2);Array p=a["position"],v=a["velocity"];for(int64_t j=0;j<3;++j)s.put_float(double(p[j]),8);s.put_float(double(a["yaw_radians"]),4);for(int64_t j=0;j<3;++j)s.put_float(double(v[j]),4);s.put_uint(int64_t(a["accepted_input_seq"]),4);s.put_uint(int64_t(a["state_flags"]),1);s.put_uint(int64_t(a["animation"]),1);}
}
Dictionary read_snapshot(Stream&s){
    Dictionary b;b["snapshot_id"]=static_cast<int64_t>(s.get_uint(4));b["simulation_tick"]=static_cast<int64_t>(s.get_uint(8));b["simulation_time_us"]=static_cast<int64_t>(s.get_uint(8));b["roster_revision"]=static_cast<int64_t>(s.get_uint(4));b["accepted_input_seq"]=static_cast<int64_t>(s.get_uint(4));b["total_actor_count"]=static_cast<int64_t>(s.get_uint(2));b["chunk_index"]=static_cast<int64_t>(s.get_uint(1));b["chunk_count"]=static_cast<int64_t>(s.get_uint(1));
    uint64_t count=s.get_uint(1),ready=s.get_uint(1),reserved=s.get_uint(2);if(count>6||ready>1||reserved!=0||!s.room(count*48)){s.valid=false;return Dictionary();}b["world_ready"]=bool(ready);Array actors;
    for(uint64_t i=0;i<count;++i){Dictionary a;a["actor_handle"]=static_cast<int64_t>(s.get_uint(2));Array p,v;for(int j=0;j<3;++j)p.push_back(s.get_float(8));a["position"]=p;a["yaw_radians"]=s.get_float(4);for(int j=0;j<3;++j)v.push_back(s.get_float(4));a["velocity"]=v;a["accepted_input_seq"]=static_cast<int64_t>(s.get_uint(4));a["state_flags"]=static_cast<int64_t>(s.get_uint(1));a["animation"]=static_cast<int64_t>(s.get_uint(1));actors.push_back(a);}b["actors"]=actors;return b;
}
} // namespace

void OVNativeCodec::_bind_methods(){
    ClassDB::bind_static_method("OVNativeCodec",D_METHOD("encode_packet","kind","body","binding","generation"),&OVNativeCodec::encode_packet);
    ClassDB::bind_static_method("OVNativeCodec",D_METHOD("decode_packet","bytes","from_server"),&OVNativeCodec::decode_packet);
    ClassDB::bind_static_method("OVNativeCodec",D_METHOD("valid_utf8","bytes"),&OVNativeCodec::valid_utf8);
}

PackedByteArray OVNativeCodec::encode_packet(const String &kind,const Dictionary &body,int64_t binding,int64_t generation){
    uint8_t opcode=0;for(const Opcode &candidate:kOpcodes)if(kind==String(candidate.name))opcode=candidate.code;
    if(!opcode||binding<0||generation<0||generation>kU32)return PackedByteArray();
    if(kind=="auth"){if(binding!=0||generation!=0)return PackedByteArray();}else if(binding==0&&kind!="response")return PackedByteArray();
    Stream stream;
    if(kind=="input"){if(!input_valid(body))return PackedByteArray();write_input(stream,body);}
    else if(kind=="input_ack"){if(!exact_keys(body,{"sequence"})||!uint_value(body["sequence"],kU32))return PackedByteArray();stream.put_uint(int64_t(body["sequence"]),4);}
    else if(kind=="snapshot_chunk"){if(!snapshot_valid(body))return PackedByteArray();write_snapshot(stream,body);}
    else stream.put_value(Variant(body));
    const int64_t size=kHeader+static_cast<int64_t>(stream.data.size());if(!stream.valid||size>(is_hot(kind)?kMaxHot:kMaxControl))return PackedByteArray();
    PackedByteArray out;out.resize(kHeader);out[0]=79;out[1]=78;out[2]=kVersion;out[3]=opcode;out.encode_u16(4,0);out.encode_u16(6,stream.data.size());out.encode_u64(8,static_cast<uint64_t>(binding));out.encode_u32(16,static_cast<uint64_t>(generation));
    out.append_array(stream.packed());return out;
}

Dictionary OVNativeCodec::decode_packet(const PackedByteArray &bytes,bool from_server){
    if(bytes.size()<kHeader||bytes.size()>kMaxControl)return result_error("native_packet_rejected");
    if(bytes[0]==79&&bytes[1]==78&&bytes[2]!=kVersion)return result_error("protocol_version_mismatch");
    if(bytes[0]!=79||bytes[1]!=78||bytes.decode_u16(4)!=0||bytes.decode_u16(6)!=bytes.size()-kHeader)return result_error("native_packet_rejected");
    String kind;for(const Opcode &candidate:kOpcodes)if(bytes[3]==candidate.code)kind=candidate.name;
    if(kind.is_empty()||from_server_kind(kind)!=from_server||(is_hot(kind)&&bytes.size()>kMaxHot))return result_error("native_packet_rejected");
    int64_t binding=static_cast<int64_t>(bytes.decode_u64(8));int64_t generation=bytes.decode_u32(16);
    if(binding<0||(kind=="auth"&&(binding!=0||generation!=0))||(kind!="auth"&&kind!="response"&&binding==0))return result_error("native_packet_rejected");
    Stream stream;stream.from_packed(bytes);stream.at=kHeader;Variant value;
    if(kind=="input"){Dictionary body=read_input(stream);if(!input_valid(body))return result_error("native_packet_rejected");value=body;}
    else if(kind=="input_ack"){Dictionary body;body["sequence"]=static_cast<int64_t>(stream.get_uint(4));value=body;}
    else if(kind=="snapshot_chunk"){Dictionary body=read_snapshot(stream);if(!snapshot_valid(body))return result_error("native_packet_rejected");value=body;}
    else value=stream.get_value();
    if(!stream.valid||stream.at!=static_cast<size_t>(bytes.size())||value.get_type()!=Variant::DICTIONARY)return result_error("native_packet_rejected");
    return result_ok(kind,value, binding,generation);
}

bool OVNativeCodec::valid_utf8(const PackedByteArray &bytes){
    int64_t cursor=0;while(cursor<bytes.size()){uint8_t lead=bytes[cursor];if(lead<128){++cursor;continue;}int count=0;uint8_t low=128,high=191;
        if(lead>=194&&lead<=223)count=1;else if(lead>=224&&lead<=239){count=2;if(lead==224)low=160;if(lead==237)high=159;}else if(lead>=240&&lead<=244){count=3;if(lead==240)low=144;if(lead==244)high=143;}else return false;
        if(cursor+count>=bytes.size()||bytes[cursor+1]<low||bytes[cursor+1]>high)return false;for(int i=2;i<=count;++i)if(bytes[cursor+i]<128||bytes[cursor+i]>191)return false;cursor+=count+1;}
    return true;
}

} // namespace godot
