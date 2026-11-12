// Overlay ikony v Dolphinu pro OneDrive Klient.
// Stav čte z $XDG_RUNTIME_DIR/onedrive-gui/state.json, který zapisuje onedrive-gui.py.
#include <KOverlayIconPlugin>

#include <QDir>
#include <QFile>
#include <QFileSystemWatcher>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QSet>
#include <QStandardPaths>
#include <QUrl>

// Názvy ikon z tématu (Breeze). Případně uprav podle svého tématu.
static const char *ICON_SYNCED = "emblem-default";
static const char *ICON_SYNCING = "emblem-synchronizing";
static const char *ICON_ERROR = "emblem-error";

class OneDriveOverlay : public KOverlayIconPlugin
{
    Q_OBJECT
    Q_PLUGIN_METADATA(IID "org.kde.overlayiconplugin" FILE "onedriveoverlay.json")

public:
    OneDriveOverlay()
    {
        m_dir = QStandardPaths::writableLocation(QStandardPaths::RuntimeLocation) + QStringLiteral("/onedrive-gui");
        QDir().mkpath(m_dir);
        m_file = m_dir + QStringLiteral("/state.json");
        reload(false);
        m_watcher.addPath(m_dir);
        connect(&m_watcher, &QFileSystemWatcher::directoryChanged, this, [this]() { reload(true); });
    }

    QStringList getOverlays(const QUrl &item) override
    {
        if (!item.isLocalFile()) {
            return {};
        }
        return overlaysFor(item.toLocalFile());
    }

private:
    QStringList overlaysFor(const QString &path) const
    {
        if (m_root.isEmpty() || m_state == QLatin1String("noauth")) {
            return {};
        }
        if (path != m_root && !path.startsWith(m_root + QLatin1Char('/'))) {
            return {};
        }
        if (path == m_root && m_state == QLatin1String("error")) {
            return {QLatin1String(ICON_ERROR)};
        }
        if (m_syncing.contains(path) || m_ancestors.contains(path) || (path == m_root && m_state == QLatin1String("syncing"))) {
            return {QLatin1String(ICON_SYNCING)};
        }
        if (m_state == QLatin1String("paused")) {
            return {};
        }
        return {QLatin1String(ICON_SYNCED)};
    }

    void reload(bool notify)
    {
        QString root;
        QString state;
        QSet<QString> syncing;
        QSet<QString> ancestors;

        QFile f(m_file);
        if (f.open(QIODevice::ReadOnly)) {
            const QJsonDocument doc = QJsonDocument::fromJson(f.readAll());
            if (doc.isObject()) {
                const QJsonObject o = doc.object();
                root = o.value(QStringLiteral("root")).toString();
                while (root.size() > 1 && root.endsWith(QLatin1Char('/'))) {
                    root.chop(1);
                }
                state = o.value(QStringLiteral("state")).toString();
                const QJsonArray arr = o.value(QStringLiteral("syncing")).toArray();
                for (const QJsonValue &v : arr) {
                    const QString p = v.toString();
                    syncing.insert(p);
                    QString d = p;
                    while (true) {
                        const int i = d.lastIndexOf(QLatin1Char('/'));
                        if (i <= 0) {
                            break;
                        }
                        d.truncate(i);
                        if (d.size() < root.size()) {
                            break;
                        }
                        ancestors.insert(d);
                    }
                }
            }
        }

        QSet<QString> affected = m_syncing | m_ancestors | syncing | ancestors;
        if (!m_root.isEmpty()) {
            affected.insert(m_root);
        }
        if (!root.isEmpty()) {
            affected.insert(root);
        }

        m_root = root;
        m_state = state;
        m_syncing = syncing;
        m_ancestors = ancestors;

        if (notify) {
            for (const QString &p : std::as_const(affected)) {
                Q_EMIT overlaysChanged(QUrl::fromLocalFile(p), overlaysFor(p));
            }
        }
    }

    QFileSystemWatcher m_watcher;
    QString m_dir;
    QString m_file;
    QString m_root;
    QString m_state;
    QSet<QString> m_syncing;
    QSet<QString> m_ancestors;
};

#include "onedriveoverlay.moc"
