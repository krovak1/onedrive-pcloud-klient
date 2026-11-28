"""Profil aplikace: OneDrive Klient a pCloud Klient sdílejí kód, liší se jen tímto profilem.

Spouštěč (onedrive-native.py / pcloud-klient.py) musí zavolat use() dřív, než se naimportují ostatní moduly.
"""
BRANDS = {
    "onedrive": dict(
        id="onedrive", provider="onedrive", app="OneDrive Klient", service="OneDrive",
        cmd="onedrive-klient", conf="onedrive-native", state="onedrive-gui", plugin="onedriveoverlay",
        winkey="OneDriveKlient", sync_dir="OneDrive", sync_dir_win="OneDrive-Klient",
        dolphin_src="dolphin", lock="onedrive-klient"),
    "pcloud": dict(
        id="pcloud", provider="pcloud", app="pCloud Klient", service="pCloud",
        cmd="pcloud-klient", conf="pcloud-klient", state="pcloud-gui", plugin="pcloudoverlay",
        winkey="PCloudKlient", sync_dir="pCloud", sync_dir_win="pCloud-Klient",
        dolphin_src="dolphin-pcloud", lock="pcloud-klient"),
}
BRAND = dict(BRANDS["onedrive"])           # jeden sdílený slovník; use() ho přepíše


def use(name):
    BRAND.clear()
    BRAND.update(BRANDS[name])
