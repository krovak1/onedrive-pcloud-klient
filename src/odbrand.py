BRAND = dict(id="gdrive", provider="gdrive", app="GDrive Klient", service="Disk Google",
             cmd="gdrive-klient", conf="gdrive-klient", state="gdrive-gui", plugin="gdriveoverlay",
             winkey="GDriveKlient", sync_dir="GDrive", sync_dir_win="GDrive-Klient",
             dolphin_src="dolphin-gdrive", lock="gdrive-klient")

def use(name):
    if name != BRAND["id"]:
        raise ValueError(name)
