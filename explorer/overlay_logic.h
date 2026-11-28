// Logika overlay ikon bez závislosti na Windows (jde přeložit i testovat na Linuxu).
// Čte stejný state.json, který zapisuje aplikace:
//   {"root": "C:\\Users\\me\\OneDrive-Klient", "state": "idle|syncing|error|paused|noauth", "syncing": ["...", ...]}
#pragma once
#include <cwctype>
#include <set>
#include <string>

namespace od {

enum Kind { None = 0, Synced = 1, Syncing = 2, Error = 3 };

struct State {
    std::wstring root, state;
    std::set<std::wstring> syncing, ancestors;
};

inline std::wstring norm(std::wstring p)
{
    for (auto &c : p) {
        if (c == L'/') c = L'\\';
        c = (wchar_t)towlower(c);
    }
    while (p.size() > 3 && p.back() == L'\\') p.pop_back();
    return p;
}

struct Parser {
    const std::string &s;
    size_t i = 0;
    bool ok = true;
    explicit Parser(const std::string &str) : s(str) {}

    void ws() { while (i < s.size() && (s[i] == ' ' || s[i] == '\n' || s[i] == '\r' || s[i] == '\t')) i++; }

    std::wstring str()
    {
        std::wstring out;
        if (i >= s.size() || s[i] != '"') { ok = false; return out; }
        i++;
        while (i < s.size() && s[i] != '"') {
            unsigned char ch = (unsigned char)s[i];
            if (ch == '\\' && i + 1 < s.size()) {
                char e = s[i + 1];
                i += 2;
                switch (e) {
                case 'n': out += L'\n'; break;
                case 't': out += L'\t'; break;
                case 'r': out += L'\r'; break;
                case 'b': out += L'\b'; break;
                case 'f': out += L'\f'; break;
                case 'u': {
                    unsigned v = 0;
                    for (int k = 0; k < 4 && i < s.size(); k++, i++) {
                        char h = s[i];
                        v = v * 16 + (h >= '0' && h <= '9' ? h - '0' : (h | 32) - 'a' + 10);
                    }
                    out += (wchar_t)v;       // páry náhradních znaků (UTF-16) zůstanou ve správném pořadí
                    break;
                }
                default: out += (wchar_t)(unsigned char)e;     // \\ \" \/
                }
            } else {
                out += (wchar_t)ch;
                i++;
            }
        }
        if (i < s.size()) i++; else ok = false;
        return out;
    }

    void skip()      // přeskočí libovolnou hodnotu
    {
        ws();
        if (i >= s.size()) { ok = false; return; }
        if (s[i] == '"') { str(); return; }
        if (s[i] == '[' || s[i] == '{') {
            char open = s[i], close = open == '[' ? ']' : '}';
            int depth = 0;
            while (i < s.size()) {
                if (s[i] == '"') { str(); continue; }
                if (s[i] == open) depth++;
                if (s[i] == close && --depth == 0) { i++; return; }
                i++;
            }
            ok = false;
            return;
        }
        while (i < s.size() && s[i] != ',' && s[i] != '}') i++;
    }
};

inline void add_syncing(State &st, const std::wstring &raw)
{
    std::wstring p = norm(raw);
    st.syncing.insert(p);
    while (true) {
        size_t k = p.find_last_of(L'\\');
        if (k == std::wstring::npos || k == 0) break;
        p.resize(k);
        if (p.size() < st.root.size()) break;
        st.ancestors.insert(p);
    }
}

inline bool parse(const std::string &json, State &out)
{
    State st;
    Parser P(json);
    std::set<std::wstring> raw;
    P.ws();
    if (P.i >= json.size() || json[P.i] != '{') return false;
    P.i++;
    while (P.ok) {
        P.ws();
        if (P.i < json.size() && json[P.i] == '}') break;
        std::wstring key = P.str();
        P.ws();
        if (P.i >= json.size() || json[P.i] != ':') return false;
        P.i++;
        P.ws();
        if (key == L"root") st.root = norm(P.str());
        else if (key == L"state") st.state = P.str();
        else if (key == L"syncing" && P.i < json.size() && json[P.i] == '[') {
            P.i++;
            while (P.ok) {
                P.ws();
                if (P.i < json.size() && json[P.i] == ']') { P.i++; break; }
                raw.insert(P.str());
                P.ws();
                if (P.i < json.size() && json[P.i] == ',') P.i++;
            }
        } else P.skip();
        P.ws();
        if (P.i < json.size() && json[P.i] == ',') P.i++;
    }
    if (!P.ok) return false;
    for (const auto &r : raw) add_syncing(st, r);
    out = st;
    return true;
}

inline Kind classify(const State &st, const std::wstring &path)
{
    if (st.root.empty() || st.state == L"noauth") return None;
    std::wstring p = norm(path);
    if (p != st.root && p.compare(0, st.root.size() + 1, st.root + L"\\") != 0) return None;
    if (p == st.root && st.state == L"error") return Error;
    if (st.syncing.count(p) || st.ancestors.count(p) || (p == st.root && st.state == L"syncing")) return Syncing;
    if (st.state == L"paused") return None;
    return Synced;
}

}  // namespace od
