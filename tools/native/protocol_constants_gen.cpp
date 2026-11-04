// Writes the shared protocol constants as JSON: protocol_constants_gen <toolkit version> <output>.
#include <native_core/protocol_constants.hpp>

#include <charconv>
#include <fstream>
#include <iostream>
#include <string>

namespace {
std::string shortest(double value) {
    char buffer[32];
    const auto result = std::to_chars(buffer, buffer + sizeof(buffer), value);
    return std::string(buffer, result.ptr);
}
} // namespace

int main(int argc, char **argv) {
    if (argc != 3) {
        std::cerr << "usage: protocol_constants_gen <toolkit version> <output>\n";
        return 2;
    }
    namespace p = native_core::protocol;
    std::ofstream out(argv[2], std::ios::binary | std::ios::trunc);
    out << "{\n"
        << "  \"schema\": \"ov.protocol-constants/v1\",\n"
        << "  \"toolkit_version\": \"" << argv[1] << "\",\n"
        << "  \"constants\": {\n"
        << "    \"input_interval_us\": " << p::input_interval_us << ",\n"
        << "    \"max_hot_packet_bytes\": " << p::max_hot_packet_bytes << ",\n"
        << "    \"max_packet_bytes\": " << p::max_packet_bytes << ",\n"
        << "    \"motion_policy\": \"" << p::motion_policy << "\",\n"
        << "    \"motion_revision\": " << p::motion_revision << ",\n"
        << "    \"native_channels\": " << p::native_channels << ",\n"
        << "    \"overlay_packet_reserve_bytes\": " << p::overlay_packet_reserve_bytes << ",\n"
        << "    \"player_contact_epsilon\": " << shortest(p::player_contact_epsilon) << ",\n"
        << "    \"player_contact_size\": [" << shortest(p::player_contact_size_x) << ", " << shortest(p::player_contact_size_y)
        << ", " << shortest(p::player_contact_size_z) << "],\n"
        << "    \"protocol_version\": " << p::version << "\n"
        << "  }\n}\n";
    out.close();
    return out.good() ? 0 : 1;
}
