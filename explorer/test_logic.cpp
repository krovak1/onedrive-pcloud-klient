// Zkouška logiky overlay ikon na Linuxu: g++ -std=c++17 test_logic.cpp && ./a.out
#include <cassert>
#include <cstdio>
#include "overlay_logic.h"
using namespace od;

int main()
{
    State st;
    const std::string j = R"({"root": "C:\\Users\\Marek\\OneDrive-Klient", "state": "syncing",
        "syncing": ["C:\\Users\\Marek\\OneDrive-Klient\\Dokumenty\\a.txt", "C:/Users/Marek/OneDrive-Klient/b.txt"], "x": [1, {"y": "z"}]})";
    assert(parse(j, st));
    assert(classify(st, L"C:\\Users\\Marek\\OneDrive-Klient") == Syncing);                    // kořen při synchronizaci
    assert(classify(st, L"c:\\users\\marek\\onedrive-klient\\Dokumenty\\a.txt") == Syncing);  // bez ohledu na velikost písmen
    assert(classify(st, L"C:\\Users\\Marek\\OneDrive-Klient\\Dokumenty") == Syncing);          // nadřazená složka
    assert(classify(st, L"C:\\Users\\Marek\\OneDrive-Klient\\b.txt") == Syncing);              // lomítka z JSONu
    assert(classify(st, L"C:\\Users\\Marek\\OneDrive-Klient\\jiny.txt") == Synced);
    assert(classify(st, L"C:\\Users\\Marek\\OneDrive-Klient2\\a.txt") == None);               // jen předpona názvu
    assert(classify(st, L"C:\\Users\\Marek\\Dokumenty\\a.txt") == None);
    assert(parse(R"({"root": "C:\\R", "state": "error", "syncing": []})", st));
    assert(classify(st, L"C:\\R") == Error && classify(st, L"C:\\R\\f.txt") == Synced);
    assert(parse(R"({"root": "C:\\R", "state": "paused", "syncing": []})", st));
    assert(classify(st, L"C:\\R\\f.txt") == None);
    assert(parse(R"({"root": "C:\\R", "state": "noauth", "syncing": []})", st));
    assert(classify(st, L"C:\\R\\f.txt") == None);
    assert(parse(R"({"root": "D:\\p\u00ed\u0161e", "state": "idle", "syncing": []})", st));    // \uXXXX (ensure_ascii)
    assert(classify(st, L"D:\\píše\\a") == Synced);
    assert(!parse("neplatné", st));
    assert(!parse(R"({"root": "C:\\R)", st));
    std::puts("OVERLAY LOGIKA OK");
    return 0;
}
